#!/usr/bin/env python3
# worker_telemetry.py: tracks what running workers do, spots loops and enforces hard limits and launch rules.
# The worker launcher calls it, and the board view imports it.
# Without it, a stuck or wrongly launched worker can burn time and budget unnoticed.
"""live worker telemetry, loop detection, hard limits, launch guard.

Subcommands (used by claude-worker.sh; the CLI view is bin/main-ops/board):
  stamp OUT              stdin stream-json -> OUT with "_ts" (epoch) added to every event line, flushed per line
  extract EVENTS LOG     final text of a stream-json run (+ error text) -> LOG (keeps the plain-text .log contract)
  guard ID MODEL BRIEF   launch guard: opus on a sonnet/haiku TIER without 'OPUS:' -> refuse; lane cap -> refuse
Library: Telemetry (incremental events.jsonl parse), workers(), evaluate(), enforce().
Root: $MDAAI_ROOT (tests: temp ROOT); units: $BOARD_UNITS (tests: TSV 'ID<TAB>start_epoch') else systemctl --user.
"""

import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

_DIR = str(Path(__file__).resolve().parent)
if _DIR not in sys.path:
    sys.path.insert(0, _DIR)
import localstamp
from hotbuild_class import is_hot_cmd, is_ios_build_cmd, is_test_mode_build

ROOT = Path(os.environ.get("MDAAI_ROOT") or Path(__file__).resolve().parents[2]).resolve()
LANES = ("opus", "fable", "sonnet", "haiku", "extlane")
TEST_RE = re.compile(
    r"\b(pytest|unittest|cargo (?:test|nextest)|npm (?:run )?test|pnpm (?:run )?test|yarn test|go test|"
    r"gradlew?\b[^|;]*test|xcodebuild\b[^|;]*test|swift test|vitest|jest|playwright test|bats|"
    r"ci-local|test[-_][\w.-]+\.(?:sh|py)|[\w.-]+_test\.py|tests?/)"
)
FAIL_RE = re.compile(r"\b(FAILED|FAIL|failures?=[1-9]|[1-9]\d* failed|error:|Traceback)\b")
POLL_RE = re.compile(
    r"(^|[;&|(\s])sleep\s|state/out/bg-|\bbg-wait\b|systemctl --user (is-active|status)"
)


WAIT_RE = re.compile(
    r"(?<![\w.-])bg\s+wait\s+[\w.-]+(?:\s+--max\s+\w+)?"
    r"|\b(?:htim|holy-time-is-money(?:@[\w.-]+)?)\s+wait-file\b[^;&|\n]*"
    r"|\bremote-run\b[^;&|\n]*?\s--status\b[^;&|\n]*"
)
WAIT_ACTIVE_RE = re.compile(
    r"\b(?:htim|holy-time-is-money(?:@[\w.-]+)?)\s+wait-active\b.*?\s--\s+(.*)", re.S
)
STILL_WAITING_RE = re.compile(r"\bBG-WAIT (?:queued|running|still-running)\b")
WAIT_JOB_RE = re.compile(
    r"(?<![\w.-])bg\s+wait\s+([\w.-]+)|\bwait-file\s+\S*state/out/bg-([\w.-]+)\.(?:end|log)"
)


def is_poll(cmd):
    m = WAIT_ACTIVE_RE.search(cmd)
    if m:
        inner = m.group(1)
        if not (POLL_RE.search(inner) or WAIT_RE.search(inner)):
            return False
        return not TEST_RE.search(WAIT_RE.sub(" ", POLL_RE.sub(" ", inner)))
    if POLL_RE.search(cmd):
        return True
    return bool(WAIT_RE.search(cmd)) and not TEST_RE.search(WAIT_RE.sub(" ", cmd))


def dead_wait(root, job):
    if not job or (Path(root) / "state/out" / f"bg-{job}.end").exists() or job in all_active_bgs():
        return None
    return f"DEAD-WAIT bg:{job} (not running, no end file): the wait can never end"


EXAMPLELIB_RE = re.compile(
    r"(?:^|[\s;&|(/])examplelib(?:-cli|-op\s+[\w.-]+)?\s+(?:--?[\w-]+(?:=\S+)?\s+)*([a-z][\w-]*)"
)
EXAMPLELIB_RO = {
    "status",
    "log",
    "diff",
    "show",
    "help",
    "ls",
    "list",
    "cat",
    "info",
    "version",
    "doctor",
    "whoami",
    "blame",
    "config",
}
EXAMPLELIB_FAIL_RE = re.compile(r"\b(error|fatal|refused|conflict|failed|panicked|usage:)\b", re.I)


def examplelib_progress(cmd, out):
    verbs = [v for v in EXAMPLELIB_RE.findall(cmd or "") if v not in EXAMPLELIB_RO]
    return bool(verbs) and not EXAMPLELIB_FAIL_RE.search(out or "")


def now():
    return time.time()


_SAID = set()


def say(msg):
    if msg not in _SAID:
        _SAID.add(msg)
        print(f"board: {msg}", file=sys.stderr)


TX_SEARCH_EVERY = 600


def session_files(cfg, folder, sid):
    found = []
    main, subs = cfg / folder / f"{sid}.jsonl", cfg / folder / sid / "subagents"
    try:
        main.stat()
        found.append(main)
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError as e:
        say(f"cannot read transcript {main}: {e.strerror}")
    try:
        with os.scandir(subs) as it:
            found += [subs / x.name for x in it if x.name.endswith(".jsonl")]
    except (FileNotFoundError, NotADirectoryError):
        pass
    except OSError as e:
        say(f"cannot read transcripts in {subs}: {e.strerror}")
    return found


def limits(root=None):
    root = root or ROOT
    lim = {
        "lane": {l: {"WALL": 120, "TOKENS": 2000000, "CAP": 6} for l in LANES},
        "LOOP": {"REPEAT": 3, "NOPROGRESS": 40},
        "WARN": {"FRACTION": 0.8, "IDLE": 5},
        "PRICE": {},
        "HANG": {"WARN": 10, "DECIDE": 20, "STEP": 15, "EXTMAX": 0.5},
        "QWAIT": {"CAP": 60, "REPEAT": 20},
    }
    try:
        text = (root / "state/rules/WORKER-LIMITS").read_text()
    except OSError:
        text = ""
    for line in text.splitlines():
        parts = line.split("#", 1)[0].split()
        if not parts:
            continue
        kv = {
            k: float(v)
            for k, v in (p.split("=", 1) for p in parts[1:] if "=" in p)
            if re.fullmatch(r"[\d.]+", v)
        }
        if parts[0] == "LANE" and len(parts) > 1:
            lim["lane"].setdefault(parts[1], {}).update(
                {
                    k: v
                    for k, v in (
                        (k, float(v)) for k, v in (p.split("=", 1) for p in parts[2:] if "=" in p)
                    )
                }
            )
        elif parts[0] in ("LOOP", "WARN", "HANG", "QWAIT"):
            lim[parts[0]].update(kv)
        elif parts[0] == "PRICE" and len(parts) == 6:
            lim["PRICE"][parts[1]] = [float(x) for x in parts[2:]]
    return lim


def lane_of(model, extlane=False):
    if extlane:
        return "extlane"
    m = (model or "").lower()
    for l in ("opus", "fable", "sonnet", "haiku"):
        if l in m:
            return l
    if m.startswith(("gemini", "extlane")):
        return "extlane"
    return "opus" if not m else m.split("-")[0]


def norm(text, limit=400):
    t = re.sub(r"\s+", " ", str(text)).strip()
    t = re.sub(r"\b[0-9a-f]{7,64}\b", "H", t)
    t = re.sub(r"\d+", "N", t)
    return t[:limit]


def clip(text, limit=80):
    return " ".join(str(text or "").split())[:limit]


def cmd_key(cmd):
    c = str(cmd)
    m = re.search(r"(?:^|\s)(?:\S*/)?bg\s+\S+\s+--\s+(.*)", c, re.S)
    if m:
        c = "bg -- " + m.group(1)
    return norm(c, 600)


def result_text(content):
    if isinstance(content, list):
        return " ".join(str(b.get("text", "")) if isinstance(b, dict) else str(b) for b in content)
    return str(content or "")


def h(s):
    return hashlib.sha1(s.encode("utf-8", "replace")).hexdigest()[:12]


COUNT_V = 2
USAGE_KEYS = (
    "input_tokens",
    "output_tokens",
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
)


EMPTY = {
    "v": COUNT_V,
    "seen": {},
    "sids": [],
    "tx": {},
    "floor": None,
    "ino": None,
    "off": 0,
    "in": 0,
    "out": 0,
    "cr": 0,
    "cw": 0,
    "msg": None,
    "mu": None,
    "calls": 0,
    "last_tool": None,
    "last_ts": None,
    "pending": {},
    "rep": {},
    "np": 0,
    "edited": False,
    "commits": 0,
    "greens": 0,
    "cost": None,
    "final": None,
    "rep_ev": "",
    "ios_builds": 0,
    "ios_hot": 0,
    "swift_edits": 0,
}

HOT_UNUSED_BUILDS = 3
SWIFT_VIEW_RE = re.compile(r"(?:^|/)apps/phone/[^/]+/(?:[^/]+/)*iOS/(?:[^/]+/)*[^/]+\.swift$")


