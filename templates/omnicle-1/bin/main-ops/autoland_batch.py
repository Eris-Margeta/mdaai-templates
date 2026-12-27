# autoland_batch.py: groups finished cards so they can be tested together, and narrows down a failing one.
# A helper module used by autoland while it lands cards.
# Without it, every card waits for its own full test run.
import argparse
import base64
import contextlib
import json
import os
import re
import shlex
import signal
import subprocess
import sys
import threading
import time
import traceback
import zlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import generated_files

GEN_BUDGET = float(os.environ.get("AUTOLAND_GENERATED_BUDGET", "240"))
GEN_LIMIT = float(os.environ.get("AUTOLAND_GENERATED_LIMIT", "420"))


def window_ready(queued, now, window, maxn, files_of=None, maxd=0):
    if not queued:
        return [], None
    q = sorted(queued, key=lambda x: (x[1] or 0, x[0]))
    first = min(x[2] for x in q)
    if len(q) < maxn and now < first + window:
        return [], first + window
    return pick([x[0] for x in q], maxn, files_of, maxd), None


def pick(ids, maxn, files_of=None, maxd=0):
    if files_of is None:
        return ids[:maxn]
    top = max(maxn, maxd)
    out, seen, unknown = [], set(), False
    for c in ids:
        if len(out) >= top:
            break
        files = files_of(c)
        if len(out) >= maxn and (unknown or files is None or seen & files):
            continue
        out.append(c)
        unknown = unknown or files is None
        seen |= files or set()
    return out


AFTER_OWN, AFTER_MAX = (
    400,
    1500,
)


def after_jobs(cards):
    jobs, open_, room = [], None, 0
    for c, lines in cards:
        if lines > AFTER_OWN:
            jobs.append([c])
            continue
        if open_ is None or lines > room:
            open_, room = [], AFTER_MAX
            jobs.append(open_)
        open_.append(c)
        room -= lines
    return jobs


_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_SUMMARY_RE = re.compile(r"^(\d{4}-\d\d-\d\d |ci-local ).*\bINFRA TIMELIMIT\b", re.M)
_LIMIT_RE = re.compile(
    r"Test timed out in \d+ ?ms|\bETIMEDOUT\b|The operation timed out|cut off after \d+ ?s, no test failed"
)
_REAL_RE = re.compile(
    r"test result: FAILED|panicked at|AssertionError|error(\[E\d+\]|: could not compile)|error TS\d+"
)


_POOL_TEXT = re.compile(
    r"\[vitest-pool(?:-runner)?\]: Timeout (?:waiting for worker|starting \w+ runner)"
)
_POOL_LIMIT = re.compile(r"^(?:Caused by: )?Error: " + _POOL_TEXT.pattern)
_POOL_WRAP = re.compile(r"^Error: \[vitest-pool\]: Failed to start \w+ worker for test files ")
_POOL_OTHER = re.compile(
    r"^\s*(?:Test Files|Tests)\s.*\bfailed\b|^ FAIL |^\s*[×✗✘✖]|\(fail\)"
    r'|^\s*error(?!: script "[^"]*" exited with code \d+)(?::|\[)'
)


def _only_pool_timeouts(lines):
    if any(_POOL_OTHER.search(ln) for ln in lines):
        return False
    blocks, block = [], None
    for ln in lines:
        if ln.startswith("⎯"):
            title = ln.strip("⎯ ")
            if title not in ("", "Unhandled Error", "Unhandled Errors"):
                return False
            block = [] if title == "Unhandled Error" else None
            if block is not None:
                blocks.append(block)
        elif block is not None:
            if ln.lstrip().startswith("Test Files "):
                block = None
            elif re.match(r"(?:Caused by|Serialized Error)\b|\w*Error\b", ln):
                block.append(ln)
    for block in blocks:
        if not any(_POOL_LIMIT.match(x) for x in block):
            return False
        if not all(_POOL_LIMIT.match(x) or _POOL_WRAP.match(x) for x in block):
            return False
    errors = (re.match(r"\s*Errors\s+(\d+) errors?\b", ln) for ln in lines)
    if not blocks or sum(int(m[1]) for m in errors if m) != len(blocks):
        return False
    start = 0
    for i, ln in enumerate(lines):
        end = re.match(r"=== END rc=(-?\d+)\b", ln)
        if not end and not ln.startswith("=== BEGIN "):
            continue
        if end and int(end[1]) != 0:
            if not 0 < int(end[1]) < 128 or not any(_POOL_TEXT.search(x) for x in lines[start:i]):
                return False
        start = i + 1
    return True


def only_time_limits(text):
    text = _ANSI_RE.sub("", text)
    if _REAL_RE.search(text):
        return False
    if _POOL_TEXT.search(text):
        return _only_pool_timeouts(text.splitlines())
    if not _LIMIT_RE.search(text):
        return False
    lines = text.splitlines()
    if any("Compare run failed" in ln and not _LIMIT_RE.search(ln) for ln in lines):
        return False
    start = next((i for i, ln in enumerate(lines) if ln.startswith(" FAIL ")), None)
    failed = re.search(r"^\s*Tests\s+(\d+) failed", text, re.M)
    if start is None:
        return not failed
    if any(re.match(r"\w*Error: ", ln) and not _LIMIT_RE.search(ln) for ln in lines[start:]):
        return False
    return bool(failed) and len(re.findall(r"Test timed out in", text)) >= int(failed.group(1))


