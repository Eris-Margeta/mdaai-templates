#!/usr/bin/env python3
# owner-activity.py: records when the user last wrote, and tells callers to wait if that was very recent.
# It records from a prompt event; the handover script and watchdog ask it before acting.
# Without it, an automatic handover can cut into a live conversation with the user.
import os
import re
import sys
import time

GATE = "owner-activity"
WINDOW = 300
SKIP_PREFIXES = (
    "<task-notification",
    "Keeper restart",
    "<system-reminder",
    "Another Claude session sent a message:",
    "<cross-session-message",
    "[Cross-session",
)


ORDER = re.compile(
    r"\b(?:do|start|run|make)\s+(?:the|a|your)?\s*hand[\s-]?over\b|\bhand[\s-]?over\s+(?:now|immediately|at once|please)\b"
    r"|\bhand\s+over\s+to\s+(?:a|the)\s+(?:new|next|fresh)\b|^\W*(?:please\s+)?hand[\s-]?over\W*$",
    re.I | re.M,
)
NOT_ORDER = re.compile(
    r"\b(?:don'?t|do not|not|never|no|wait|later|after|before|until|when|if|why|how|did|fix|\w+n't)\b|\?",
    re.I,
)


def is_handover_order(prompt):
    p = prompt.strip()
    return len(p) <= 200 and bool(ORDER.search(p)) and not NOT_ORDER.search(p)


HALT = re.compile(
    r"\b(?:stop|park|pause)\b",
    re.I,
)
WORK = re.compile(
    r"\b(?:work|working|jobs?|projects?|cards?|workers?|all|everything"
    r")(?!\w)",
    re.I,
)
NOT_HALT = re.compile(
    r"\b(?:don'?t|do not|never|didn'?t|won'?t|can'?t|cannot)\s+(?:\w+\s+)?(?:stop|park|pause"
    r")|\bnon[- ]?stop\b",
    re.I,
)


def halt_note(prompt):
    for s in re.split(r"[.!?\n;]+", prompt[:20000]):
        m = HALT.search(s)
        if m and WORK.search(s) and not NOT_HALT.search(s):
            long = m.group(0).lower().startswith("park")
            cmd = "park <project>|all --reason <why>" if long else "stop <project>|all"
            return (
                f"STOP-WORK: the owner writes '{m.group(0)}' about work. If that is the order: bin/main-ops/work {cmd} "
                "--order <order file> (stop = short, park = long; first with --plan). It ends the workers, merges what is "
                "finished, deletes merged branches and folders everywhere. Never by hand."
            )
    return ""


def stamp_file(M):
    return M.path("state/main/owner-last-msg")


def hook(M):
    payload = M.read_payload()
    if M.role(payload) != "main":
        return
    prompt = str(payload.get("prompt") or "").lstrip()
    if prompt.startswith(SKIP_PREFIXES):
        return
    tp = payload.get("transcript_path")
    try:
        tok = M.transcript_tokens(tp) if tp else None
    except Exception:
        tok = None
    if tok is None:
        return
    path = stamp_file(M)
    tmp = f"{path}.{os.getpid()}"
    with open(tmp, "w") as f:
        f.write(f"{int(time.time())}{' handover-order' if is_handover_order(prompt) else ''}\n")
    os.replace(tmp, path)
    note = halt_note(prompt)
    if note:
        print(note)


def check(M, window, now=None):
    now = time.time() if now is None else now
    try:
        with open(stamp_file(M)) as f:
            stamp = f.read().split()
            last = int(stamp[0])
    except (OSError, ValueError, IndexError):
        return 0, "OK owner idle unknown"
    age = int(now - last)
    if stamp[1:2] == [
        "handover-order"
    ]:
        return 0, f"OK owner ordered the handover {age} s ago"
    if 0 <= age < window:
        from datetime import datetime
        from zoneinfo import ZoneInfo

        at = datetime.fromtimestamp(last, ZoneInfo(os.environ.get("TZ") or "UTC")).strftime("%H:%M:%S")
        return 75, (
            f"WAIT {window - age} s (owner message at {at} local time, {age} s ago = the latest owner "
            f"message in your context, not a new one; retry later)"
        )
    return 0, f"OK owner idle {age} s"


def main(argv):
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import _mainhook as M
    except Exception as e:
        print(f"owner-activity: REFUSED, bin/gate/_mainhook.py cannot be loaded ({type(e).__name__}: {e})", file=sys.stderr)
        return 1
    if argv[:1] == ["--check"]:
        window = WINDOW
        if "--window" in argv:
            window = int(argv[argv.index("--window") + 1])
        code, msg = check(M, window)
        print(msg)
        return code
    try:
        hook(M)
    except Exception as e:
        M.event(GATE, "error", f"{type(e).__name__}: {e}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
