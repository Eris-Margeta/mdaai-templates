#!/usr/bin/env python3
# state-now.py: builds the start text of the main session and keeps the current state of each project.
# Run by hand, by main-handover.sh and by the setup program.
# Without it, a new session could start from old or oversized notes and repeat finished work.
"""Bounded current state and context generation. MDAAI_ROOT selects a fixture root."""

import argparse
from datetime import datetime, timedelta
import os
from pathlib import Path
import importlib.util
import re
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo


ROOT = Path(os.environ.get("MDAAI_ROOT", Path(__file__).resolve().parent.parent))
REPOS = tuple(
    sorted(
        p.stem
        for p in Path(os.environ.get("MDAAI_ROOT") or Path(__file__).resolve().parents[1]).glob("state/now/*.md")
    )
)
SECTIONS = ("HEAD", "DONE recently", "RUNNING", "NEXT", "BLOCKED/OWNER")
TODO = Path("docs/TODO.md")
MISTAKES = Path("docs/MISTAKES.md")
CORE = Path("state/main/CORE.md")
CORE_LIMIT = (
    40 * 1024
)
FIXED_LINES = (
    3 * 1024
)
DELTA_LIMIT = (
    4 * 1024
)
PROMPT_LIMIT = 20 * 1024
PROMPT_LIMIT_INTENSE = (
    50 * 1024
)


def prompt_limit():
    try:
        mode = next(
            (
                l.split("=", 1)[1].strip()
                for l in (ROOT / "state/rules/MODE").read_text().splitlines()
                if l.startswith("MODE=")
            ),
            "",
        )
    except OSError:
        mode = ""
    return PROMPT_LIMIT_INTENSE if mode in ("URGENT", "CRUNCH", "EFFICIENCY") else PROMPT_LIMIT


STANDING = Path("state/rules/STANDING.md")
WAITING = Path("state/owner/WAITING.md")
ORDERS_INDEX = Path("private/orders/INDEX.md")
PACK_BUILD = Path(__file__).resolve().parent / "main-ops" / "pack-build"
PRIORITIES = "1 the health of MAIN 2 the project with the highest priority 3 everything else"


def read(relative):
    try:
        return (ROOT / relative).read_text(encoding="utf-8")
    except OSError:
        raise ValueError(f"cannot read {relative}") from None


def bounded(lines, limit, label):
    if len(lines) > limit:
        raise ValueError(f"{label} has {len(lines)} lines (limit {limit})")
    return "\n".join(lines) + "\n"


def state(repo, text=None):
    lines = (read(f"state/now/{repo}.md") if text is None else text).splitlines()
    bounded(lines, 60, repo)
    sections = {}
    for i, line in enumerate(lines):
        if line.startswith("## "):
            name = line[3:]
            if name not in SECTIONS or name in sections:
                raise ValueError(f"{repo}: unknown or duplicate section {name}")
            sections[name] = i
    if set(sections) != set(SECTIONS):
        raise ValueError(f"{repo}: missing required section")
    ends = sorted(sections.values()) + [len(lines)]
    for name, start in sections.items():
        end = ends[ends.index(start) + 1]
        body = [line for line in lines[start + 1 : end] if line.strip()]
        if not body:
            raise ValueError(f"{repo}: empty section {name}")
        if name == "DONE recently" and len(body) > 10:
            raise ValueError(f"{repo}: DONE recently exceeds 10 lines")
    return lines, sections


def atomic_write(relative, text):
    path = ROOT / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.chmod(temporary, 0o644)
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def set_section(repo, section, text):
    lines, sections = state(repo)
    replacement = text.splitlines()
    if not any(line.strip() for line in replacement):
        raise ValueError("section text must not be empty")
    if any(line.startswith("#") for line in replacement):
        raise ValueError("section text cannot contain headings")
    start = sections[section] + 1
    end = min((i for i in sections.values() if i >= start), default=len(lines))
    lines[start:end] = replacement
    done = lines.index("## DONE recently") + 1
    end = next((i for i in range(done, len(lines)) if lines[i].startswith("## ")), len(lines))
    entries = [line for line in lines[done:end] if line.strip()]
    entries = entries[-10:]
    lines[done:end] = entries
    while len(lines) > 60 and len(entries) > 1:
        del lines[done]
        entries.pop(0)
    state(repo, "\n".join(lines))
    atomic_write(f"state/now/{repo}.md", bounded(lines, 60, repo))