def run_cut_off(root, job):
    root = Path(root)
    try:
        if _SUMMARY_RE.search(
            (root / "state/out" / ("bg-%s.log" % job)).read_text(errors="replace")
        ):
            return True
        last = (root / "state/ci-local" / (job + ".last")).read_text()
        d = root / re.search(r"^log=(\S+)$", last, re.M).group(1)
        failed = []
        for j in json.loads((d / "results.json").read_text())["results"]:
            if j.get("gating") is False or j.get("status") in ("pass", "cancelled", "skipped"):
                continue
            if j.get("status") != "fail":
                return False
            failed.append(d / j["log"])
        return bool(failed) and all(only_time_limits(f.read_text(errors="replace")) for f in failed)
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return False


def plan_start(b, cards):
    b.update(cards=list(cards), G=[], S=[], lo=0, hi=0, phase="full", culprits=[], green=[])
    b.pop("pend", None)
    return ("full", list(cards))


def _suspects(run_set, suspects):
    exact, area = ([c for c in run_set if c in set(x or ())] for x in suspects or ((), ()))
    if exact and 3 * len(exact) <= len(run_set):
        return exact, []
    last = exact or area
    return [], last if len(last) < len(run_set) else []


def _finish(b):
    pend = b.pop("pend", None)
    if not pend:
        b["phase"] = "done"
        return None
    b["S"] = pend
    b["phase"] = "rest"
    return ("rest", b["G"] + pend)


def _probe(b, first=0):
    G, S, lo, hi = b["G"], b["S"], b["lo"], b["hi"]
    if hi - lo > 1:
        mid = first or (lo + hi) // 2
        b["mid"] = mid
        b["phase"] = "probe"
        return ("probe", G + S[:mid])
    culprit = S[hi - 1]
    b["culprits"].append(culprit)
    b["G"] = G + S[: hi - 1]
    rest = S[hi:]
    if not rest:
        return _finish(b)
    b["S"] = rest
    b["phase"] = "rest"
    return ("rest", b["G"] + rest)


def plan_result(b, run_set, green, suspects=None):
    before = list(b["culprits"])
    greens = list(run_set) if green else []
    ph = b["phase"]
    nxt = None
    if ph == "full":
        if green:
            b["phase"] = "done"
        elif len(run_set) == 1:
            b["culprits"].append(run_set[0])
            b["phase"] = "done"
        else:
            named, last = _suspects(run_set, suspects)
            rest = [c for c in run_set if c not in named and c not in last]
            b["G"], b["S"], b["lo"], b["hi"] = [], rest + last, 0, len(run_set)
            if named:
                b["pend"] = named
                b["phase"] = "named"
                nxt = ("named", rest)
            else:
                nxt = _probe(b, len(rest) if last else 0)
    elif ph == "named":
        if green:
            b["G"], b["S"] = b["S"], b.pop("pend")
        b["lo"], b["hi"] = 0, len(b["S"])
        nxt = _probe(b)
    elif ph == "probe":
        if green:
            b["lo"] = b["mid"]
        else:
            b["hi"] = b["mid"]
        nxt = _probe(b)
    elif ph == "rest":
        if green:
            b["G"] = b["G"] + b["S"] if b.get("pend") else b["G"]
            nxt = _finish(b)
        else:
            b["S"], b["lo"], b["hi"] = list(b["S"]), 0, len(b["S"])
            nxt = _probe(b)
    for c in greens:
        if c not in b["green"]:
            b["green"].append(c)
    return greens, [c for c in b["culprits"] if c not in before], nxt


def build(git, repo, base, cards, branch, wt):
    p = git(repo, "worktree", "add", "-q", "-b", branch, str(wt), base)
    if p.returncode:
        return [], [], (p.stdout + p.stderr).strip()[-300:]
    inc, drop = [], []
    for cid, tip in cards:
        how, msg = generated_files.ask(repo, branch, tip, GEN_BUDGET), "batch: merge card/%s" % cid
        if how != "git":
            new, why = None, how
            if how == "merge":
                try:
                    new, why, _ = generated_files.merge(repo, branch, tip, msg, GEN_LIMIT)
                except (OSError, ValueError, subprocess.SubprocessError) as e:
                    why = str(e)
            if not new or git(str(wt), "merge", "-q", "--ff-only", new).returncode:
                print("GENERATED %s not in %s: %s" % (cid, branch, why))
                drop.append((cid, [x[0] for x in inc]))
                continue
            inc.append((cid, new, git(repo, "rev-parse", new + "^{tree}").stdout.strip()))
            continue
        m = git(
            str(wt),
            "merge",
            "--no-ff",
            "-q",
            "-m",
            msg,
            tip,
        )
        if m.returncode:
            git(str(wt), "merge", "--abort")
            drop.append((cid, [x[0] for x in inc]))
            continue
        c = git(str(wt), "rev-parse", "HEAD").stdout.strip()
        t = git(str(wt), "rev-parse", "HEAD^{tree}").stdout.strip()
        inc.append((cid, c, t))
    return inc, drop, None


