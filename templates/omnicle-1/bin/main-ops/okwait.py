# okwait.py: finds finished results that still wait for the OK of the main session.
# Used by watchdog, entry-doc and handover-gate.
# Without it, ready work can sit unnoticed while others wait for it.
from pathlib import Path
import time

MAX_AGE = 6 * 3600


def scan(root, now=None):
    now = time.time() if now is None else now
    out = []
    for ready in sorted((Path(root) / "state/evidence").glob("*/READY")):
        try:
            t = ready.stat().st_mtime
            if now - t > MAX_AGE:
                continue
            ok = ready.with_name("MAIN-OK")
            if ok.is_file() and ok.stat().st_mtime >= t and ok.stat().st_size > 0:
                continue
            text = ready.read_text(errors="replace")
            if text.startswith("READY shopapp-release"):
                continue
            words = text.split()
        except OSError:
            continue
        sha = next(
            (w for w in reversed(words) if len(w) >= 7 and all(c in "0123456789abcdef" for c in w)),
            "-",
        )
        out.append((ready.parent.name, sha[:12], int((now - t) // 60)))
    return out


def lines(root, now=None):
    return [f"OKWAIT {d} {s} waiting {m}m WHY:OKWAIT" for d, s, m in scan(root, now)]