def todo_open():
    items = []
    heading = "TODO"
    current = None
    for line in read(TODO).splitlines():
        if line.startswith("## "):
            heading, current = line, None
        elif re.match(r"\s*- \[[ ~]\] ", line):
            items.append([heading, line.strip()])
            current = items[-1]
        elif line.startswith("- "):
            current = None
        elif current is not None and line[:1].isspace() and line.strip():
            current[1] += " " + line.strip()
    return items


def state_context():
    lines = []
    for repo in REPOS:
        content, _ = state(repo)
        lines += [f"### state/now/{repo}.md", *content]
    return lines


def enforcement_lines():
    out = [
        "ENFORCEMENT: "
        "landing (autoland: DID -> ci -> opus judge -> land), cutting (owner CUT-TRIGGER only, cutters opus+, dedupe by code), "
        "Fable (only with a state/main/FABLE-GRANT line citing an owner order; judges never Fable) and holy-time-is-money "
        "(hooks in every session, ONE log .htim/steps.tsv, slow steps never in the foreground: `htim wait-active` / bg) are "
        "enforced by code. Run /opt/mdaai/hq/bin/main-ops/enforce-doctor (start sequence step 2; handover-gate --start prints it): "
        "RED = fix every FAIL it names before any other work. The watchdog runs it every 10 min (inbox WHY:ENFORCE-OFF / WHY:HTIM-OFF); "
        "the handover is REFUSED while it is red or the prompt lacks the `htim handover` block.",
    ]
    f = ROOT / "state/rules/FACTORY.md"
    if f.is_file():
        m = re.search(r"## SUMMARY[^\n]*\n```\n(.*?)```", f.read_text(errors="replace"), re.S)
        if m:
            out.append(
                "FACTORY SUMMARY (state/rules/FACTORY.md, verbatim; the full rules there win):"
            )
            out += m.group(1).rstrip("\n").splitlines()
    else:
        out.append(
            "FACTORY SUMMARY: HOOK (state/rules/FACTORY.md not written yet; this line renders its SUMMARY block once it exists)."
        )
    return out


def law():
    lines = read("ENTRYPOINT.md").splitlines()
    start = next((i for i, l in enumerate(lines) if l.startswith("## THE LAW")), None)
    if start is None:
        raise ValueError("ENTRYPOINT.md has no THE LAW section")
    end = next(
        (
            i
            for i in range(start + 1, len(lines))
            if lines[i].startswith("## ") or lines[i].startswith("Class: PRIVATE")
        ),
        len(lines),
    )
    out = [l for l in lines[start + 1 : end]]
    return [law_live(l) for l in out]


CTX_GATE = ROOT / "bin/gate/ctx-gate.py"
JOBS_GONE = Path("state/rules/JOBS-REMOVED")
LANES = (
    "Lanes now: Claude workers bin/main-ops/claude-worker.sh <ID> <haiku|sonnet|opus> <brief> = lowest model that can do it "
    "(fable only with owner authorization)."
)


def ctx_gate_values():
    try:
        spec = importlib.util.spec_from_file_location("ctx_gate_live", CTX_GATE)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return (
            int(mod.DUE),
            int(mod.LIMIT),
        )
    except Exception:
        return None