def remove_wt(git, repo, wt):
    git(repo, "worktree", "remove", "--force", str(wt))
    if os.path.isdir(str(wt)):
        import shutil

        shutil.rmtree(str(wt), ignore_errors=True)
    git(repo, "worktree", "prune")


def stamp_text(card, card_tip, prefix, prefix_tree, bid, job, batch_tree, mode="smoke"):
    return (
        "result=green\nid=%s\nhead=%s\ntree=%s\nmode=%s\nbatch=%s\nbatch_run=%s\nbatch_tree=%s\nprefix=%s\n"
        "card_tip=%s\nsource=autoland-batch\n"
        % (card, card_tip, prefix_tree, mode, bid, job, batch_tree, prefix, card_tip)
    )


TRAIN_THREADS = 4
TRAIN_PAR = 7
DOOR_WAIT = 3600
PART_LIMIT = 3600
NO_RESULT_RC = {
    75: "no threads or no place",
    124: "cut off by its time limit",
    126: "a tool of its command cannot be started",
    127: "a tool of its command is missing",
    130: "stopped from outside",
    137: "stopped from outside",
    143: "stopped from outside",
}
_NO_RESULT_TEXT = re.compile(r"\brc=(75|124|126|127|130|137|143)\b")
_ERR_AT = re.compile(r"^(\S+?\.\w+):(\d+):(\d+): error: (.*)")


def _put(path, text):
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(text)
    os.replace(tmp, path)


def _cardgate():
    here = str(Path(__file__).resolve().parent)
    if here not in sys.path:
        sys.path.insert(0, here)
    import cardgate

    return cardgate


def _tree_moved(wt, tip):

    def g(*a):
        return subprocess.run(
            ["git", "-C", str(wt), "--no-optional-locks", *a], capture_output=True, text=True
        )

    head = g("rev-parse", "HEAD")
    if head.returncode or head.stdout.strip() != tip:
        return "HEAD is %s" % (head.stdout.strip()[:12] or "unreadable")
    d = g("diff", "--name-only", "HEAD")
    if d.returncode:
        return "git diff failed: " + d.stderr.strip()[-100:]
    return " ".join(d.stdout.split("\n")[:5]).strip()


def train_parts(spec, cg):
    wt = spec["wt"]
    if spec["check"] != "tests":
        ids = [c["id"] for c in spec["cards"]]
        return [{"job": "check", "cards": ids, "test": spec["check"], "cmd": spec["check"]}]
    parts, same = [], {}
    for c in spec["cards"]:
        ns = argparse.Namespace(card=c["id"], brief=c.get("brief"), lane="group", expect_fail=None)
        test = cg.resolve_brief_cmd(ns) if ns.brief else None
        if not test:
            own = {"files": c["files"], "xfail": cg.xfail_list(ns) if ns.brief else []}
            parts.append({"job": c["id"], "cards": [c["id"]], "test": "", "own": own})
            continue
        cmd = cg.rebase_cmd(test, cg.card_wt_paths(ns), wt)
        want, port = cg.brief_services(ns.brief)
        if cmd in same:
            p = same[cmd]
            p["cards"].append(c["id"])
        else:
            p = same[cmd] = {"job": c["id"], "cards": [c["id"]], "test": test, "cmd": cmd}
            parts.append(p)
        if want or cg.auto_pg_reason(wt, cmd):
            p["pg"], p["port"] = True, port or p.get("port")
    return parts


def _threads(spec, k):
    ask = [*spec["door"], "ask", "host-main", "%s-p%s" % (spec["job"], k)]
    ask += ["--threads", str(TRAIN_THREADS), "--pid", str(os.getpid()), "--wait", str(spec["wait"])]
    r = subprocess.run(ask, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, text=True)
    said = r.stdout.split()
    if r.returncode or len(said) != 3 or said[0] != "yes":
        print("no threads (rc=%d): %s" % (r.returncode, r.stdout.strip()[:300]), flush=True)
        return False
    if said[2] != "-":
        os.environ["FAIR_GRANT"] = said[2]
    return True


def train_part(pf, k):
    spec = json.loads(Path(pf).read_text())
    p, d, wt = spec["parts"][int(k)], Path(pf).parent, Path(spec["wt"])
    if not _threads(spec, k):
        return 75
    moved = _tree_moved(wt, spec["tip"])
    if moved:
        print("not started, tracked files changed: " + moved, flush=True)
        return 75
    cg = _cardgate()
    log, trace = d / (p["job"] + ".log"), d / (p["job"] + ".trace")
    _put(d / (p["job"] + ".start"), "%d\n" % os.getpid())
    key = cg.repo_key(spec["repo"])
    size, status, why, rc = cg.log_size(str(log)), "pass", "", None
    try:
        if p.get("own") is not None:
            own = p["own"]
            bad = cg.own_checks(wt, own["files"], str(log), key, None, own["xfail"])
            bad = cg.missing_part(wt, key, str(log), size, bad, own["xfail"])
            if bad:
                m = _NO_RESULT_TEXT.search(bad)
                lost = isinstance(bad, cg.SetupMissing) or m
                status, why = "infra" if lost else "fail", str(bad)
        else:
            cmd = "exec 9>%s; BASH_XTRACEFD=9; set -x; %s" % (shlex.quote(str(trace)), p["cmd"])
            with cg.ThrowawayPg(p.get("port")) if p.get("pg") else contextlib.nullcontext():
                rc, _ = cg.sh(cmd, wt, str(log), None, PART_LIMIT)
            if rc:
                status, why = "fail", "rc=%d" % rc
                if rc < 0 or rc in NO_RESULT_RC:
                    status = "infra"
                    why += " (%s)" % NO_RESULT_RC.get(rc, "stopped from outside")
                else:
                    bad = cg.missing_part(wt, key, str(log), size, why, [])
                    if isinstance(bad, cg.SetupMissing):
                        status, why = "infra", str(bad)
    except (RuntimeError, OSError, ValueError) as e:
        status, why = "infra", "%s: %s" % (type(e).__name__, e)
    end = {"status": status, "why": why[:600]}
    if rc is not None:
        end["rc"] = rc
    _put(d / (p["job"] + ".end"), json.dumps(end))
    return {"pass": 0, "fail": 1, "infra": 75}[status]