class Telemetry:

    def __init__(self, root, wid):
        self.path = root / "state/workers" / f"{wid}.events.jsonl"
        self.cache = root / "state/workers/.tele" / f"{wid}.json"
        self.root, self.wid = root, wid

    def transcripts(self, agg, cfg, sid):
        folders = {}
        for known in agg["tx"]:
            try:
                parts = Path(known).relative_to(cfg).parts
            except ValueError:
                continue
            if len(parts) > 1 and parts[1] in (sid, f"{sid}.jsonl"):
                folders[parts[0]] = 1
        cwd = run_info(self.root, self.wid)["cwd"]
        if cwd:
            for d in (cwd, os.path.realpath(cwd)):
                folders[re.sub(r"[^A-Za-z0-9]", "-", d)] = 1
        paths = [x for folder in folders for x in session_files(cfg, folder, sid)]
        if paths:
            return paths, False
        last = agg.setdefault("txsearch", {}).get(sid)
        t = now()
        if last is not None and 0 <= t - last < TX_SEARCH_EVERY:
            return [], False
        agg["txsearch"][sid] = t
        paths = [*cfg.glob(f"*/{sid}.jsonl"), *cfg.glob(f"*/{sid}/subagents/*.jsonl")]
        for path in paths:
            agg["tx"].setdefault(str(path), 0)
        return paths, True

    def load(self):
        try:
            st = self.path.stat()
        except OSError:
            return None
        try:
            agg = json.loads(self.cache.read_text())
            if (
                agg.get("v") != COUNT_V
                or agg.get("ino") != st.st_ino
                or agg.get("off", 0) > st.st_size
            ):
                raise ValueError
        except (OSError, ValueError):
            agg = json.loads(json.dumps(EMPTY))
            agg["ino"] = st.st_ino
        changed = st.st_size > agg["off"]
        if changed:
            with open(self.path, "rb") as f:
                f.seek(agg["off"])
                data = f.read()
            end = data.rfind(b"\n") + 1
            for raw in data[:end].splitlines():
                try:
                    self.feed(agg, json.loads(raw), st.st_mtime)
                except (ValueError, TypeError, AttributeError):
                    continue
            agg["off"] += end
            if len(agg["pending"]) > 200:
                agg["pending"] = dict(list(agg["pending"].items())[-50:])
        changed = self.read_transcripts(agg) or changed
        if changed:
            try:
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                tmp = self.cache.with_suffix(".tmp")
                tmp.write_text(json.dumps(agg))
                tmp.replace(self.cache)
            except OSError:
                pass
        agg["mtime"] = st.st_mtime
        return agg

    @staticmethod
    def bill(agg, mid, usage):
        old = agg["seen"].get(mid) or [0, 0, 0, 0]
        new = [max(o, int(usage.get(k) or 0)) for o, k in zip(old, USAGE_KEYS)]
        for field, o, n in zip(("in", "out", "cr", "cw"), old, new):
            agg[field] += n - o
        agg["seen"][mid] = new

    def read_transcripts(self, agg):
        cfg = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
        changed = False
        for sid in agg["sids"]:
            paths, searched = self.transcripts(agg, cfg, sid)
            changed = changed or searched
            for path in paths:
                off = agg["tx"].get(str(path), 0)
                try:
                    if path.stat().st_size == off:
                        continue
                    with open(path, "rb") as f:
                        if path.stat().st_size < off:
                            off = 0
                        f.seek(off)
                        data = f.read()
                except FileNotFoundError:
                    continue
                except OSError as e:
                    say(f"cannot read transcript {path}: {e.strerror}")
                    continue
                end = data.rfind(b"\n") + 1
                for raw in data[:end].splitlines():
                    try:
                        msg = json.loads(raw).get("message") or {}
                        if msg.get("id") and msg.get("usage"):
                            self.bill(agg, msg["id"], msg["usage"])
                    except (ValueError, TypeError, AttributeError):
                        continue
                agg["tx"][str(path)] = off + end
                changed = changed or end > 0
        return changed

    @classmethod
    def feed(cls, agg, ev, mtime):
        ts = ev.get("_ts") or mtime
        agg["last_ts"] = ts
        typ = ev.get("type")
        msg = ev.get("message") or {}
        sid = str(ev.get("session_id") or "")
        if sid and sid not in agg["sids"] and re.fullmatch(r"[0-9a-f-]+", sid):
            agg["sids"].append(sid)
        if typ == "assistant":
            if msg.get("usage"):
                cls.bill(agg, msg.get("id"), msg["usage"])
            for b in msg.get("content") or []:
                if not isinstance(b, dict) or b.get("type") != "tool_use":
                    continue
                agg["calls"] += 1
                agg["last_tool"] = ts
                name, inp = b.get("name") or "?", b.get("input") or {}
                if name in ("Edit", "Write", "MultiEdit", "NotebookEdit"):
                    agg["edited"] = True
                if agg["edited"]:
                    agg["np"] += 1
                cmd = inp.get("command") if name == "Bash" else None
                fp = str(inp.get("file_path") or "")
                if (
                    name in ("Edit", "Write", "MultiEdit")
                    and SWIFT_VIEW_RE.search(fp)
                    and "/UITests/" not in fp
                    and "/Tests/" not in fp
                ):
                    agg["swift_edits"] = agg.get("swift_edits", 0) + 1
                if is_hot_cmd(cmd):
                    agg["ios_hot"] = agg.get("ios_hot", 0) + 1
                elif is_ios_build_cmd(cmd):
                    if is_test_mode_build(cmd):
                        agg["ios_test_builds"] = agg.get("ios_test_builds", 0) + 1
                    elif agg.get("swift_edits", 0) >= 1:
                        agg["ios_builds"] = agg.get("ios_builds", 0) + 1
                if str(inp.get("file_path") or "").endswith(".progress") or (
                    cmd and re.search(r">>?\s*\S*\.progress\b", cmd)
                ):
                    agg["np"] = 0
                poll = name == "Monitor" or bool(cmd and is_poll(cmd))
                job = WAIT_JOB_RE.search(cmd) if poll and cmd else None
                agg["wait_job"] = (job.group(1) or job.group(2)) if job else None
                if not poll:
                    agg["last_work"] = ts
                agg["last_cmd"] = clip(
                    f"{name} {cmd or inp.get('file_path') or inp.get('description') or ''}", 90
                )
                agg["pending"][b.get("id") or str(agg["calls"])] = [name, cmd or "", ts, poll]
        elif typ == "user":
            for b in msg.get("content") or []:
                if not isinstance(b, dict) or b.get("type") != "tool_result":
                    continue
                ent = agg["pending"].pop(b.get("tool_use_id") or "", [None, ""])
                name, cmd = ent[0], ent[1]
                if name and not (len(ent) > 3 and ent[3]):
                    agg["last_work"] = ts
                if name != "Bash" or not cmd:
                    continue
                out = result_text(b.get("content"))
                err = bool(b.get("is_error"))
                if not err and (
                    re.search(r"\bgit\b[^|;&]*\bcommit\b", cmd)
                    and not re.search(r"nothing to commit|error|fatal", out)
                    or examplelib_progress(cmd, out)
                ):
                    agg["commits"] += 1
                    agg["np"] = 0
                    agg["last_commit"] = ts
                elif not err and TEST_RE.search(cmd) and not FAIL_RE.search(out):
                    agg["greens"] += 1
                    agg["np"] = 0
                if len(ent) > 3 and ent[3] and STILL_WAITING_RE.search(out) and agg["edited"]:
                    agg["np"] = max(0, agg["np"] - 1)
                if is_poll(cmd) or not (
                    err
                    or FAIL_RE.search(out)
                    or TEST_RE.search(cmd)
                    or cmd_key(cmd).startswith("bg -- ")
                ):
                    continue
                key = h(cmd_key(cmd) + "\0" + str(err) + "\0" + norm(out, 300))
                agg["rep"][key] = agg["rep"].get(key, 0) + 1
                if agg["rep"][key] >= 2 and agg["rep"][key] >= max(agg["rep"].values()):
                    agg["rep_ev"] = norm(cmd, 70)
                if len(agg["rep"]) > 3000:
                    agg["rep"] = {k: v for k, v in agg["rep"].items() if v > 1}
        elif typ == "result":
            agg["last_work"] = ts
            agg["cost"] = ev.get("total_cost_usd")
            agg["final"] = str(ev.get("result") or "")[:300]
            u = ev.get("usage") or {}
            agg["floor"] = [int(u.get(k) or 0) for k in USAGE_KEYS]


def totals(agg):
    if not agg:
        return 0, 0, 0, 0
    counted = (agg["in"], agg["out"], agg["cr"], agg["cw"])
    floor = agg.get("floor")
    return tuple(floor) if floor and sum(floor) > sum(counted) else counted


def weighted(agg):
    i, o, cr, cw = totals(agg)
    return int(i + o + cw + 0.1 * cr)


def dollars(agg, lane, lim):
    p = lim["PRICE"].get(lane)
    if not agg or not p:
        return None
    if agg.get("cost") is not None:
        return float(agg["cost"])
    i, o, cr, cw = totals(agg)
    return (i * p[0] + o * p[1] + cr * p[2] + cw * p[3]) / 1e6