def law_live(line):
    if "dogfooding" in line and (ROOT / "state/rules/EXAMPLETOOL-OFF").exists():
        line = (
            "(PAUSED: state/rules/EXAMPLETOOL-OFF: do not use exampletool) "
            + line
        )
    if line.startswith("Provider order") and (ROOT / JOBS_GONE).exists():
        return LANES
    if line.startswith("Plus (same order)"):
        line = line.replace(
            "start <=20k", "start <=20k"
        )
        v = ctx_gate_values()
        if v:
            due, limit = v
            line = re.sub(r"handover-due at \d+k", f"handover-due at {due // 1000}k", line)
            line = re.sub(r"refused at \d+k", f"refused at {limit // 1000}k", line)
            line += f" LIVE numbers from bin/gate/ctx-gate.py" + "."
    return line


def method():
    found = sorted((ROOT / "private/orders").glob("*-main-working-method.md"))
    if not found:
        raise ValueError(
            "private/orders/*-main-working-method.md missing (run bin/main-ops/pack-build migrate)"
        )
    lines = [
        l for l in found[-1].read_text(encoding="utf-8").splitlines() if re.match(r"\d+\. ", l)
    ]
    if (ROOT / JOBS_GONE).exists():
        lines = [method_current(l) for l in lines]
    return sorted(lines, key=lambda l: int(l.split(".", 1)[0]))




def method_current(line):
    if line.startswith("4. "):
        return (
            "4. Cards: brief state/workers/<ID>.brief.md, first line `# <ID> (<model>, v<N> <dd.mm>; "
            "wall <min>) <title>`, last line the DID/DIDNT format; launch `bin/main-ops/claude-worker.sh <ID> <model> <brief> [cwd]` "
            "(unit mdaai-w-<ID>, result state/workers/<ID>.result); launched ONLY when the unit is active (bin/main-ops/board, "
            "cards-running). Lowest model first (haiku > sonnet > opus); extlane/Nightlane per the lanes line in section 1."
        )
    if line.startswith("5. "):
        return (
            "5. Land: autoland only (DID -> ci-local -> opus judge -> land; state/rules/FACTORY.md). Workers and MAIN never self-land "
            "(no self-landing: land-card.sh refuses worker units without a GOOD judge review). "
            "Commits: author is the owner, no trailers."
        )
    if line.startswith("6. "):
        return re.sub(
            r"\(CRUNCH = Jobs first\)",
            "(URGENT/CRUNCH = Claude workers + extlane within its weekly guard; no Jobs)",
            line,
        )
    if line.startswith("10. "):
        line = line.replace(
            "launch = bin/main-ops/card-launch.sh <repo> <ID> [model] [effort]",
            "launch = bin/main-ops/claude-worker.sh <ID> <model> <brief>",
        )
        return re.sub(
            r"Nights: Jobs slots full",
            "Nights: Nightlane night lane + Claude workers within state/rules/WORKER-LIMITS",
            line,
        )
    return line


STANDING_DAYS = 3


POLICY_PIN = " POLICY "


def now_local():
    env = os.environ.get("MDAAI_NOW")
    if env:
        return datetime.fromisoformat(env).replace(tzinfo=ZoneInfo(os.environ.get("TZ") or "UTC"))
    return datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC"))


def day_age(now, m):
    try:
        day = datetime(now.year, int(m.group(2)), int(m.group(1)), tzinfo=now.tzinfo)
        if day > now + timedelta(days=180):
            day = day.replace(year=now.year - 1)
        return (now.date() - day.date()).days
    except ValueError:
        return 0


def cut_line(line, cap):
    end = cap - 1
    for m in re.finditer(r"private/orders/\S+?\.md", line):
        if m.start() < end < m.end():
            end = m.end()
    while end < len(line) and not line[end].isspace():
        end += 1
    return line if end >= len(line) else line[:end].rstrip() + "…"


def cut_clause(line, cap):
    if len(line) <= cap:
        return line
    keep = 0
    for m in re.finditer(r"\(order [^)]*\)|private/orders/\S+?\.md", line):
        keep = max(keep, m.end())
    best = -1
    for m in re.finditer(r"[.;:,] |\) ", line[: cap - 1]):
        if m.start() + 1 > keep:
            best = m.start() + 1
    if best < 0:
        return cut_line(line, cap)
    return line[:best].rstrip(" ,;:") + "…"