GREEN_TIMEOUT = 10.0
_MDAAI_TEST_RE = re.compile(
    r"^(?:bin/(?:main-ops|gate)/(?:.+/)?test-[^/]+|bin/main-ops/tests/[^/]+|(?:.+/)?test_[^/]+\.py)$"
)
_TEST_SKIP_EXT = (".bak", ".md", ".orig", ".rej", ".pyc")
_SHELL_SEP = {"&&", "||", ";", "|", "&", "\n"}
_REDIR_OP = {">", ">>", "<", "<<", "<>", ">&", "<&", "&>", "&>>", ">|"}
_NONRUN_CMD = {"git", "test", "[", "ls", "stat", "grep", "rg", "head", "tail", "cat", "wc", "chmod"}
_WRAP_DASH = {"htim", "heavy-lock", "wait-active"}


def _sh_tokens(cmd):
    lx = shlex.shlex(cmd, posix=True, punctuation_chars=True)
    lx.whitespace_split = True
    try:
        return list(lx)
    except ValueError:
        return []


def _resolve_mdaai_test(tok, wt, repo, cwd):
    if not tok or tok.startswith("-") or "=" in tok.split("/", 1)[0]:
        return None
    wt_real = Path(wt).resolve()
    bases = [wt_real, Path(os.path.normpath(str(wt)))]
    if repo:
        bases += [Path(repo).resolve(), Path(os.path.normpath(str(repo)))]
    rel = None
    if os.path.isabs(tok):
        p = Path(os.path.normpath(tok))
        for b in bases:
            try:
                rel = p.relative_to(b).as_posix()
                break
            except ValueError:
                pass
    else:
        p = Path(os.path.normpath(os.path.join(str(cwd), tok)))
        for b in (wt_real, Path(os.path.normpath(str(wt)))):
            try:
                rel = p.relative_to(b).as_posix()
                break
            except ValueError:
                pass
    if not rel or rel.startswith("..") or rel.endswith(_TEST_SKIP_EXT):
        return None
    if not _MDAAI_TEST_RE.match(rel):
        return None
    return rel if (wt_real / rel).is_file() else None


def _unwrap_simple(tokens):
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if "=" in t and not t.startswith("=") and "/" not in t.split("=", 1)[0]:
            i += 1
            continue
        base = os.path.basename(t)
        if base == "env":
            i += 1
            while i < len(tokens) and (tokens[i].startswith("-") or "=" in tokens[i]):
                i += 1
            continue
        if base == "timeout":
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 2 if tokens[i] in ("-s", "-k") else 1
            if i < len(tokens):
                i += 1
            continue
        if base in _WRAP_DASH and "--" in tokens[i + 1 :]:
            i = tokens.index("--", i + 1) + 1
            continue
        break
    return tokens[i:]


def _mdaai_test_files(cmd, wt, repo=None, cwd=None, depth=0):
    if not cmd or depth > 3:
        return []
    wt_real = Path(wt).resolve()
    cur = Path(cwd) if cwd is not None else wt_real
    stack = []
    out, seen = [], set()

    def add(f):
        if f and f not in seen:
            seen.add(f)
            out.append(f)

    def handle(seg):
        nonlocal cur
        clean, skip = [], False
        for t in seg:
            if skip:
                skip = False
                continue
            if t in _REDIR_OP:
                skip = True
                continue
            clean.append(t)
        toks = _unwrap_simple(clean)
        if not toks:
            return
        prog = os.path.basename(toks[0])
        if prog == "cd":
            arg = next((t for t in toks[1:] if not t.startswith("-")), "")
            if arg:
                cur = Path(
                    os.path.normpath(arg if os.path.isabs(arg) else os.path.join(str(cur), arg))
                )
            return
        if prog in _NONRUN_CMD:
            return
        if prog in ("bash", "sh", "zsh", "dash"):
            j, dash_c, dash_n = 1, False, False
            while j < len(toks) and toks[j].startswith("-") and toks[j] != "--":
                f = toks[j]
                if not f.startswith("--"):
                    if "n" in f[1:]:
                        dash_n = True
                    if "c" in f[1:]:
                        dash_c = True
                    if "o" in f[1:] and j + 1 < len(toks):
                        j += 1
                j += 1
            if j < len(toks) and toks[j] == "--":
                j += 1
            if dash_n:
                return
            if dash_c:
                if j < len(toks):
                    for f in _mdaai_test_files(toks[j], wt_real, repo, cur, depth + 1):
                        add(f)
                return
        if prog.startswith("python"):
            for k, t in enumerate(toks[1:], 1):
                if t == "-m" and k + 1 < len(toks) and toks[k + 1] == "py_compile":
                    return
                if not t.startswith("-"):
                    break
        for t in toks:
            add(_resolve_mdaai_test(t, wt_real, repo, cur))

    seg = []
    for tok in _sh_tokens(cmd):
        if tok == "(":
            handle(seg)
            seg = []
            stack.append(cur)
        elif tok == ")":
            handle(seg)
            seg = []
            if stack:
                cur = stack.pop()
        elif tok in _SHELL_SEP:
            handle(seg)
            seg = []
        else:
            seg.append(tok)
    handle(seg)
    return out


