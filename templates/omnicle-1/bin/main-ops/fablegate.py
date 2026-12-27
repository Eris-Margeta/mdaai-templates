#!/usr/bin/env python3
# fablegate.py: refuses to start the most costly model unless the owner has granted it for that card.
# Called by claude-worker.sh and cutgate.py before such a model starts.
# Without it, a session could pick this costly model on its own.
"""fablegate.py -- Fable only on an explicit owner order.


Every path that can start a Fable model (claude-worker.sh, cutgate.py model) calls `check` first.  A Fable run is allowed only when
state/main/FABLE-GRANT has a line

    <card ID> <owner order path> <cli|api> <expiry dd.mm HH:MM>

whose order path is an EXISTING file under private/orders/, whose path kind matches, and whose expiry
(local time, current year; a grant near the year end rolls over) is in the future.

  check <ID> <model> [--path cli|api]   rc 0 (not fable, or granted: "OK fable <ID> ...")
                                        rc 7 "REFUSED <ID> WHY:FABLE-NOGRANT <why>"
  list                                  valid grants now (one per line)
  scan [root]                           static scan: every non-backup script under bin/ that names a fable
                                        model in a launch must call fablegate (rc 1 + names the file otherwise)

Env (tests): FABLE_GRANT_FILE, FABLE_GRANT_ORDERS, FABLEGATE_NOW (epoch).
A fallback to a cheaper model in claude-worker.sh needs no grant: it only ever lowers the model.
"""

import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path

try:
    from zoneinfo import ZoneInfo

    TZ = ZoneInfo(os.environ.get("TZ") or "UTC")
except Exception:
    TZ = None

D = Path(os.environ.get("MDAAI_ROOT", "/opt/mdaai/hq"))


def is_fable(model):
    return "fable" in (model or "").lower()


def paths():
    f = Path(os.environ.get("FABLE_GRANT_FILE", D / "state/main/FABLE-GRANT"))
    o = Path(os.environ.get("FABLE_GRANT_ORDERS", D / "private/orders"))
    return f, o


def _now():
    return float(os.environ.get("FABLEGATE_NOW") or time.time())


def parse_expiry(text, now):
    m = re.fullmatch(r"(\d{1,2})\.(\d{1,2})\.?\s+(\d{1,2}):(\d{2})", text.strip())
    if not m:
        return None
    d, mo, h, mi = (int(x) for x in m.groups())
    year = datetime.fromtimestamp(now, TZ).year
    try:
        t = datetime(year, mo, d, h, mi, tzinfo=TZ).timestamp()
    except ValueError:
        return None
    if t < now - 300 * 86400:
        t = datetime(year + 1, mo, d, h, mi, tzinfo=TZ).timestamp()
    return t


def grants(now=None):
    now = _now() if now is None else now
    f, orders = paths()
    out = []
    if not f.exists():
        return out
    for line in f.read_text(errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        p = line.split(None, 3)
        if len(p) < 4:
            out.append((p[0] if p else "?", "", "", None, "malformed line (need 4 fields)"))
            continue
        cid, order, kind, exp = p
        problem = None
        op = Path(order)
        if not op.is_absolute():
            op = D / order
        try:
            inside = op.resolve().is_relative_to(orders.resolve())
        except Exception:
            inside = False
        if not (inside and op.is_file()):
            problem = "order %s is not an existing file in %s" % (order, orders)
        e = parse_expiry(exp, now)
        if problem is None and e is None:
            problem = "expiry '%s' is not dd.mm HH:MM" % exp
        if problem is None and e <= now:
            problem = "grant expired %s" % exp
        if problem is None and kind not in ("cli", "api"):
            problem = "path kind '%s' is not cli|api" % kind
        out.append((cid, order, kind, e, problem))
    return out


def check(cid, model, kind="cli", now=None):
    if not is_fable(model):
        return 0, "OK %s not fable (%s)" % (cid, model)
    seen = []
    for g in grants(now):
        if g[0] != cid:
            continue
        if g[4]:
            seen.append(g[4])
            continue
        if g[2] != kind:
            seen.append("grant is %s, this path is %s" % (g[2], kind))
            continue
        return 0, "OK fable %s order=%s path=%s" % (cid, g[1], kind)
    why = "; ".join(seen) if seen else "no line for %s in %s" % (cid, paths()[0])
    return 7, (
        "REFUSED %s WHY:FABLE-NOGRANT %s (Fable only on an explicit owner order; "
        "MAIN adds '<ID> <private/orders/...> <cli|api> <dd.mm HH:MM>' to state/main/FABLE-GRANT)"
        % (cid, why)
    )


LAUNCH_RE = re.compile(
    r"(claude\s[^\n]*--model[ =\"']*[^\s\"']*fable|claude-fable-\d|CUTTER_MODEL\s*=\s*fable)"
)
SKIP_RE = re.compile(
    r"(\.bak|\.orig|__pycache__|/tests?/|/test-|test_|\.md$|\.json$|\.tsv$|\.log$)"
)
NON_LAUNCHERS = {
    "bin/main-ops/ladder",
    "bin/ledger-report.py",
    "bin/card-lint.py",
    "bin/main-ops/worker_telemetry.py",
    "bin/main-ops/fablegate.py",
    "bin/main-ops/enforce-doctor",
}


def scan(root):
    root = Path(root)
    bad = []
    for p in sorted((root / "bin").rglob("*")):
        if not p.is_file():
            continue
        rel = str(p.relative_to(root))
        if SKIP_RE.search(rel) or rel in NON_LAUNCHERS:
            continue
        try:
            t = p.read_text(errors="strict")
        except Exception:
            continue
        if LAUNCH_RE.search(t) and "fablegate" not in t:
            bad.append(rel)
    return bad


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd = argv[0]
    if cmd == "check":
        a = argv[1:]
        kind = "cli"
        if "--path" in a:
            i = a.index("--path")
            kind = a[i + 1] if i + 1 < len(a) else ""
            a = a[:i] + a[i + 2 :]
        if len(a) != 2:
            print("usage: fablegate.py check <ID> <model> [--path cli|api]", file=sys.stderr)
            return 2
        rc, t = check(a[0], a[1], kind)
        if rc or is_fable(a[1]):
            print(t, file=sys.stdout if rc == 0 else sys.stderr)
        return rc
    if cmd == "list":
        for g in grants():
            print("%s %s %s %s" % (g[0], g[2], g[1], "VALID" if not g[4] else "INVALID " + g[4]))
        return 0
    if cmd == "scan":
        bad = scan(argv[1] if len(argv) > 1 else D)
        for b in bad:
            print("UNGATED fable launch in %s" % b)
        return 1 if bad else 0
    print("unknown command %s" % cmd, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