def standing_date(line, now):
    m = re.match(r"- (\d\d)\.(\d\d)\b", line)
    try:
        if m:
            d = datetime(now.year, int(m.group(2)), int(m.group(1))).date()
            return d.replace(year=now.year - 1) if d > (now + timedelta(days=180)).date() else d
        m = re.search(r"private/orders/(\d{4})(\d\d)(\d\d)-", line)
        if m and line.startswith("- private:"):
            return datetime(int(m.group(1)), int(m.group(2)), int(m.group(3))).date()
    except ValueError:
        pass
    return None


def sort_newest_first(lines, now):
    keyed, last = [], None
    for i, l in enumerate(lines):
        d = standing_date(l, now) or last
        last = d
        keyed.append((d, i, l))
    known = [k[0] for k in keyed if k[0]]
    if not known:
        return lines
    top = max(known)
    return [l for d, i, l in sorted(keyed, key=lambda k: (-(k[0] or top).toordinal(), k[1]))]


def standing_core(now=None):
    now = now or now_local()
    out, moved = [], 0
    for line in read(STANDING).splitlines():
        if line.startswith("- private:"):
            out.append(line)
        elif line.startswith("- ") and POLICY_PIN in line:
            out.append(re.sub(r" -> private/orders/\d{8}-\S+\.md$", "", line))
        elif line.startswith("- "):
            m = re.match(r"- (\d\d)\.(\d\d)\b", line)
            old = False
            if m:
                try:
                    day = datetime(now.year, int(m.group(2)), int(m.group(1)), tzinfo=now.tzinfo)
                    if day > now + timedelta(days=180):
                        day = day.replace(year=now.year - 1)
                    old = (now - day).days >= STANDING_DAYS
                except ValueError:
                    pass
            superseded = re.search(r"(?i)\bsuperseded\b", line) and not re.search(
                r"(?i)superseded in part|part superseded", line
            )
            if " HARDEST" in line and not superseded:
                old = False
            aged = (
                bool(m) and day_age(now, m) >= 1
            )
            if aged and not (" HARDEST" in line and not superseded):
                old = True
            if old:
                moved += 1
                continue
            line = re.sub(
                r"^(- )(\d\d\.\d\d \d\d:\d\d) \2 ", r"\1\2 ", line
            )
            line = re.sub(r" -> private/orders/\d{8}-\S+\.md$", "", line)
            line = line.replace(": VERBATIM: ", ": ").replace(" VERBATIM ", " ")
            cap = (
                115 if aged else 400
            )
            out.append(line if len(line) <= cap else cut_clause(line, cap))
    out = sort_newest_first(out, now)
    if moved:
        out.append(
            f"- older: {moved} non-HARDEST/superseded lines > {STANDING_DAYS} days in the standing pack "
            f"({STANDING}, still in force; Read with a limit when a task touches them)"
        )
    return out


def last_orders(count=5):
    if not (ROOT / ORDERS_INDEX).exists():
        return ["- private/orders/INDEX.md missing"]
    rows = sorted(
        (
            l
            for l in read(ORDERS_INDEX).splitlines()
            if re.match(r"- \d{8} \d{4} (?!private )\S+ ", l)
        ),
        reverse=True,
    )
    out, seen = [], set()
    for row in rows:
        m = re.match(r"- (\d{8}) (\d{4}) \S+ (\S+) \| (.*)$", row)
        if m and (m.group(1), m.group(2)) not in seen and len(out) < count:
            seen.add(
                (m.group(1), m.group(2))
            )
            date, hhmm, name, text = m.groups()
            text = text.replace("VERBATIM: ", "")
            text = text if len(text) <= 130 else text[:127] + "..."
            out.append(f"- {date[6:8]}.{date[4:6]} {hhmm[:2]}:{hhmm[2:]} {text}")
    return out