def _red_test_file(trace_path, cmd_files, wt, repo):
    try:
        ran = [
            x.lstrip("+ ")
            for x in Path(trace_path).read_text(errors="replace").splitlines()
            if x[:1] == "+"
        ]
    except OSError:
        return None
    if not ran:
        return None
    cur = Path(wt).resolve()
    for ln in ran[:-1]:
        toks = _unwrap_simple(_sh_tokens(ln))
        if toks and os.path.basename(toks[0]) == "cd":
            arg = next((t for t in toks[1:] if not t.startswith("-")), "")
            if arg:
                cur = Path(
                    os.path.normpath(arg if os.path.isabs(arg) else os.path.join(str(cur), arg))
                )
    hits = [f for f in _mdaai_test_files(ran[-1], wt, repo, cwd=cur) if f in cmd_files]
    return hits[0] if len(hits) == 1 else None


def _record_green(spec, p, e, d):
    status, rc = e.get("status"), e.get("rc")
    if status == "pass":
        if type(rc) is not int or rc != 0:
            return
    elif status == "fail":
        if type(rc) is not int or rc <= 0:
            return
    else:
        return
    wt, repo = spec["wt"], spec["repo"]
    files = _mdaai_test_files(p.get("cmd") or p.get("test") or "", wt, repo)
    if not files:
        return
    if status == "pass":
        targets = [(f, 0) for f in files]
    else:
        culprit = _red_test_file(d / (p["job"] + ".trace"), set(files), wt, repo)
        targets = [(culprit, rc)] if culprit else []
    if not targets:
        return
    tl = os.environ.get("AUTOLAND_TOOLS_LIST")
    if tl is None:
        tl = str(Path(__file__).resolve().parent / "tools-list")
    timeout = float(os.environ.get("AUTOLAND_GREEN_TIMEOUT", str(GREEN_TIMEOUT)))
    env = dict(os.environ)
    env.setdefault("TOOLS_LIST_LIVE", str(spec["root"]))
    for f, code in targets:
        try:
            proc = subprocess.Popen(
                [tl, "green", f, str(code)],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                env=env,
                start_new_session=True,
            )
        except OSError as exc:
            print("GREEN-DATE skip %s rc=%d: %s" % (f, code, exc), flush=True)
            break
        try:
            out = proc.communicate(timeout=timeout)[0]
        except subprocess.TimeoutExpired:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.wait()
            print(
                "GREEN-DATE timeout %s rc=%d: tools-list >%.1fs" % (f, code, timeout),
                flush=True,
            )
            continue
        finally:
            if proc.returncode is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
        if proc.returncode:
            msg = (out or "").strip().splitlines()
            print(
                "GREEN-DATE fail %s rc=%d: tools-list rc=%d %s"
                % (f, code, proc.returncode, msg[-1][:160] if msg else ""),
                flush=True,
            )


def _failed_at(spec, p, d):
    text = (d / (p["job"] + ".log")).read_text(errors="replace")
    if spec["check"] != "tests":
        hits = [m for m in map(_ERR_AT.match, text.splitlines()) if m]
        return "".join("error: %s\n   --> %s:%s:%s\n" % (m[4], m[1], m[2], m[3]) for m in hits)
    files = {c["id"]: c["files"] for c in spec["cards"]}
    owners = lambda f: [c for c, fs in files.items() if f in fs]
    try:
        ran = [x for x in (d / (p["job"] + ".trace")).read_text().splitlines() if x[:1] == "+"]
    except OSError:
        ran = []
    last = ran[-1].lstrip("+ ") if ran else p["test"] or "own checks"
    try:
        words = shlex.split(last)
    except ValueError:
        words = last.split()
    words = [os.path.relpath(w, spec["wt"]) if w.startswith("/") else w for w in words]
    known = [f for w in words for f in sum(files.values(), []) if f == w or f.endswith("/" + w)]
    mine = [f for c in p["cards"] for f in files[c]]
    best = [f for f in known + mine if len(owners(f)) == 1] or known or mine
    if not best:
        return ""
    head = "error: the TEST of %s failed at: %s" % (", ".join(p["cards"]), last[:160])
    return "%s\n   --> %s:1:1\n" % (head, best[0])