def units(root):
    fake = os.environ.get("BOARD_UNITS")
    if fake:
        out = []
        for line in Path(fake).read_text().splitlines():
            p = line.split("\t")
            if len(p) >= 2 and p[0]:
                out.append((p[0], float(p[1])))
        return out
    try:
        names = subprocess.run(
            [
                "systemctl",
                "--user",
                "list-units",
                "mdaai-w-*",
                "--state=active",
                "--no-legend",
                "--plain",
            ],
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout.split()
        names = [n for n in names if n.startswith("mdaai-w-") and n.endswith(".service")]
        if not names:
            return []
        out = subprocess.run(
            ["systemctl", "--user", "show", "--timestamp=unix", "-p", "Id,ActiveEnterTimestamp"]
            + names,
            capture_output=True,
            text=True,
            timeout=5,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    res, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line.strip():
            if cur.get("Id"):
                t = re.sub(r"[^\d.]", "", cur.get("ActiveEnterTimestamp", "")) or str(now())
                res.append((cur["Id"][len("mdaai-w-") : -len(".service")], float(t)))
            cur = {}
            continue
        k, _, v = line.partition("=")
        cur[k] = v
    return res


def run_info(root, wid):
    try:
        text = (root / "state/workers" / f"{wid}.run.sh").read_text(errors="replace")
    except OSError:
        text = ""
    extlane = "extlane -p" in text
    m = re.search(r'--model\s+"?([A-Za-z0-9._-]+)', text)
    model = m.group(1) if m else ""
    if not model:
        r = re.search(r'^runc\s+"?([A-Za-z0-9._-]+)', text, re.M)
        model = r.group(1) if r else ""
    c = re.search(r'^cd\s+"?([^"\n|]+?)"?\s*(\|\||$)', text, re.M)
    brief = None
    for q in re.findall(r'"(/[^"$]+\.md)"', text):
        if "/state/rules/" not in q:
            brief = q
            break
    if not brief and (root / "state/workers" / f"{wid}.brief.md").exists():
        brief = str(root / "state/workers" / f"{wid}.brief.md")
    return {
        "lane": lane_of(model, extlane),
        "model": model or ("extlane" if extlane else "?"),
        "cwd": c.group(1) if c else None,
        "brief": brief,
    }


def brief_overrides(brief):
    try:
        text = Path(brief).read_text(errors="replace") if brief else ""
    except OSError:
        text = ""
    lr = re.search(r"^\s*LONGRUN:\s*(.+?)\s+(\d+)\s*(?:min)?\s*$", text, re.M)
    op = re.search(r"^\s*OPUS:\s*(\S.*)$", text, re.M)
    return (
        int(lr.group(2)) if lr else None,
        lr.group(1).strip() if lr else "",
        op.group(1).strip() if op else None,
    )


def progress_minutes(root, wid, t):
    try:
        data = json.loads((root / "state/cards/progress.json").read_text())
    except (OSError, ValueError):
        return None
    e = data.get(wid) if isinstance(data, dict) else None
    if e is None and isinstance(data, dict) and isinstance(data.get("workers"), dict):
        e = data["workers"].get(wid)
    if isinstance(e, dict):
        e = next(
            (
                e[k]
                for k in ("last_progress", "last_progress_t", "progress_t", "t", "last")
                if k in e
            ),
            None,
        )
    if isinstance(e, (int, float)):
        return max(0, int((t - e) / 60))
    if isinstance(e, str):
        try:
            from datetime import datetime

            return max(0, int((t - datetime.fromisoformat(e).timestamp()) / 60))
        except ValueError:
            return None
    return None


def _tsv_epoch(ts):
    import time

    try:
        return time.mktime(time.strptime(ts.strip()[:19], "%Y-%m-%d %H:%M:%S"))
    except (ValueError, OverflowError):
        return None


_PASS = {}


def _shopapp_log():
    repo = os.environ.get("BOARD_SHOPAPP_REPO")
    if not repo:
        if os.environ.get("BOARD_UNITS"):
            return []
        repo = "/opt/mdaai/work/shopapp"
    try:
        out = subprocess.run(
            ["git", "-C", repo, "log", "--all", "--since=12 hours ago", "--format=%ct%x00%B%x00"],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=10,
        ).stdout.split("\0")
        return [(int(ct), msg) for ct, msg in zip(out[0::2], out[1::2])]
    except (OSError, ValueError, subprocess.SubprocessError):
        return []


def _card_commit_times(wid):
    base = re.sub(r"-(R\d+|FIX\d*)$", "", wid)
    log = _PASS.get("git")
    if log is None:
        log = _shopapp_log()
        if "git" in _PASS:
            _PASS["git"] = log
    return [ct for ct, msg in log if base in msg]


def _extlane_tree_activity(root, wid):
    import re as _re, subprocess as _sp

    try:
        m = _re.search(
            r'^cd "([^"]+)"',
            (Path(root) / "state/workers" / f"{wid}.run.sh").read_text(errors="replace"),
            _re.M,
        )
        if not m:
            return None
        cwd = m.group(1)
        ts = [
            int(
                (
                    _sp.run(
                        ["git", "--no-optional-locks", "-C", cwd, "log", "-1", "--format=%ct"],
                        capture_output=True,
                        text=True,
                        timeout=5,
                    ).stdout
                    or "0"
                ).strip()
                or 0
            )
        ]
        st = _sp.run(
            ["git", "--no-optional-locks", "-C", cwd, "status", "--porcelain", "-uall"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
        for l in st.splitlines()[:300]:
            f = Path(cwd) / l[3:].split(" -> ")[-1]
            try:
                ts.append(f.stat().st_mtime)
            except OSError:
                pass
        return max(ts) or None
    except (OSError, ValueError, _sp.SubprocessError):
        return None


def _bg_log_sig(root, job):
    try:
        with open(Path(root) / "state/out" / f"bg-{job}.log", "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    t = " / ".join([l.strip() for l in tail if l.strip() and not l.startswith("BG-END ")][-3:])
    if not t:
        return ""
    t = t.replace(job, "J")
    t = re.sub(r"\b[0-9a-f]{7,64}\b", "H", t)
    t = re.sub(r"\d{4}-\d\d-\d\d[T ]?(\d\d:\d\d(:\d\d)?)?Z?|\d\d:\d\d:\d\d", "T", t)
    t = re.sub(r"\b(wall|wait|ship|peak|took|elapsed|dur|rss|mem)=\S+", r"\1=N", t)
    t = re.sub(r"-\d{4}T\d{6}\b", "-T", t)
    t = re.sub(r"\b\d+(\.\d+)?\s?(ms|s|sec|min|m|h|G|M|K|KB|MB|GB|KiB|MiB|GiB|B)\b", "N", t)
    return "|" + re.sub(r"\s+", " ", t)[:300]


def bg_repeat(root, wid, lines=None, since=None):
    if lines is None:
        try:
            with open(root / "state/inbox/inbox.tsv", "rb") as f:
                f.seek(0, 2)
                f.seek(max(0, f.tell() - 400000))
                lines = f.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return 0, ""
    counts, ev = {}, ""
    commits = _card_commit_times(wid)
    prev_t = None
    for line in lines:
        p = line.split("\t")
        if len(p) < 6 or p[1] != "bg" or not bg_owned(p[2], wid):
            continue
        t_line = _tsv_epoch(p[0])
        if since is not None and t_line is not None and t_line < since:
            continue
        if prev_t is not None and t_line is not None and any(prev_t < c <= t_line for c in commits):
            counts = {}
        if t_line is not None:
            prev_t = t_line
        fam = re.sub(r"\d+$", "", p[2])
        if p[3] == "DID":
            counts = {k: v for k, v in counts.items() if not k.startswith(fam + "|")}
        elif p[3] == "DIDNT" and p[4] != "WHY:FAILED":
            if "ci-local: NOTE diff touches" in p[5]:
                continue
            k = fam + "|" + norm(p[5].replace(p[2], ""), 200) + _bg_log_sig(root, p[2])
            counts[k] = counts.get(k, 0) + 1
            if counts[k] >= max(counts.values()):
                ev = p[5][:70]
    return (max(counts.values()) if counts else 0), ev


def extlane_calls(root, wid):
    try:
        return sum(
            1 for l in (root / "state/extlane/usage.tsv").read_text().splitlines() if f"\t{wid}\t" in l
        )
    except OSError:
        return 0


QWAIT_STALE = (
    180
)


def qwait_seconds(root, wid, start, t):
    return qwait_info(root, wid, start, t)["sec"]


def qwait_info(root, wid, start, t):
    out = Path(root) / "state" / "out"
    iv, opened = [], []
    for job in bg_index(root)["qwait"]:
        f = out / f"bg-{job}.qwait"
        rec = bg_owner(root, job)
        if not (job == wid or (rec == wid if rec else job.startswith(wid + "-"))):
            continue
        try:
            lines, mt = f.read_text().splitlines(), f.stat().st_mtime
        except OSError:
            continue
        b, holder = None, ""
        for ln in lines:
            p = ln.split(None, 2)
            if len(p) < 2:
                continue
            try:
                ts = float(p[1])
            except ValueError:
                continue
            ev, h = p[0], (p[2].strip() if len(p) > 2 else "")
            if ev == "B":
                if b is not None:
                    iv.append((b, min(ts, b + QWAIT_STALE)))
                b, holder = ts, h
            elif ev == "H" and b is not None:
                holder = h or holder
            elif ev == "E" and b is not None:
                iv.append((b, ts))
                b = None
        if b is not None:
            z = min(t, max(mt, b) + QWAIT_STALE)
            iv.append((b, z))
            if z >= t:
                opened.append((b, holder or "unknown", job))
    tot, cur = 0.0, None
    for a, z in sorted((max(a, start), min(z, t)) for a, z in iv):
        if z <= a:
            continue
        if cur and a <= cur[1]:
            cur[1] = max(cur[1], z)
        else:
            if cur:
                tot += cur[1] - cur[0]
            cur = [a, z]
    if cur:
        tot += cur[1] - cur[0]
    o = min(opened) if opened else None
    return {
        "sec": tot,
        "holder": o[1] if o else None,
        "job": o[2] if o else None,
        "open_min": round((t - max(o[0], start)) / 60, 1) if o else 0,
    }


RUNNING_TOOL_MAX = (
    12
)


_BG_SNAP = {}


BG_IDX_V = 1


def _load_bg_index(path):
    try:
        with open(path) as f:
            data = json.load(f)
        if data["v"] != BG_IDX_V:
            return {}
        for e in data["owners"].values():
            if [type(x) for x in e] != [int, int, int, str]:
                return {}
        return dict(data["owners"].items())
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
        return {}


def _save_bg_index(path, owners):
    tmp = f"{path}.{os.getpid()}.tmp"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(tmp, "w") as f:
            json.dump({"v": BG_IDX_V, "owners": owners}, f)
        os.replace(tmp, path)
    except OSError:
        try:
            os.unlink(tmp)
        except OSError:
            pass


def bg_index(root, save=False):
    base = os.path.join(str(root), "state", "out")
    if base in _BG_SNAP:
        return _BG_SNAP[base]
    snap = {"owner": {}, "log": [], "qwait": []}
    try:
        with os.scandir(base) as it:
            entries = [e for e in it if e.name.startswith("bg-")]
    except OSError:
        return snap
    path = os.path.join(str(root), "state", "workers", ".tele", "bg-owner.index")
    old, new = _load_bg_index(path), {}
    for e in entries:
        job, _, suf = e.name[3:].rpartition(".")
        if suf in ("log", "qwait"):
            snap[suf].append(job)
        if suf != "owner":
            continue
        try:
            st = e.stat()
            key = [st.st_size, st.st_mtime_ns, st.st_ctime_ns]
        except OSError:
            key = None
        hit = old.get(job)
        if key and hit and hit[:3] == key:
            snap["owner"][job] = hit[3]
            new[job] = hit
            continue
        rec = _read_owner(base, job)
        snap["owner"][job] = rec or ""
        if key and rec is not None:
            new[job] = [*key, rec]
    snap["absent"] = {j for j in snap["log"] + snap["qwait"] if j not in snap["owner"]}
    if save and new != old:
        _save_bg_index(path, new)
    return snap


def _read_owner(base, job):
    if job in _BG_SNAP.get(base, {}).get("absent", ()):
        return ""
    path = os.path.join(base, f"bg-{job}.owner")
    try:
        with open(path) as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""
    except (OSError, ValueError) as e:
        say(f"cannot read bg owner file {path}: {e}")
        return None


def bg_owner(root, job):
    base = os.path.join(str(root), "state", "out")
    snap = _BG_SNAP.get(base)
    if snap is None:
        return _read_owner(base, job) or ""
    if job not in snap["owner"]:
        snap["owner"][job] = _read_owner(base, job) or ""
    return snap["owner"][job]


def bg_jobs(root, wid):
    ix = bg_index(root)
    jobs = {j for j in ix["log"] if j.startswith(f"{wid}-")}
    jobs.update(j for j, rec in ix["owner"].items() if rec == wid)
    return sorted(j for j in jobs if bg_owned_in(root, j, wid))


def bg_owned_in(root, job, wid):
    rec = bg_owner(root, job)
    return rec == wid if rec else job.startswith(wid + "-")


def bg_signal(root, job):
    out = Path(root) / "state" / "out"
    ts = []
    for suf in ("log", "qwait", "alive"):
        try:
            ts.append((out / f"bg-{job}.{suf}").stat().st_mtime)
        except OSError:
            pass
    return max(ts) if ts else None


def hang_state(root, wid, agg, start, t, prog_min=None, extlane_last=None, actives=()):
    agg = agg or {}
    last = [start]
    lw = agg.get("last_work", agg.get("last_tool"))
    for x in (lw, agg.get("last_commit"), extlane_last):
        if x:
            last.append(x)
    running = None
    for ent in (agg.get("pending") or {}).values():
        if len(ent) > 3 and not ent[3] and ent[2] and t - ent[2] < RUNNING_TOOL_MAX * 60:
            running = ent
    if running:
        last.append(t)
    if prog_min is not None:
        last.append(t - prog_min * 60)
    bgs = []
    for job in bg_jobs(root, wid):
        s = bg_signal(root, job)
        if s:
            last.append(s)
            bgs.append((job, s))
    hang = max(0.0, (t - max(last)) / 60)
    waits = []
    if running:
        waits.append(f"running {clip(running[0] + ' ' + (running[1] or ''), 60)}")
    for job in actives:
        s = dict(bgs).get(job)
        waits.append(
            f"bg {job} live, log silent {((t - s) / 60):.0f}m" if s else f"bg {job} live, no log"
        )
    if not actives and bgs:
        job, s = max(bgs, key=lambda x: x[1])
        waits.append(f"bg {job} ENDED/dead {((t - s) / 60):.0f}m ago")
    if not waits:
        waits.append("nothing (no live bg, no tool in flight)")
    last_cmd = agg.get("last_cmd") or "-"
    return round(hang, 1), f"last={last_cmd} waits={'; '.join(waits)}"


def all_active_bgs():
    fake = os.environ.get("BOARD_BGALL")
    if fake:
        try:
            return [l.strip() for l in Path(fake).read_text().splitlines() if l.strip()]
        except OSError:
            return []
    if os.environ.get("BOARD_UNITS"):
        return []
    rc, out = sh(
        [
            "systemctl",
            "--user",
            "list-units",
            "mdaai-bg-*",
            "--state=active",
            "--no-legend",
            "--plain",
        ]
    )
    return [
        n[len("mdaai-bg-") : -len(".service")]
        for n in out.split()
        if n.startswith("mdaai-bg-") and n.endswith(".service")
    ]


def _bg_counters(job):
    fake = os.environ.get("BOARD_BGCOUNTERS")
    if fake:
        try:
            for l in Path(fake).read_text().splitlines():
                p = l.split()
                if len(p) >= 3 and p[0] == job:
                    return int(p[1]), int(p[2])
        except (OSError, ValueError):
            pass
        return None
    if os.environ.get("BOARD_UNITS"):
        return None
    try:
        out = subprocess.run(
            [
                "systemctl",
                "--user",
                "show",
                f"mdaai-bg-{job}",
                "-p",
                "CPUUsageNSec",
                "-p",
                "IOReadBytes",
                "-p",
                "IOWriteBytes",
            ],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout
        kv = dict(l.split("=", 1) for l in out.splitlines() if "=" in l)
        num = lambda k: (
            int(kv[k]) if kv.get(k, "").isdigit() else 0
        )
        io = sum(v for v in (num("IOReadBytes"), num("IOWriteBytes")) if v < 1 << 63)
        if not kv.get("CPUUsageNSec", "").isdigit():
            return None
        return int(kv["CPUUsageNSec"]), io
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


def _bg_pids(job):
    fake = os.environ.get("BOARD_BGPIDS")
    if fake:
        try:
            for l in Path(fake).read_text().splitlines():
                p = l.split()
                if p and p[0] == job:
                    return sorted(int(x) for x in p[1:])
        except (OSError, ValueError):
            pass
        return None
    if os.environ.get("BOARD_UNITS"):
        return None
    try:
        cg = subprocess.run(
            ["systemctl", "--user", "show", f"mdaai-bg-{job}", "-p", "ControlGroup", "--value"],
            capture_output=True,
            text=True,
            timeout=10,
        ).stdout.strip()
        if not cg:
            return None
        return sorted(
            int(x)
            for x in (Path("/sys/fs/cgroup") / cg.lstrip("/") / "cgroup.procs").read_text().split()
        )
    except (ValueError, OSError, subprocess.SubprocessError):
        return None


def bg_extra_progress(root, job, t):
    out = Path(root) / "state" / "out"
    best = 0.0
    pids = _bg_pids(job)
    if pids is not None:
        f = out / f"bg-{job}.pids"
        prev, chg = None, 0.0
        try:
            d = json.loads(f.read_text())
            prev, chg = d["pids"], float(d.get("c", 0))
        except (OSError, ValueError, KeyError, TypeError):
            pass
        if prev is not None and prev != pids:
            chg = t
        if prev != pids:
            try:
                f.write_text(json.dumps({"pids": pids, "c": round(chg)}) + "\n")
            except OSError:
                pass
        best = max(best, chg)
    try:
        paths = (out / f"bg-{job}.progress").read_text().split()
    except OSError:
        paths = []
    for p in paths:
        pp = Path(p)
        try:
            cands = [pp] + (list(pp.iterdir()) if pp.is_dir() else [])
        except OSError:
            cands = [pp]
        for c in cands:
            try:
                best = max(best, c.stat().st_mtime)
            except OSError:
                pass
    return best


def bg_cpu_busy(root, job, t, min_share=0.05, min_io=65536, grace=900):
    cur = _bg_counters(job)
    if cur is None:
        return False
    f = Path(root) / "state/out" / f"bg-{job}.cpu"
    prev, last_prog = None, 0.0
    try:
        d = json.loads(f.read_text())
        prev = (float(d["t"]), int(d["cpu"]), int(d["io"]))
        last_prog = float(d.get("p", 0))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    progressed = False
    if prev and cur[0] >= prev[1] and cur[1] >= prev[2]:
        dt = max(t - prev[0], 1.0)
        progressed = cur[1] - prev[2] >= min_io or (cur[0] - prev[1]) / 1e9 / dt >= min_share
    if progressed:
        last_prog = t
    if not prev or t - prev[0] >= 30 or cur[0] < prev[1] or cur[1] < prev[2] or progressed:
        try:
            f.write_text(
                json.dumps({"t": round(t), "cpu": cur[0], "io": cur[1], "p": round(last_prog)})
                + "\n"
            )
        except OSError:
            pass
    return progressed or (last_prog > 0 and t - last_prog < grace)


def bg_predecessor(root, job):
    try:
        v = (Path(root) / "state/out" / f"bg-{job}.after").read_text().split()
        if v:
            return v[0]
    except OSError:
        pass
    cmd = ""
    fake = os.environ.get("BOARD_BGCMD")
    if fake:
        try:
            for l in Path(fake).read_text().splitlines():
                if l.startswith(job + " "):
                    cmd = l[len(job) + 1 :]
        except OSError:
            pass
    elif not os.environ.get("BOARD_UNITS"):
        cmd = sh(["systemctl", "--user", "show", f"mdaai-bg-{job}", "-p", "ExecStart", "--value"])[
            1
        ]
    m = re.search(r"\b(?:until|while)\b[^;]*?state/out/bg-([A-Za-z0-9][A-Za-z0-9_.-]*?)\.log", cmd)
    return m.group(1) if m and m.group(1) != job else None


def bg_pred_done(root, pred):
    try:
        if "LOOPDONE" in (Path(root) / "state/out" / f"bg-{pred}.log").read_text(errors="replace"):
            return True
    except OSError:
        pass
    try:
        return bool(
            re.search(
                r"^[^\t]*\tbg\t" + re.escape(pred) + r"\t",
                (Path(root) / "state/inbox/inbox.tsv").read_text(errors="replace"),
                re.M,
            )
        )
    except OSError:
        return False


def bg_lock_wait(root, job):
    try:
        lines = (
            (Path(root) / "state/out" / f"bg-{job}.log").read_text(errors="replace").splitlines()
        )
    except OSError:
        return None
    last = next((l for l in reversed(lines) if l.strip()), "")
    m = re.search(r"waiting for [^(]*lock \((/[^)\s]+)\)\s*$", last)
    if not m:
        return None
    path, holder = m.group(1), None
    fake = os.environ.get("BOARD_LOCKHOLDER")
    if fake:
        try:
            for l in Path(fake).read_text().splitlines():
                a = l.split()
                if len(a) == 2 and a[0] == path:
                    holder = a[1]
        except OSError:
            pass
    else:
        for pid in re.findall(r"\d+", sh(["fuser", path])[1]):
            try:
                cg = Path(f"/proc/{pid}/cgroup").read_text()
            except OSError:
                continue
            g = re.search(r"mdaai-bg-([^/\s]+?)\.service", cg)
            if g and g.group(1) != job:
                holder = g.group(1)
                break
    return (path, holder) if holder and holder != job else None


def bg_wait_note_due(root, job, t, every=1800):
    f = Path(root) / "state/out" / f"bg-{job}.waitnote"
    try:
        if t - float(f.read_text().split()[0]) < every:
            return False
    except (OSError, ValueError, IndexError):
        pass
    try:
        f.write_text(f"{t:.0f}\n")
    except OSError:
        pass
    return True


def mac_holder_text():
    d = Path(os.environ.get("MAC_SLOT_DIR") or "/tmp/mac-ios-slots")
    try:
        files = list(d.glob("hold.*.*")) + list(d.glob("holder.*"))
    except OSError:
        return ""
    txt = []
    for f in files:
        try:
            txt.append(f.read_text(errors="replace"))
        except OSError:
            pass
    return "\n".join(txt)


def mac_probe_feed():
    try:
        f = os.environ.get("HANG_MAC_PS")
        if f:
            return Path(f).read_text(errors="replace")
        r = subprocess.run(
            [
                str(Path(__file__).resolve().parent / "mac-run.sh"),
                "hangprobe",
                "--",
                "ps",
                "-axo",
                "pid=,ppid=,pcpu=,etime=,command=",
            ],
            capture_output=True,
            text=True,
            timeout=20,
            env={**os.environ, "MAC_LIGHT": "1"},
            cwd=str(Path(__file__).resolve().parent),
        )
        return r.stdout if r.returncode == 0 and r.stdout.strip() else None
    except Exception:
        return None


def mac_xcodebuild_lines(cid, feed):
    procs = {}
    for ln in feed.splitlines():
        parts = ln.split(None, 4)
        if len(parts) >= 5 and parts[0].isdigit() and parts[1].isdigit() and ":" in parts[3]:
            pid, ppid, cpu, cmd = parts[0], parts[1], parts[2], parts[4]
        else:
            p4 = ln.split(None, 3)
            if len(p4) < 4 or not p4[0].isdigit():
                continue
            pid, ppid, cpu, cmd = p4[0], None, p4[1], p4[3]
        try:
            procs[pid] = (ppid, float(cpu), cmd)
        except ValueError:
            procs[pid] = (ppid, 0.0, cmd)
    kids = {}
    for pid, (ppid, _c, _m) in procs.items():
        if ppid is not None:
            kids.setdefault(ppid, []).append(pid)
    seen = set()
    stack = [pid for pid, (_p, _c, cmd) in procs.items() if cid in cmd]
    while stack:
        pid = stack.pop()
        if pid in seen:
            continue
        seen.add(pid)
        stack.extend(kids.get(pid, []))
    return [procs[pid][1] for pid in seen if "xcodebuild" in procs[pid][2]]


def mac_prefix(cid, feed):
    if feed is None:
        return "mac: probe failed"
    xb = mac_xcodebuild_lines(cid, feed)
    if not xb:
        return "mac: no xcodebuild"
    cpu = 0.0
    for pcpu in xb:
        cpu = max(cpu, pcpu)
    runner = any("-Runner" in ln or "xctest" in ln for ln in feed.splitlines())
    state = "stuck" if cpu < 1 and not runner else "busy"
    return f"mac: xcodebuild {cpu:.1f}% runner={'yes' if runner else 'no'} {state}"


def hang_lines(rows, root=None, t=None, lim=None):
    root, t = root or ROOT, t or now()
    HG = (lim or limits(root))["HANG"]
    out = []
    for r in rows:
        h = r.get("hang_min")
        if h is not None and h >= HG["WARN"]:
            out.append(
                f"HANG {r['id']} {h:.0f} {'DECIDE' if h >= HG['DECIDE'] else 'WARN'} {r.get('hang_ev', '')}"[
                    :300
                ]
            )
    active = set(all_active_bgs())
    for job in sorted(active):
        if (Path(root) / "state/out" / f"bg-{job}.nohang").exists():
            continue
        s = bg_signal(root, job)
        if s is None:
            continue
        s = max(
            s, bg_extra_progress(root, job, t)
        )
        h = (t - s) / 60
        busy = bg_cpu_busy(root, job, t)
        pred = bg_predecessor(root, job)
        if pred and not bg_pred_done(root, pred):
            if pred in active:
                continue
            if (
                h >= HG["DECIDE"]
            ):
                out.append(
                    f"HANG bg:{job} {h:.0f} DECIDE queued behind dead predecessor bg:{pred} (not running, no LOOPDONE/DID), waiter never starts"[
                        :300
                    ]
                )
            continue
        if h >= HG["WARN"] and not busy:
            lw = bg_lock_wait(root, job)
            if (
                lw
                and lw[1] in active
                and h <= 2 * max(v["WALL"] for v in limits(root)["lane"].values())
            ):
                if bg_wait_note_due(root, job, t):
                    out.append(f"WAIT bg:{job} lock={lw[0]} holder=bg:{lw[1]} waited {h:.0f}m")
                continue
        if h >= HG["WARN"] and busy:
            continue
        if h >= HG["WARN"]:
            out.append(
                f"HANG bg:{job} {h:.0f} {'DECIDE' if h >= HG['DECIDE'] else 'WARN'} log silent {h:.0f}m (state/out/bg-{job}.log), unit still running"[
                    :300
                ]
            )
    return mac_decorate(out)


def mac_holder_ids():
    htxt = mac_holder_text()
    if not htxt:
        return set()
    ids = set()
    for ln in htxt.splitlines():
        s = ln.strip()
        if not s:
            continue
        if "\t" in s:
            lbl = s.split("\t", 1)[0].strip()
            if lbl and lbl != "?":
                ids.add(lbl)
        else:
            m = re.search(r"\blabel=(\S+)", s)
            if m:
                ids.add(m.group(1))
        for cid in re.findall(r"[A-Z]+\d{2,}-[A-Za-z0-9-]+", s):
            ids.add(cid)
    return ids


def mac_decorate(out):
    if not out:
        return out
    try:
        hids = mac_holder_ids()
        if not hids:
            return out
        ordered = sorted(hids, key=len, reverse=True)
        feed = None
        probed = False
        res = []
        for ln in out:
            m = re.match(r"HANG (bg:)?(\S+) (\d+) (WARN|DECIDE) (.*)$", ln, re.S)
            cid = None
            if m:
                is_bg, name = bool(m.group(1)), m.group(2)
                if name in hids:
                    cid = name
                elif is_bg:
                    cid = next((hid for hid in ordered if name.startswith(hid + "-")), None)
                else:
                    cid = next((hid for hid in ordered if hid.startswith(name + "-")), None)
            if cid is None:
                res.append(ln)
                continue
            if not probed:
                feed, probed = mac_probe_feed(), True
            res.append(
                f"HANG {m.group(1) or ''}{m.group(2)} {m.group(3)} {m.group(4)} {mac_prefix(cid, feed)} {m.group(5)}"[
                    :300
                ]
            )
        return res
    except Exception:
        return out


def extend_file(root, wid):
    return Path(root) / "state/workers" / f"{wid}.extend"


def granted_wall(root, wid, wall):
    try:
        return max(wall, float(extend_file(root, wid).read_text().split()[0]))
    except (OSError, ValueError, IndexError):
        return wall


def out_dir(root, wid, brief):
    try:
        m = (
            re.search(r"^\s*OUT:\s*(/\S+)", Path(brief).read_text(errors="replace"), re.M)
            if brief
            else None
        )
    except OSError:
        m = None
    if m:
        return Path(m.group(1).rstrip("/.,;"))
    return (
        (Path(root) / "tmp" / wid)
        if os.environ.get("BOARD_UNITS")
        else (Path("/opt/mdaai/work/tmp") / wid)
    )


def artefact_sig(root, wid, brief, inbox_lines=None, cap=3000):
    newest, n = 0.0, 0
    try:
        for dp, _dn, fns in os.walk(out_dir(root, wid, brief)):
            for fn in fns:
                n += 1
                if n > cap:
                    break
                try:
                    newest = max(newest, os.stat(os.path.join(dp, fn)).st_mtime)
                except OSError:
                    pass
            if n > cap:
                break
    except OSError:
        pass
    try:
        prog = (Path(root) / "state/workers" / f"{wid}.progress").stat().st_mtime
    except OSError:
        prog = 0.0
    dids = sum(
        1
        for l in (inbox_lines or [])
        if "\tbg\t" in l
        and "\tDID\t" in l
        and bg_owned(l.split("\t")[2] if l.count("\t") > 2 else "", wid)
    )
    return [newest, prog, dids]


def artefact_np(root, wid, brief, calls, np_, inbox_lines=None):
    if not np_:
        return np_
    f = Path(root) / "state/workers/.tele" / f"{wid}.art.json"
    sig = artefact_sig(root, wid, brief, inbox_lines)
    try:
        old = json.loads(f.read_text())
    except (OSError, ValueError):
        old = None
    if old is None or old.get("sig") != sig:
        base = calls if (old is not None or sig[0] or sig[1] or sig[2]) else 0
        old = {"sig": sig, "calls": base}
        try:
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(json.dumps(old))
        except OSError:
            pass
    return min(np_, max(0, calls - old["calls"]))


def evaluate(root=None, t=None, lim=None, inbox_lines=None):
    base = os.path.join(str(root or ROOT), "state", "out")
    _BG_SNAP[base] = bg_index(root or ROOT, save=True)
    _PASS["git"] = None
    try:
        return _evaluate(root, t, lim, inbox_lines)
    finally:
        _BG_SNAP.pop(base, None)
        _PASS.clear()


def _evaluate(root=None, t=None, lim=None, inbox_lines=None):
    root, t, lim = root or ROOT, t or now(), lim or limits(root or ROOT)
    rows = []
    for wid, launch_start in units(root):
        start = launch_start
        ri = run_info(root, wid)
        lane = ri["lane"]
        L = dict(lim["lane"].get(lane) or lim["lane"]["opus"])
        if lane == "extlane" and str(ri.get("model", "")).startswith("claude"):
            L = dict(lim["lane"].get("opus" if "opus" in ri["model"] else "sonnet") or L)
            L["TOKENS"] = 0
        lr_min, lr_why, _ = brief_overrides(ri["brief"])
        if lr_min:
            base = L.get("WALL") or 120
            L["TOKENS"] = (L.get("TOKENS") or 0) * max(1.0, lr_min / base)
            L["WALL"] = lr_min
        agg = Telemetry(root, wid).load() if lane != "extlane" else None
        slot_mtime = None
        if (
            lane == "extlane"
        ):
            mk = Path(root) / "state/workers" / (wid + ".slot")
            if mk.exists():
                slot_mtime = mk.stat().st_mtime
                start = slot_mtime if slot_mtime >= launch_start else t
            else:
                start = t
        raw_min = max(0, (t - start) / 60)
        qi = (
            qwait_info(root, wid, start, t)
            if lane != "extlane"
            else {"sec": 0, "holder": None, "job": None, "open_min": 0}
        )
        q_min = qi["sec"] / 60
        run_min = max(
            0, raw_min - q_min
        )
        w = weighted(agg) if agg else 0
        last = (agg or {}).get("last_tool")
        if lane == "extlane":
            try:
                last = (root / "state/workers" / f"{wid}.log").stat().st_mtime
            except OSError:
                last = None
            last = (
                max([x for x in (last, _extlane_tree_activity(root, wid)) if x] or [None])
                if (last or _extlane_tree_activity(root, wid))
                else None
            )
        extlane_last = last if lane == "extlane" else None
        try:
            ev_m = (root / "state/workers" / f"{wid}.events.jsonl").stat().st_mtime
            last = ev_m if last is None else max(last, ev_m)
        except OSError:
            pass
        if last is None:
            last = start
        idle = None if last is None else max(0, (t - last) / 60)
        waiting = active_bgs(wid) if idle is not None and idle > lim["WARN"]["IDLE"] else []
        if not waiting and idle is not None and idle > lim["WARN"]["IDLE"]:
            pg = post_gate(root, wid)
            waiting = [f"postgate:{pg}"] if pg else []
        rep = max((agg or {}).get("rep", {}).values() or [0])
        np_ = (agg or {}).get("np", 0)
        np_ = artefact_np(root, wid, ri["brief"], (agg or {}).get("calls", 0), np_, inbox_lines)
        bg_since = max(slot_mtime, launch_start) if slot_mtime is not None else launch_start
        bgr, bgev = bg_repeat(root, wid, inbox_lines, since=bg_since)
        prog = progress_minutes(root, wid, t)
        stop, warn = [], []
        fr, R, NP = lim["WARN"]["FRACTION"], lim["LOOP"]["REPEAT"], lim["LOOP"]["NOPROGRESS"]
        NP = lim["LOOP"].get(f"NOPROGRESS_{lane.upper()}", NP)
        HG = lim["HANG"]
        hang, hang_ev = hang_state(root, wid, agg, start, t, prog, extlane_last)
        if hang >= HG["WARN"]:
            hang, hang_ev = hang_state(
                root, wid, agg, start, t, prog, extlane_last, waiting or active_bgs(wid)
            )
        progressing = hang < HG["WARN"]
        W = L.get("WALL") or 0
        G = granted_wall(root, wid, W) if W else 0
        cap = W * (1 + HG["EXTMAX"])
        extend_to = None
        qwait_alarm = None
        QC = lim["QWAIT"]["CAP"]
        if QC and q_min > QC:
            qwait_alarm = f"QWAIT {q_min:.0f}>{QC:.0f}min queued" + (
                f"; waiting now {qi['open_min']:.0f}m on {qi['holder']} (bg:{qi['job']})"
                if qi["holder"]
                else "; not waiting now"
            )
            warn.append(qwait_alarm)
        if W and run_min > G:
            if progressing and G < cap - 0.01:
                extend_to = min(G + HG["STEP"], cap)
                warn.append(
                    f"EXTEND wall {G:.0f}->{extend_to:.0f}min (progress {hang:.0f}m ago, max {cap:.0f})"
                )
            else:
                stop.append(
                    (
                        "LIMIT",
                        f"wall {run_min:.0f}>{G:.0f}min"
                        + (f" (extended from {W:.0f})" if G > W else "")
                        + (f" (+queue {q_min:.0f})" if q_min >= 1 else "")
                        + (" LONGRUN" if lr_min else "")
                        + (
                            f"; no progress {hang:.0f}m"
                            if not progressing
                            else "; extend max reached"
                        ),
                    )
                )
        elif W and run_min > fr * G:
            warn.append(f"wall {run_min:.0f}/{G:.0f}min")
        if L.get("TOKENS") and w > L["TOKENS"]:
            stop.append(("LIMIT", f"tokens {w / 1e6:.2f}M>{L['TOKENS'] / 1e6:.1f}M"))
        elif L.get("TOKENS") and w > fr * L["TOKENS"]:
            warn.append(f"tokens {w / 1e6:.2f}/{L['TOKENS'] / 1e6:.1f}M")
        dead = dead_wait(root, (agg or {}).get("wait_job"))
        if dead:
            warn.append(dead)
        if rep >= R:
            stop.append(("LOOP", f"same cmd+outcome x{rep}: {(agg or {}).get('rep_ev', '')}"))
        elif rep == R - 1:
            warn.append(f"repeat x{rep}")
        if bgr >= R:
            stop.append(("LOOP", f"same bg failure x{bgr}: {bgev}"))
        elif bgr == R - 1:
            warn.append(f"bg fail x{bgr}")
        if np_ > NP:
            stop.append(("LOOP", f"{np_} tool calls without commit/green"))
        elif np_ > 0.75 * NP:
            warn.append(f"{np_} calls no commit/green")
        if not progressing:
            warn.append(
                f"HANG {hang:.0f}m{' DECIDE' if hang >= HG['DECIDE'] else ''}: {hang_ev}"[:160]
            )
        idle5 = idle is not None and idle >= lim["WARN"]["IDLE"] and not waiting
        if idle5:
            warn.append(f"IDLE5 {wid} {idle:.0f}")
        elif waiting:
            warn.append(f"WAITING {waiting[0]}")
        hot_unused = None
        if (
            (agg or {}).get("ios_builds", 0) >= HOT_UNUSED_BUILDS
            and not (agg or {}).get("ios_hot", 0)
            and (agg or {}).get("swift_edits", 0) >= 1
        ):
            hot_unused = (
                f"HOT-UNUSED {agg['ios_builds']} mac-ios-build, 0 mac-ios-hot: edit loop -> "
                "bin/main-ops/mac-ios-hot.sh <worktree> up, then reload per edit"
            )
            warn.append(hot_unused)
        status = "STOP" if stop else "WARN" if warn else "OK"
        i, o, cr, cw = totals(agg)
        rows.append(
            {
                "id": wid,
                "lane": lane,
                "model": ri["model"],
                "cwd": ri["cwd"],
                "brief": ri["brief"],
                "run_min": round(run_min, 1),
                "q_min": round(q_min, 1),
                "q_holder": qi["holder"],
                "qwait_alarm": qwait_alarm,
                "hot_unused": hot_unused,
                "tok_in": i + cw,
                "tok_out": o,
                "tok_cache": cr,
                "weighted": w,
                "usd": dollars(agg, lane, lim),
                "calls": (agg or {}).get(
                    "calls",
                    (
                        ((Telemetry(root, wid).load() or {}).get("calls") or extlane_calls(root, wid))
                        if lane == "extlane"
                        else 0
                    ),
                ),
                "hang_min": hang,
                "hang_ev": hang_ev,
                "extend_to": extend_to,
                "idle_min": None if idle is None else round(idle, 1),
                "idle5": idle5,
                "waiting": waiting,
                "progress_min": prog,
                "loop": f"r{max(rep, bgr)}/n{np_}",
                "telemetry": bool(agg) or lane == "extlane",
                "status": status,
                "why": (stop[0][0] if stop else ""),
                "evidence": "; ".join(s[1] for s in stop) if stop else "; ".join(warn),
                "longrun": lr_why if lr_min else "",
                "wall": L.get("WALL"),
                "budget": L.get("TOKENS"),
            }
        )
    rows.sort(key=lambda r: ({"STOP": 0, "WARN": 1, "OK": 2}[r["status"]], r["id"]))
    return rows


def lane_totals(root, t=None, running=()):
    t = t or now()
    from datetime import datetime

    try:
        from zoneinfo import ZoneInfo

        day0 = (
            datetime.fromtimestamp(t, ZoneInfo(os.environ.get("TZ") or "UTC"))
            .replace(hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
    except Exception:
        day0 = t - t % 86400
    lim = limits(root)
    tot = {}
    wd = root / "state/workers"
    for run in wd.glob("*.run.sh"):
        try:
            if run.stat().st_mtime < day0 and not any(r["id"] == run.name[:-7] for r in running):
                res = wd / (run.name[:-7] + ".result")
                if not res.exists() or res.stat().st_mtime < day0:
                    continue
        except OSError:
            continue
        wid = run.name[:-7]
        lane = run_info(root, wid)["lane"]
        d = tot.setdefault(lane, {"runs": 0, "running": 0, "weighted": 0, "usd": 0.0, "calls": 0})
        d["runs"] += 1
        if lane != "extlane":
            agg = Telemetry(root, wid).load()
            if agg:
                d["weighted"] += weighted(agg)
                d["usd"] += dollars(agg, lane, lim) or 0
    try:
        for line in (root / "state/extlane/usage.tsv").read_text().splitlines():
            p = line.split("\t")
            if len(p) >= 2:
                try:
                    if (
                        datetime.strptime(p[0], "%Y-%m-%d %H:%M:%S")
                        .replace(tzinfo=ZoneInfo(os.environ.get("TZ") or "UTC"))
                        .timestamp()
                        >= day0
                    ):
                        tot.setdefault(
                            "extlane", {"runs": 0, "running": 0, "weighted": 0, "usd": 0.0, "calls": 0}
                        )["calls"] += 1
                except (ValueError, NameError):
                    continue
    except OSError:
        pass
    for r in running:
        tot.setdefault(r["lane"], {"runs": 0, "running": 0, "weighted": 0, "usd": 0.0, "calls": 0})[
            "running"
        ] += 1
    return tot


def local_time(t=None):
    return localstamp.stamp(t)


def sh(args, cwd=None, timeout=60):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout + p.stderr).strip()
    except (OSError, subprocess.SubprocessError) as e:
        return 1, str(e)


def _wip_dirs(root, ref):
    dirs = []
    cwd, brief = ref.get("cwd"), ref.get("brief")
    if cwd and Path(cwd).is_dir():
        dirs.append(cwd)
    if brief and Path(brief).is_file():
        dirs += re.findall(
            r"/opt/mdaai/work/worktrees/[A-Za-z0-9._-]+", Path(brief).read_text(errors="replace")
        )
    wid = ref.get("id") or ""
    if not wid and brief:
        wid = Path(brief).name.split(".brief")[0]
    if wid and not os.environ.get("BOARD_UNITS"):
        dirs.append(f"/opt/mdaai/work/worktrees/{wid}")
        base = Path("/opt/mdaai/work/tmp") / wid
        if base.is_dir():
            dirs += [str(d) for d in sorted(base.iterdir()) if (d / ".git").exists()]
            if (base / ".git").exists():
                dirs.append(str(base))
    tops = []
    for d in dirs:
        if not Path(d).is_dir():
            continue
        rc, top = sh(["git", "-C", d, "rev-parse", "--show-toplevel"])
        if rc or not top:
            continue
        tp = Path(top).resolve()
        if tp == Path("/opt/mdaai/hq").resolve() or tp == Path(root).resolve():
            continue
        if str(tp) not in tops:
            tops.append(str(tp))
    return tops


def _wip_one(top, wid, why):
    rc, br = sh(["git", "-C", top, "branch", "--show-current"])
    if rc or not br or br in ("main", "master", "develop"):
        return f"skip-branch:{br or 'detached'}"
    rc, st = sh(["git", "--no-optional-locks", "-C", top, "status", "--porcelain"])
    if not st:
        return f"clean:{br}"
    sh(["git", "-C", top, "add", "-A"])
    rc, out = sh(
        [
            "git",
            "-C",
            top,
            "commit",
            "--no-verify",
            "-q",
            "-m",
            f"wip: salvage {wid} (stopped by worker limits: {why})",
        ]
    )
    if (
        rc and "index.lock" in out
    ):
        lock = Path(sh(["git", "-C", top, "rev-parse", "--git-dir"])[1]) / "index.lock"
        if lock.exists() and time.time() - lock.stat().st_mtime > 600:
            lock.unlink()
            sh(["git", "-C", top, "add", "-A"])
            rc, out = sh(
                [
                    "git",
                    "-C",
                    top,
                    "commit",
                    "--no-verify",
                    "-q",
                    "-m",
                    f"wip: salvage {wid} (stopped by worker limits: {why})",
                ]
            )
    if rc:
        return f"commit-failed:{out[:60]}"
    _, sha = sh(["git", "-C", top, "rev-parse", "--short", "HEAD"])
    return f"wip:{br}@{sha}"


def wip_commit(root, row, why):
    tops = _wip_dirs(root, row)
    if not tops:
        return "no-worktree"
    others = set()
    if not os.environ.get("BOARD_UNITS"):
        for owid, _ in units(root):
            if owid != row["id"]:
                others.update(_wip_dirs(root, run_info(root, owid)))
    res = []
    for top in tops:
        res.append(f"shared-live:{top}" if top in others else _wip_one(top, row["id"], why))
    return "; ".join(res)


def bg_owned(job, wid):
    return bg_owned_in(os.environ.get("MDAAI_ROOT") or ROOT, job, wid)


def post_gate(root, wid):
    try:
        res = (Path(root) / "state/workers" / f"{wid}.result").read_text().split()
    except OSError:
        res = []
    if res:
        return "result " + res[0][:8]
    if os.environ.get("BOARD_UNITS"):
        try:
            ids = Path(os.environ.get("BOARD_POSTGATE") or "/nonexistent").read_text().split()
        except OSError:
            return ""
        return "gate" if wid in ids else ""
    unit = f"mdaai-w-{wid}.service"
    for needle in ("cardgate_lane.py", "cardgate.py"):
        if unit_runs(unit, needle):
            return "gate"
    return ""


def active_bgs(wid):
    fake = os.environ.get("BOARD_BGJOBS")
    if fake:
        try:
            return [
                l.split("\t")[1]
                for l in Path(fake).read_text().splitlines()
                if l.startswith(wid + "\t") and len(l.split("\t")) > 1
            ]
        except OSError:
            return []
    if os.environ.get("BOARD_UNITS"):
        return []
    rc, out = sh(
        [
            "systemctl",
            "--user",
            "list-units",
            "mdaai-bg-*",
            "--state=active",
            "--no-legend",
            "--plain",
        ]
    )
    jobs = [
        n[len("mdaai-bg-") : -len(".service")]
        for n in out.split()
        if n.startswith("mdaai-bg-") and n.endswith(".service")
    ]
    return [j for j in jobs if bg_owned(j, wid)]


KEPT = {}


def stop_units(wid, root=None, t=None):
    root, t = root or ROOT, t or now()
    grow_min = limits(root)["HANG"]["WARN"]
    if os.environ.get("BOARD_UNITS"):
        jobs = active_bgs(wid)
        KEPT[wid] = [j for j in jobs if _bg_progressing(root, j, t, grow_min)]
        _bgadopt(root, wid, KEPT[wid])
        return [j for j in jobs if j not in KEPT[wid]]
    rc, out = sh(
        [
            "systemctl",
            "--user",
            "list-units",
            "mdaai-bg-*",
            "--state=active",
            "--no-legend",
            "--plain",
        ]
    )
    bgs = [
        n
        for n in out.split()
        if n.startswith("mdaai-bg-")
        and n.endswith(".service")
        and bg_owned(n[len("mdaai-bg-") : -len(".service")], wid)
    ]
    kept = [u for u in bgs if unit_runs(u, "matrix-verify")]
    growing = [
        u
        for u in bgs
        if u not in kept
        and _bg_progressing(root, u[len("mdaai-bg-") : -len(".service")], t, grow_min)
    ]
    _bgadopt(root, wid, [u[len("mdaai-bg-") : -len(".service")] for u in growing])
    kept += growing
    KEPT[wid] = [u[len("mdaai-bg-") : -len(".service")] for u in kept]
    for u in kept:
        try:
            with open(ROOT / "state/inbox/inbox.tsv", "a") as f:
                f.write(
                    f"{localstamp.stamp()}\tworkers\t{u[len('mdaai-bg-') : -len('.service')]}\tBGKEPT\tWHY:MATRIX\tworker {wid} stopped; matrix-verify bg kept, MAIN owns it now\tbin/main-ops/live-work\n"
                )
        except OSError:
            pass
    for u in [b for b in bgs if b not in kept] + [f"mdaai-w-{wid}.service"]:
        sh(["systemctl", "--user", "stop", u], timeout=90)
    return [b for b in bgs if b not in kept]


def _bgadopt(root, wid, jobs):
    for j in jobs:
        try:
            (Path(root) / "state/out" / f"bg-{j}.owner").write_text("MAIN\n")
        except OSError:
            pass
        try:
            with open(Path(root) / "state/inbox/inbox.tsv", "a") as f:
                f.write(
                    f"{localstamp.stamp()}\tworkers\t{j}\tBGADOPT\tWHY:PROGRESSING\t"
                    f"BGADOPT {j} from {wid} WHY:PROGRESSING (worker stopped; bg still progressing, MAIN owns it now)\tstate/out/bg-{j}.log\n"
                )
        except OSError:
            pass


def _bg_progressing(root, job, t, grow_min):
    return max(
        bg_signal(root, job) or 0, bg_extra_progress(root, job, t)
    ) > t - grow_min * 60 or bg_cpu_busy(root, job, t)


def _bgkept(root, wid, jobs, why):
    for j in jobs:
        try:
            with open(Path(root) / "state/inbox/inbox.tsv", "a") as f:
                f.write(
                    f"{localstamp.stamp()}\tworkers\t{j}\tBGKEPT\tWHY:{why}\tworker {wid} stopped; "
                    f"bg log still growing, kept running (salvage), MAIN owns it now\tstate/out/bg-{j}.log\n"
                )
        except OSError:
            pass


def last_step(root, wid, agg=None, inbox_lines=None):
    try:
        lines = [
            l
            for l in (Path(root) / "state/workers" / f"{wid}.progress").read_text().splitlines()
            if l.strip()
        ]
        if lines:
            return clip(lines[-1], 80)
    except OSError:
        pass
    if inbox_lines is None:
        try:
            with open(Path(root) / "state/inbox/inbox.tsv", "rb") as f:
                f.seek(max(0, f.seek(0, 2) - 400000))
                inbox_lines = f.read().decode(errors="replace").splitlines()
        except OSError:
            inbox_lines = []
    for l in reversed(inbox_lines):
        p = l.split("\t")
        if len(p) > 3 and p[1] == "bg" and p[3] == "DID" and bg_owned_in(root, p[2], wid):
            return f"bg {p[2]} DID"
    return clip("last tool " + ((agg or {}).get("last_cmd") or "none"), 80)


def unit_runs(unit, needle):
    rc, cg = sh(["systemctl", "--user", "show", "-p", "ControlGroup", "--value", unit])
    try:
        pids = open(f"/sys/fs/cgroup{cg.strip()}/cgroup.procs").read().split()
    except OSError:
        return False
    for pid in pids:
        try:
            if needle in open(f"/proc/{pid}/cmdline", "rb").read().decode(errors="replace"):
                return True
        except OSError:
            continue
    return False


def qwait_alarm(root, r, t, dry, out, inbox):
    wid, msg = r["id"], r["qwait_alarm"]
    if dry:
        out.write(f"WOULD-QWAIT {wid} {msg}\n")
        return
    f = Path(root) / "state/workers/.tele" / f"{wid}.qwait-alarm"
    rep = limits(root)["QWAIT"]["REPEAT"] * 60
    try:
        if t - f.stat().st_mtime < rep:
            return
    except OSError:
        pass
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(msg + "\n")
        os.utime(f, (t, t))
    except OSError:
        return
    if inbox:
        with open(Path(root) / "state/inbox/inbox.tsv", "a") as fh:
            fh.write(
                f"{local_time(t)}\tworkers\t{wid}\tQWAIT\tWHY:QWAIT\t{msg[:200]} -> MAIN: unblock the holder (card not stopped)\tbin/main-ops/board\n"
            )
    out.write(f"QWAIT {wid} {msg}\n")


def hot_unused_warn(root, r, t, dry, out, inbox):
    wid, msg = r["id"], r["hot_unused"]
    if dry:
        out.write(f"WOULD-WARN {wid} {msg}\n")
        return
    f = Path(root) / "state/workers/.tele" / f"{wid}.hot-unused"
    if f.exists():
        return
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(msg + "\n")
    except OSError:
        return
    if inbox:
        with open(Path(root) / "state/inbox/inbox.tsv", "a") as fh:
            fh.write(
                f"{local_time(t)}\tworkers\t{wid}\tWARN\tWHY:HOT-UNUSED\t{msg[:200]}\tbin/main-ops/board\n"
            )
    out.write(f"WARN {wid} {msg}\n")


def relaunch_kept(root, r, wid, why, t, out, inbox, dry):
    try:
        kept = list(active_bgs(wid) if dry else (KEPT.get(wid) or []))
        if r.get("lane") != "claude" or not kept:
            return ""
        base = re.sub(r"^([^-]+-[^-]+.*)-R[0-9]+$", r"\1", wid)
        wd = Path(root) / "state/workers"
        mm = re.search(r"-R([0-9]+)$", wid)
        if base != wid and mm and int(mm.group(1)) >= 5:
            return ""
        n = 1
        while (wd / f"{base}-R{n}.brief.md").exists():
            n += 1
        if n > 5:
            return ""
        new = f"{base}-R{n}"
        jobs = ",".join(kept)
        if dry:
            out.write(f"WOULD-RELAUNCH {new} bg={jobs}\n")
            return ""
        marker = wd / ".relaunch" / wid
        if marker.exists():
            return ""
        info = run_info(Path(root), wid)
        text = (wd / f"{wid}.brief.md").read_text(errors="replace")
        lines = text.split("\n")
        while lines and not lines[-1].strip():
            lines.pop()
        if not lines:
            return ""
        lines[0] = lines[0].replace(wid, new)
        lines[-1] = (
            lines[-1].replace(f"DIDNT {wid}", f"DIDNT {new}").replace(f"DID {wid}", f"DID {new}")
        )
        rl = (
            f"ROUND: {new} continues {wid} (stopped WHY:{why}); its bg unit(s) {jobs} are still active: "
            f"first run bin/main-ops/bg wait {kept[0]} (repeat on rc 124) until BG-END, then finish the card from that result."
        )
        brief = wd / f"{new}.brief.md"
        brief.write_text("\n".join(lines[:-1] + [rl, lines[-1]]) + "\n")
        marker.parent.mkdir(parents=True, exist_ok=True)
        marker.write_text(new + "\n")
        cmd = os.environ.get("BOARD_RELAUNCH_CMD")
        argv = (
            cmd.split()
            if cmd
            else [
                "systemd-run",
                "--user",
                "--collect",
                "--unit",
                f"mdaai-relaunch-{new}",
                "/opt/mdaai/hq/bin/main-ops/claude-worker.sh",
            ]
        )
        argv += [new, info["model"], str(brief), info["cwd"] or str(root)]
        rc = subprocess.run(
            argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60
        ).returncode
        if rc != 0:
            out.write(f"WARN relaunch {new} launcher rc={rc}\n")
            return ""
        if inbox:
            with open(Path(root) / "state/inbox/inbox.tsv", "a") as f:
                f.write(
                    f"{local_time(t)}\tworkers\t{wid}\tRELAUNCH\tWHY:BGKEPT\t{wid} -> {new} bg={jobs}\tbin/main-ops/board\n"
                )
        return new
    except Exception as e:
        out.write(f"WARN relaunch {wid}: {e}\n")
        return ""


def enforce(root=None, dry=False, t=None, out=None, inbox=True):
    root, t, out = root or ROOT, t or now(), out or sys.stdout
    rows = evaluate(root, t)
    done = []
    for r in rows:
        if r["status"] != "STOP" and r.get("hot_unused"):
            hot_unused_warn(root, r, t, dry, out, inbox)
        if r["status"] != "STOP" and r.get("qwait_alarm"):
            qwait_alarm(root, r, t, dry, out, inbox)
        if r["status"] != "STOP" and r.get(
            "extend_to"
        ):
            wid, to = r["id"], r["extend_to"]
            msg = f"wall {r['run_min']:.0f}min reached while progressing (last progress {r['hang_min']:.0f}m ago) -> wall {to:.0f}min"
            if dry:
                out.write(f"WOULD-EXTEND {wid} {msg}\n")
                continue
            extend_file(root, wid).write_text(f"{to:.0f} {local_time(t)}\n")
            if inbox:
                with open(root / "state/inbox/inbox.tsv", "a") as f:
                    f.write(
                        f"{local_time(t)}\tworkers\t{wid}\tEXTEND\tWHY:PROGRESSING\t{msg}\tbin/main-ops/board\n"
                    )
            out.write(f"EXTENDED {wid} {msg}\n")
            continue
        if r["status"] != "STOP":
            continue
        wid, why, ev = r["id"], r["why"], r["evidence"]
        res = root / "state/workers" / f"{wid}.result"
        if dry:
            out.write(f"WOULD-STOP {wid} {r['lane']} WHY:{why} {ev}\n")
            relaunch_kept(root, r, wid, why, t, out, inbox, True)
            continue
        wip = wip_commit(root, r, f"{why} {ev}"[:120])
        bgs = stop_units(wid, root, t)
        sha = (
            ",".join(
                x.split("@", 1)[1] for x in wip.split("; ") if x.startswith("wip:") and "@" in x
            )
            or "none"
        )
        agg = Telemetry(root, wid).load() if r["lane"] != "extlane" else None
        salv = f"SALVAGE: {sha} bg={','.join(KEPT.get(wid) or []) or 'none'} next={last_step(root, wid, agg).replace(' ', '_')}"
        line = f"DIDNT {wid} WHY:{why} {ev[:200]} {salv} ({wip}; bg stopped {len(bgs)})"[:600]
        rel = relaunch_kept(root, r, wid, why, t, out, inbox, False)
        if rel:
            line += f" relaunch={rel}"
        res.write_text(line + "\n")
        stamp = local_time(t)
        if inbox:
            with open(root / "state/inbox/inbox.tsv", "a") as f:
                f.write(
                    f"{stamp}\tworkers\t{wid}\tWORKERSTOP\tWHY:{why}\t{ev[:150]} -> MAIN: recut smaller / cheaper lane / abandon\tbin/main-ops/board\n"
                )
        with open(root / "state/workers/WORKERSTOP.log", "a") as f:
            f.write(f"{stamp}\t{wid}\t{r['lane']}\t{why}\t{ev}\t{wip}\n")
        out.write(f"STOPPED {wid} WHY:{why} {ev} {salv} {wip}\n")
        done.append(wid)
    return done


HELPER_RE = re.compile(
    r"^\s*HELPER:|^#[^\n]*\((?:haiku |sonnet |opus )?(?:scout|judge|helper|watcher|check)\b",
    re.M | re.I,
)


def total_cap(root):
    try:
        t = (Path(root) / "state" / "rules" / "WORKER-LIMITS").read_text(errors="replace")
    except OSError:
        return 0, 0
    m = re.search(r"^TOTAL\s+CAP=(\d+)(?:\s+RESERVE=(\d+))?", t, re.M)
    return (int(m.group(1)), int(m.group(2) or 0)) if m else (0, 0)


def is_helper(root, wid, text=None):
    if text is None:
        try:
            text = (Path(root) / "state" / "workers" / f"{wid}.brief.md").read_text(
                errors="replace"
            )[:2000]
        except OSError:
            return False
    return bool(HELPER_RE.search(text)) or bool(re.match(r"^(J[A-Z0-9]|.*SCOUT)", wid))


def running_by_lane(root):
    c = {}
    for wid, _ in units(root):
        l = run_info(root, wid)["lane"]
        c[l] = c.get(l, 0) + 1
    return c


def guard(root, wid, model, brief):
    lim = limits(root)
    lane = lane_of(model)
    try:
        text = Path(brief).read_text(errors="replace")
    except OSError:
        text = ""
    tier = re.search(r"^\s*TIER\s+(\S+)", text, re.M)
    tier = tier.group(1).lower() if tier else ""
    _, _, opus_why = brief_overrides(brief)
    counts = running_by_lane(root)
    cnt = " ".join(f"{k}={v}" for k, v in sorted(counts.items())) or "none"
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from cutgate import is_cutter

    cutter = is_cutter(wid, text)
    if (
        lane == "opus"
        and re.match(r"(claude-)?(sonnet|haiku)", tier)
        and not opus_why
        and not cutter
    ):
        print(
            f"REFUSED {wid}: TIER {tier} but model {model} (routing law: lowest model). Add 'OPUS: <reason>' to the brief or launch {tier.split('-')[0]}. running {cnt}"
        )
        return 1
    cap = (lim["lane"].get(lane) or {}).get("CAP")
    tot = sum(v for k, v in counts.items() if k != "extlane")
    tcap, reserve = total_cap(root)
    helper = is_helper(root, wid, text)
    if lane != "extlane" and tcap:
        limit = tcap if helper else tcap - reserve
        if tot >= limit and os.environ.get("CAP_OK") != wid:
            print(
                f"REFUSED {wid}: claude total {tot} >= {limit} (TOTAL {tcap:.0f}, {reserve:.0f} reserved for helpers; state/rules/WORKER-LIMITS). running {cnt}"
            )
            return 1
    if helper:
        print(f"GUARD-OK {wid} {lane} HELPER total {tot}/{tcap:.0f} running {cnt}")
        return 0
    if cap and counts.get(lane, 0) >= cap and os.environ.get("CAP_OK") != wid:
        print(
            f"REFUSED {wid}: {lane} running {counts.get(lane, 0)} >= cap {cap:.0f} (state/rules/WORKER-LIMITS; CAP_OK={wid} overrides). running {cnt}"
        )
        return 1
    print(f"GUARD-OK {wid} {lane} running {cnt}")
    return 0


def stamp(out_path):
    with open(out_path, "a", buffering=1) as out:
        for line in sys.stdin:
            try:
                s = line.rstrip("\n")
                if s.startswith("{") and s.endswith("}"):
                    s = '{"_ts":%d,' % int(time.time()) + s[1:] if s != "{}" else s
                out.write(s + "\n")
            except Exception:
                continue
    return 0


def extract(events, log):
    final, texts, errs = None, [], []
    try:
        with open(events, errors="replace") as f:
            for raw in f:
                try:
                    ev = json.loads(raw)
                except ValueError:
                    if raw.strip():
                        errs.append(raw.rstrip())
                    continue
                if ev.get("type") == "result":
                    final = str(ev.get("result") or "")
                    if ev.get("is_error") or ev.get("subtype") not in (None, "success"):
                        errs.append(
                            f"result {ev.get('subtype')} {json.dumps(ev.get('errors') or '')[:400]}"
                        )
                elif ev.get("type") == "assistant" and not ev.get("parent_tool_use_id"):
                    for b in (ev.get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "text":
                            texts.append(b.get("text") or "")
    except OSError as e:
        errs.append(f"events unreadable: {e}")
    with open(log, "a") as f:
        if errs:
            f.write("\n".join(errs[-20:]) + "\n")
        f.write((final if final is not None else "\n".join(texts[-5:])) + "\n")
    return 0


def main(argv):
    if len(argv) >= 3 and argv[1] == "stamp":
        return stamp(argv[2])
    if len(argv) >= 4 and argv[1] == "extract":
        return extract(argv[2], argv[3])
    if len(argv) >= 5 and argv[1] == "guard":
        return guard(ROOT, argv[2], argv[3], argv[4])
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