LIVE_WORK = Path(__file__).resolve().parent / "main-ops" / "live-work"


def live_work(max_bytes):
    try:
        result = subprocess.run(
            [sys.executable, str(LIVE_WORK), "--max-bytes", str(max(800, max_bytes))],
            capture_output=True,
            text=True,
            check=False,
            timeout=20,
            env=dict(os.environ, MDAAI_ROOT=str(ROOT)),
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as error:
        return f"- live-work unavailable ({type(error).__name__}): run bin/main-ops/live-work\n"
    if result.returncode != 0 or not result.stdout.strip():
        return (
            "- live-work failed: run bin/main-ops/live-work ("
            + " ".join(result.stderr.split())[:160]
            + ")\n"
        )
    return result.stdout


def topic_index():
    rows = [
        "topic | file | pull when",
        f"standing | {STANDING} | full one-liner list (same as section 5) with source paths",
        f"waiting | {WAITING} | open owner contradictions",
        f"orders | {ORDERS_INDEX} | find a verbatim owner order by date or word",
    ]
    index = ROOT / "state/packs/INDEX.tsv"
    if index.exists():
        for line in index.read_text(encoding="utf-8").splitlines()[1:]:
            topic, _sha, _nbytes, path, pull = (line.split("\t") + [""] * 5)[:5]
            rows.append(f"{topic} | {path} | {pull}")
    return rows


def size(relative):
    path = ROOT / relative
    return path.stat().st_size if path.exists() else 0


def active_programs():
    rows = [
        "## 3 ACTIVE PROGRAMS (long-running, survive handovers; rules: state/GOVERNANCE.md; edit via bin/main-ops/program)"
    ]
    for path in sorted((ROOT / "state/programs").glob("*.md")):
        sec, goal, last = None, "", ""
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.match(r"## (Goal|State)\b", line)
            if m or line.startswith("## "):
                sec = m.group(1) if m else None
            elif sec == "Goal" and not goal and line.startswith("- "):
                goal = line
            elif sec == "State" and not last and line.startswith("- "):
                last = line
        goal = re.sub(r"^- \d\d\.\d\d( \d\d:\d\d)? ", "", goal)
        goal = goal.split(".md: ", 1)[1] if ".md: " in goal else goal
        last = re.sub(r"^- ", "", last)
        rows.append(
            f"- {path.stem}: {goal[:80].rstrip()} | last: {last[:90].rstrip() or '-'} | {path.relative_to(ROOT)}"
        )
    rows.append(
        "- Read each program doc your task touches in full (<= 8 KB); archive/ is never read at start."
    )
    rows += active_program_orders()
    return rows


def active_program_orders(days=2):
    if not (ROOT / ORDERS_INDEX).exists():
        return []
    today = datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC")).date()
    out = []
    for l in sorted(read(ORDERS_INDEX).splitlines(), reverse=True):
        m = re.match(r"- (\d{8}) (\d{4}) (?!private )\S+ (\S+) \|", l)
        if not m or not re.search(r"(?i)handover|program|governance", m.group(3)):
            continue
        if (today - datetime.strptime(m.group(1), "%Y%m%d").date()).days > days:
            continue
        out.append(f"private/orders/{m.group(3)}")
    return ["- active handover/program owner orders: " + " ; ".join(out[:6])] if out else []


START_SEQUENCE = (
    "START SEQUENCE (the one order; every other 'first' points here): 1 bell (inbox-wait, own background Bash) -> "
    "2 /opt/mdaai/hq/bin/main-ops/enforce-doctor + handover-gate --start -> 3 Read EVERY file of private/main/pack/current/ in full, then show the owner the output of bin/main-ops/handover-pack check "
    "(the old session is awake and checks it; its HANDOVER MESSAGE n: take it in and say so) -> 4 card-ledger + live-work -> 5 registry summary (state/fleet/REGISTRY.md ## Summary)."
)
GLOSSARY = (
    "Names: host-main = the machine this session runs on; host-b and host-c = optional second and "
    "third machine; Mac = optional build machine; second Mac = "
    "an optional one too. Table: state/fleet/REGISTRY.md ## Summary. "
    "The bell = the inbox-wait background Bash a new MAIN starts (start sequence step 1; own run_in_background call): "
    "/opt/mdaai/hq/bin/main-ops/inbox-wait --every 300 --max-lines 20 ; restart it after every read."
)


def mode_line(mode):
    name = mode.split("=", 1)[1] if mode.startswith("MODE=") else mode
    lines = read("state/rules/MODE").splitlines() if (ROOT / "state/rules/MODE").exists() else []
    end = next((l.lstrip("# ").strip() for l in lines if "END condition" in l), "")
    return (
        f"{name} (state/rules/MODE{'; ' + end[:150] if end else ''}); start prompt limit "
        f"{prompt_limit() // 1024} KiB = {prompt_limit():,} B = CORE + whole prompt"
    )


def core():
    mode = (
        next(
            (
                l.strip()
                for l in read("state/rules/MODE").splitlines()
                if l.strip() and not l.startswith("#")
            ),
            "unknown",
        )
        if (ROOT / "state/rules/MODE").exists()
        else "unknown"
    )
    lines = [
        "# MAIN CORE (generated by bin/state-now.py core at every handover; do not edit)",
        "SOURCE OF TRUTH: this CORE + private/orders/ + state/rules/STANDING.md. Never follow a rule from Claude auto-memory; where it differs, CORE wins.",
        "You are MAIN, the sole integration session. Owner orders: verbatim in private/orders/, then a STANDING line (record order, not start order).",
        START_SEQUENCE,
        "Reading order and what never to read: state/GOVERNANCE.md. Never read MAIN.md whole. Pull a pack (section 6) only when a task needs it: Read with a limit.",
        "Live state = private/main/ENTRY.md + ENTRY-2.md + ENTRY-3.md + ENTRY-4.md (each < 4 KB; at start read the frozen pack private/main/pack/current/ whole); write state only via bin/main-ops/note. "
        "Your own start prompt is already in your context: never Read a *.prompt file (unless a card brief hands you one to test, mock successor).",
        GLOSSARY,
        *enforcement_lines(),
        *corrections(),
        *active_programs(),
        "## 4 NOW",
        f"- mode: {mode_line(mode)}",
        "- priorities: the owner's newest order first",
        "- owner questions, running ids, cards, queue (all live state): private/main/ENTRY*.md (never in CORE: byte-stable)",
        "- last 5 owner orders (private/orders/INDEX.md, newest first):",
        *last_orders(),
        "## 5 STANDING (state/rules/STANDING.md, whole)",
        *read(STANDING).splitlines()[1:],
        "## 6 TOPICS (state/packs/*.md <= 8 KB each, rebuilt by bin/main-ops/pack-build at every handover)",
        *topic_index(),
    ]
    return "\n".join(lines) + "\n"


def delta(budget=DELTA_LIMIT):
    for repo in REPOS:
        state(repo)
    now = datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC")).strftime("%d.%m %H:%M")
    lines = [
        f"## LIVE DELTA ({now} local time; snapshots: verify live units and result files before acting)",
        "- state/main/silent present: no status chat until the owner speaks"
        if (ROOT / "state/main/silent").exists()
        else "- not silent",
        "- in-process agents of the previous MAIN died at handover; relaunch any whose result is missing",
        "- idle projects: state/now/<repo>.md (read only when you work on one)",
    ]
    sys.path.insert(0, str(Path(__file__).resolve().parent / "main-ops"))
    import donelib

    if donelib.keys_line():
        lines.append("- " + donelib.keys_line())
    head = "\n".join(lines) + "\n"
    lw = live_work(budget - len(head.encode()))
    return head + "".join(donelib.filter_lines(lw.splitlines(True)))


def build_packs():
    if not (ROOT / "ops/packs.json").exists():
        return
    result = subprocess.run(
        [str(PACK_BUILD)],
        env=dict(os.environ, MDAAI_ROOT=str(ROOT)),
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    if result.returncode != 0 or not result.stdout.startswith("PASS"):
        raise ValueError(
            " ".join((result.stdout + result.stderr).split())[:300] or "pack-build failed"
        )


CORRECTION_PINS = (
)


def corrections():
    path = ROOT / "state/owner/CORRECTIONS.md"
    if not path.exists():
        return []
    body = [l for l in path.read_text(encoding="utf-8").splitlines() if l.strip()]
    out = [
        "## 0 OWNER CORRECTIONS (state/owner/CORRECTIONS.md; read these first)"
    ]
    lines = body[1:] if body and body[0].startswith("#") else body
    pinned = [l for l in lines if any(m in l for m in CORRECTION_PINS)]
    chosen = set()
    cut = False
    for line in lines:
        if line in pinned:
            chosen.add(line)
            continue
        trial = [l for l in lines if l in chosen or l == line or l in pinned]
        if len("\n".join(out + trial).encode()) > 3000:
            cut = True
            continue
        chosen.add(line)
    out.extend(l for l in lines if l in chosen)
    if cut:
        out.append("- (more in state/owner/CORRECTIONS.md)")
    return out




def chat_reserve():
    try:
        import importlib.machinery
        import importlib.util

        loader = importlib.machinery.SourceFileLoader(
            "handover_gate", str(ROOT / "bin/main-ops/handover-gate")
        )
        spec = importlib.util.spec_from_loader("handover_gate", loader)
        gate = importlib.util.module_from_spec(spec)
        loader.exec_module(gate)
        ver = gate.version()
        since = gate.chat_since(ver, gate.session_start(ver))
        msgs = gate.chat_messages(since)
        return len(gate.chat_block(msgs, since).encode()) + 1 if msgs else 0
    except Exception:
        return 0


def handover():
    build_packs()
    text = core()
    if len(text.encode()) > CORE_LIMIT:
        raise ValueError(
            f"CORE {len(text.encode())} B > {CORE_LIMIT} B; trim STANDING or the method"
        )
    prefix = ""
    prompt = prefix + text + "\n"
    prompt += delta(prompt_limit() - len(prompt.encode()) - 64 - chat_reserve())
    if len(prompt.encode()) > prompt_limit():
        raise ValueError(f"handover prompt {len(prompt.encode())} B > {prompt_limit()} B")
    if not (ROOT / CORE).exists() or (ROOT / CORE).read_text(encoding="utf-8") != text:
        atomic_write(CORE, text)
    return prompt


def stable():
    for repo in REPOS:
        state(repo)
    build_packs()
    text = core()
    limit = (
        prompt_limit() - FIXED_LINES
    )
    if len(text.encode()) > limit:
        raise ValueError(
            f"CORE {len(text.encode())} B > {limit} B (prompt limit - fixed lines); trim STANDING or the method"
        )
    atomic_write(
        CORE, text
    )
    return text


def complete_definitions():
    definitions = []
    in_section = False
    for line in read(TODO).splitlines():
        if line.startswith("## "):
            if in_section:
                break
            in_section = line.startswith("## 0.")
        elif in_section and re.match(r"\s*(exampletool|examplelib|exampledb) = ", line):
            definitions.append("- " + line.strip())
    if len(definitions) != 3:
        raise ValueError("TODO complete definitions missing")
    return definitions


def mistake_titles():
    if not (ROOT / MISTAKES).exists():
        return ["- Mistakes file absent."]
    titles = []
    for line in read(MISTAKES).splitlines():
        if re.match(r"^#{2,4} #\d+\b", line):
            title = re.sub(r"^#{2,4} ", "", line)
            title = re.split(r"\. (?=[A-Z])", title, maxsplit=1)[0]
            title = re.sub(r"[\w.+-]+@[\w.-]+", "[email]", title)
            title = re.sub(r"(?<!\w)/(?:[\w.~-]+/)*[\w.~-]+", "[path]", title)
            titles.append("- " + title)
        elif re.match(r"^\| \d+ \|", line):
            columns = line.split("|")
            titles.append(f"- #{columns[1].strip()} {columns[3].strip().split('. ')[0]}")
    return titles[-10:] or ["- No numbered mistakes recorded."]


def pack():
    lines = [
        "# Fable daily context pack",
        "## LAW summary (ENTRYPOINT.md THE LAW + LAW.md remain authoritative)",
        "- Owner orders prevail; advice is not a grant.",
        "- Maximum token efficiency/cache reuse; minimal chat; guard recurring errors with gates.",
        "- One MAIN session; clean retirement; hand over before the context limit.",
        "- Consults require owner authorization; read-only Fable CLI; no credentials in workers.",
        "- One writer per file; exact card scope; completion requires fresh named checks and evidence.",
        "## Complete definitions (TODO section 0)",
        *complete_definitions(),
        *state_context(),
        "## TODO open items ([ ] pending + [~] running; retain post-lift scope)",
    ]
    previous = None
    for heading, item in todo_open():
        if heading != previous:
            lines.append(heading)
            previous = heading
        lines.append(item)
    lines += ["## Last 10 mistakes titles", *mistake_titles()]
    return bounded(lines, 170, "Fable pack")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("check")
    commands.add_parser("core-fit")
    setter = commands.add_parser("set")
    setter.add_argument("repo", choices=REPOS)
    setter.add_argument("section", choices=SECTIONS)
    setter.add_argument("text", help="new section body; quote multiline text as one argument")
    commands.add_parser("handover", help="legacy: CORE + live delta (handover-gen.sh)")
    commands.add_parser(
        "core",
        help="stable start prompt body: [exampletool prefix] + CORE (main-handover.sh)",
    )
    packer = commands.add_parser("pack", help="used by fable-pack.sh")
    packer.add_argument(
        "--check", action="store_true", help="validate today's existing pack without writing"
    )
    args = parser.parse_args()
    try:
        if args.command == "check":
            for repo in REPOS:
                state(repo)
            packs = sorted((ROOT / "state/fable").glob("pack-????????.md"))
            for path in packs:
                relative = path.relative_to(ROOT)
                bounded(read(relative).splitlines(), 170, str(relative))
            print(f"PASS 4 state files, {len(packs)} packs")
        elif args.command == "set":
            set_section(args.repo, args.section, args.text)
            print(f"PASS {args.repo} {args.section}")
        elif args.command == "handover":
            print(handover(), end="")
        elif args.command == "core":
            print(stable(), end="")
        elif args.command == "core-fit":
            size = len(core().encode())
            if size > CORE_LIMIT:
                raise ValueError(
                    f"CORE {size} B > {CORE_LIMIT} B with {sum(1 for l in read(STANDING).splitlines() if POLICY_PIN in l)} "
                    "pinned POLICY lines (never truncated): shrink other STANDING/method text"
                )
            print(f"PASS core-fit {size} B <= {CORE_LIMIT} B")
        else:
            stamp = datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC")).strftime("%Y%m%d")
            relative = Path(f"state/fable/pack-{stamp}.md")
            if args.check:
                text = read(relative)
                bounded(text.splitlines(), 170, "Fable pack")
                if text != pack():
                    raise ValueError("Fable pack is stale; regenerate with bin/fable-pack.sh")
            else:
                text = pack()
                atomic_write(relative, text)
            print(f"PASS {relative} {len(text.splitlines())} lines")
    except (OSError, ValueError) as error:
        print("FAIL " + " ".join(str(error).splitlines()))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