def train_check(sf, door, me):
    spec = json.loads(Path(sf).read_text())
    root, wt, job = Path(spec["root"]), Path(spec["wt"]), spec["job"]
    d = Path(sf).parent / job
    d.mkdir(parents=True, exist_ok=True)
    beat, over = root / "state/out" / ("bg-%s.cihb" % job), threading.Event()
    beat.parent.mkdir(parents=True, exist_ok=True)

    def pulse():
        while True:
            beat.touch()
            if over.wait(60):
                return

    threading.Thread(target=pulse, daemon=True).start()
    why, parts, ends, key = "", [], {}, ""
    try:
        cg = _cardgate()
        setup, key = str(d / "setup.log"), cg.repo_key(spec["repo"])
        parts = train_parts(spec, cg)
        why = (
            cg.link_parts(wt, key, setup)
            or cg.fix_deps(wt, None, [], setup)
            or cg.owncheck_setup(wt, key, None, setup)
            or ("" if parts else "no part to run")
        )
        if not why:
            moved = _tree_moved(wt, spec["tip"])
            why = moved and "the setup changed the tree: " + moved
        if not why:
            wait = float(os.environ.get("AUTOLAND_TRAIN_WAIT", DOOR_WAIT))
            full = dict(spec, parts=parts, door=door, wait=wait)
            _put(d / "parts.json", json.dumps(full, indent=1))
            ends = _run_parts(spec, parts, d, me)
    except Exception as e:
        traceback.print_exc(file=sys.stdout)
        why = "%s: %s" % (type(e).__name__, e)
    rows = []
    for p in parts:
        e = ends.get(p["job"]) or {"status": "infra", "why": "it did not start"}
        log = p["job"] + ".log"
        if e["status"] == "fail":
            with open(d / log, "a") as f:
                f.write("\n" + _failed_at(spec, p, d))
        if (
            not why
            and key == "MDAAI-HQ"
            and spec.get("check") == "tests"
            and p.get("own") is None
            and p.get("test")
        ):
            try:
                _record_green(spec, p, e, d)
            except Exception as exc:
                print("GREEN-DATE error %s: %s" % (p["job"], exc), flush=True)
        rows.append(
            {
                "job": p["job"],
                "status": e["status"],
                "gating": True,
                "log": log,
                "seconds": e.get("seconds", 0),
                "cards": p["cards"],
                "test": p["test"],
                "why": e["why"],
                "suspect": bool(e.get("suspect")),
            }
        )
    states = {r["status"] for r in rows}
    if why or not rows or states - {"pass", "fail"}:
        result = "infra"
    else:
        result = "red" if "fail" in states else "green"
    lost = why or "; ".join("%s: %s" % (r["job"], r["why"]) for r in rows if r["status"] == "infra")
    for r in rows:
        print("PART %s %s %ss %s" % (r["job"], r["status"], r["seconds"], r["why"][:200]))
    for r in rows:
        if r["status"] == "fail":
            tail = (d / r["log"]).read_text(errors="replace").splitlines()[-40:]
            print("--- %s failed (%s)\n%s" % (r["job"], r["why"], "\n".join(tail)))
    tree = subprocess.run(
        ["git", "-C", spec["repo"], "rev-parse", spec["tip"] + "^{tree}"],
        capture_output=True,
        text=True,
    ).stdout.strip()
    out = {"green": result == "green", "sha": spec["tip"], "result": result, "why": lost[:600]}
    _put(d / "results.json", json.dumps(dict(out, results=rows), indent=1))
    text = "result=%s\nid=%s\nhead=%s\ntree=%s\nmode=train\nlog=%s\n" % (
        *(result, job, spec["tip"], tree),
        os.path.relpath(d, root),
    )
    ci = root / "state/ci-local"
    ci.mkdir(parents=True, exist_ok=True)
    if result == "green":
        _put(ci / (job + ".ok"), text)
    _put(ci / (job + ".last"), text)
    over.set()
    print("TRAIN-CHECK %s %s parts=%d tree=%s %s" % (job, result, len(rows), tree, lost[:300]))
    return {"green": 0, "red": 1, "infra": 75}[result]


def _run_parts(spec, parts, d, me):
    env = {k: v for k, v in os.environ.items() if not k.startswith(("AUTOLAND_", "LANDER_"))}
    for k in ("CI_LOCAL_SKIP", "LAND_GROUP", "MDAAI_LANDER", "FAIR_GRANT"):
        env.pop(k, None)
    home = os.path.expanduser("~")
    env["PATH"] = ":".join(
        [home + "/.cargo/bin", home + "/.bun/bin", home + "/.local/bin", env.get("PATH", "")]
    )
    env["CI_LOCAL_PRIO"] = "1"
    scratch = Path(spec["wt"] + ".tmp")
    lock, since, dirty, ends = threading.Lock(), set(), [], {}
    suspects = set()

    def one(k):
        p = parts[k]
        name = p["job"]
        with lock:
            if dirty:
                return
            since.add(name)
        for ext in (".start", ".end", ".trace"):
            (d / (name + ext)).unlink(missing_ok=True)
        tmp = scratch / str(k)
        tmp.mkdir(parents=True, exist_ok=True)
        t0 = time.monotonic()
        with open(d / (name + ".log"), "ab") as log:
            rc = subprocess.run(
                [*me, "--train-part", str(d / "parts.json"), str(k)],
                cwd=spec["wt"],
                env=dict(env, TMPDIR=str(tmp)),
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
            ).returncode
        try:
            end = json.loads((d / (name + ".end")).read_text())
        except (OSError, ValueError):
            started = (d / (name + ".start")).exists()
            why = "it %s (rc=%d)" % ("ended without a result" if started else "did not start", rc)
            end = {"status": "infra", "why": why}
        end["seconds"] = round(time.monotonic() - t0, 1)
        with lock:
            ends[name] = end
            moved = "" if dirty else _tree_moved(spec["wt"], spec["tip"])
            if moved:
                dirty.append(moved)
                suspects.update(n for n in since if (d / (n + ".start")).exists())
            elif not dirty:
                since.discard(name)

    with ThreadPoolExecutor(int(os.environ.get("AUTOLAND_TRAIN_PAR", TRAIN_PAR))) as pool:
        list(pool.map(one, range(len(parts))))
    if dirty:
        for p in parts:
            e = ends.setdefault(p["job"], {})
            e.update(status="infra", why="tracked files changed during the check: " + dirty[0])
            e["suspect"] = p["job"] in suspects
    return ends



PREJOIN_JOB = "check"
PREJOIN_MARK = "PREJOIN-END "
_PJ_BUILD = re.compile(
    r"\b(?:vite|next|expo|turbo run|bun run|npm run) build\b|playwright|\bcargo\s|gradle|xcodebuild|\bdocker\s"
)
_PJ_SETUP = ("actions/checkout", "./.github/actions/setup-ci", "actions/cache")
_PJ_INVENTORY = re.compile(rb"\breaddirSync\s*\(|\bglobSync\s*\(|\bimport\.meta\.glob\b")
PJ_WEB = "apps/site"


def prejoin_steps(wt, core):
    steps, out, foreign = [], [], ""
    jobs = [j for _, _, jid, j in core.load_jobs(wt) if jid == PREJOIN_JOB]
    if not jobs:
        return [], [(PREJOIN_JOB, "no such job in the workflows of this tree")]
    for s in jobs[0].get("steps") or []:
        if s.get("uses"):
            if not s["uses"].split("@", 1)[0].startswith(_PJ_SETUP):
                foreign = s["uses"].split("@", 1)[0]
            continue
        run = str(s.get("run") or "")
        name = s.get("name") or run.strip().splitlines()[0]
        why = _pj_left_out(s, run, foreign)
        if why:
            out.append((name, why))
        else:
            steps.append({"name": name, "run": run})
    for name, run in core.SMOKE_SCANNERS:
        why = _pj_left_out({}, run, "")
        if why:
            out.append((name, why))
        else:
            steps.append({"name": name, "run": run})
    tests = []
    for p in sorted(Path(wt, PJ_WEB, "src").rglob("*.test.ts*")):
        if _PJ_INVENTORY.search(p.read_bytes()):
            tests.append(str(p.relative_to(Path(wt, PJ_WEB))))
    if tests:
        run = "cd %s && %s$VITEST run %s" % (
            *(PJ_WEB, core.RT_PICK),
            " ".join(shlex.quote(t) for t in tests),
        )
        steps.append({"name": "Web tests that read the whole tree", "run": run})
    return steps, out


def _pj_left_out(step, run, foreign):
    if _PJ_BUILD.search(run) or _PJ_BUILD.search(json.dumps(step.get("env") or {})):
        return "needs a build or a browser"
    if foreign:
        return "needs the toolchain of " + foreign
    if "CI_LOCAL_BASE" in run:
        return "needs the history of the base"
    if "${{" in json.dumps(step) or step.get("if") or step.get("working-directory"):
        return "needs values only the CI has"
    return ""


PREJOIN_RUNNER = r"""
import base64,json,os,shutil,subprocess as sp,sys,tempfile,threading,time,zlib
spec=json.loads(zlib.decompress(base64.b32decode(sys.argv[1])))
src=os.getcwd(); top=tempfile.mkdtemp(prefix="prejoin-"); t00=time.time(); lock=threading.Lock()
def sh(c,cwd): sp.run(["bash","-euo","pipefail","-c",c],cwd=cwd,check=True,stdout=sp.DEVNULL)
def copy(i,git=None):
    d=os.path.join(top,"l%d"%i,"repo"); os.makedirs(d); q="'%s'"%d; t=time.time()
    sh("tar -c --exclude=node_modules --exclude=./.git . | tar -x -C "+q,src); t1=time.time()
    sh("find . -name node_modules -prune -print | while IFS= read -r m; do cp -al \"$m\" "+q+"/\"$m\"; done",src); t2=time.time()
    if git: sh("cp -al '%s/.git' .git; cp --remove-destination '%s'/.git/{index,config,HEAD} .git/; git update-index -q --refresh || true"%(git,git),d)
    else: sh("git init -q; git config core.looseCompression 0; git config gc.auto 0; printf 'node_modules\n' >>.git/info/exclude; git add -A -f -- . ':(exclude,glob)**/node_modules/**'; git -c user.name=prejoin -c user.email=prejoin@localhost -c commit.gpgsign=false commit -q --no-verify -m prejoin",d)
    print("copy %d: files %.0fs packages %.0fs git %.0fs"%(i,t1-t,t2-t1,time.time()-t2),flush=True)
    return d
env=dict(os.environ,CI="true",HUSKY="0",TURBO_TELEMETRY_DISABLED="1",RUNNER_TOOL_CACHE=os.path.join(top,"tools"),RUNNER_TEMP=os.path.join(top,"temp"))
os.makedirs(env["RUNNER_TEMP"]); os.makedirs(env["RUNNER_TOOL_CACHE"])
def one(s,d,n):
    e=dict(env); files={}
    for k in ("GITHUB_PATH","GITHUB_ENV","GITHUB_OUTPUT","GITHUB_STEP_SUMMARY"):
        files[k]=e[k]=os.path.join(top,"%s-%d"%(k,n)); open(e[k],"a").close()
    t=time.time(); log=os.path.join(top,"log-%d"%n)
    with open(log,"wb") as f:
        rc=sp.run(["bash","--noprofile","--norc","-eo","pipefail","-c",s["run"]],cwd=d,env=e,stdin=sp.DEVNULL,stdout=f,stderr=sp.STDOUT).returncode
    sec=int(time.time()-t+.5)
    out=open(log,errors="replace").read().splitlines()
    with lock:
        print("=== END rc=%d %ds %s"%(rc,sec,s["name"]),flush=True)
        if rc: print("\n".join(out[-60:])+"\n=== (red: %s)"%s["name"],flush=True)
    return rc,sec,files
rows={}; again=[]
def work(i,first,q):
    try:
        d=copy(i,base)
        for n in first or ():
            rc,sec,files=one(spec[n],d,n); rows[n]=[rc,sec]
            for p in open(files["GITHUB_PATH"]).read().split("\n"):
                if p: env["PATH"]=p+":"+env["PATH"]
        if first is not None: ready.set()
        ready.wait()
        while True:
            with lock:
                if not q: return
                n=q.pop(0)
            rc,sec,_=one(spec[n],d,n); rows[n]=[rc,sec]
    except Exception as e:
        broken.append("%s: %s"%(type(e).__name__,e))
    finally:
        if first is not None: ready.set()
ready=threading.Event(); broken=[]
first=[n for n,s in enumerate(spec) if "GITHUB_PATH" in s["run"]]
q=[n for n in range(len(spec)) if n not in first]
q.sort(key=lambda n:-("epository contract" in spec[n]["name"])-("witnesses" in spec[n]["name"])-("Web tests" in spec[n]["name"]))
try:
    base=copy(8)
    ts=[threading.Thread(target=work,args=(i,first if i==0 else None,q)) for i in range(3)]
    [t.start() for t in ts]; [t.join() for t in ts]
    red=[n for n,r in sorted(rows.items()) if r[0]]
    if red and not broken:
        d=copy(9,base)
        for n in red:
            print("once more, alone: "+spec[n]["name"],flush=True)
            rc,sec,_=one(spec[n],d,100+n); rows[n]=[rc,rows[n][1]+sec]
except Exception as e:
    broken.append("%s: %s"%(type(e).__name__,e))
finally:
    shutil.rmtree(top,ignore_errors=True)
if len(rows)!=len(spec) and not broken: broken.append("only %d of %d steps ran"%(len(rows),len(spec)))
print("PREJOIN-END "+json.dumps({"broken":"; ".join(broken)[:300],"seconds":int(time.time()-t00),"steps":[[spec[n]["name"],*rows[n]] for n in sorted(rows)]}),flush=True)
sys.exit(75 if broken else 1 if any(r[0] for r in rows.values()) else 0)
"""


def prejoin_command(steps):
    pack, code = (
        base64.b32encode(zlib.compress(x.encode(), 9)).decode()
        for x in (json.dumps(steps), PREJOIN_RUNNER)
    )
    boot = (
        "import base64,sys,zlib;exec(zlib.decompress(base64.b32decode(sys.argv.pop(2))).decode())"
    )
    return ["python3", "-c", boot, pack, code, "--", "vitest"]


def prejoin_result(rc, log):
    said = [x for x in log.splitlines() if x.startswith(PREJOIN_MARK)]
    try:
        end = json.loads(said[-1][len(PREJOIN_MARK) :])
        red = [name for name, code, _ in end["steps"] if code]
        secs, broken, some = int(end["seconds"]), str(end["broken"]), bool(end["steps"])
    except (IndexError, ValueError, KeyError, TypeError):
        lines = [x for x in log.splitlines() if x.strip() and not x.startswith("BG-END")]
        last = lines[-1] if lines else "no log"
        return "none", [], 0, "rc %s without a result: %s" % (rc, last[-160:])
    if broken or not some or rc != (1 if red else 0):
        return "none", [], secs, broken or "rc %s does not fit its result" % rc
    return ("red" if red else "green"), red, secs, "; ".join(red)


def prejoin_say(card, base):
    state, red = card or (None, [])
    if state == "green":
        return "join", []
    if state == "none":
        return "skip", []
    if state != "red":
        return "wait", []
    if base is None:
        return "base", []
    state, known = base
    if state == "none":
        return "skip", []
    if state not in ("green", "red"):
        return "wait", []
    own = [x for x in red if state == "green" or x not in known]
    return ("red", own) if own else ("skip", [])
