#!/usr/bin/env bash
# test-guards-on.sh: tests that a switched-off guard of the AI session is named, one after the other.
# Run by hand after a change to setup/mdaai-setup, setup/hooks.tsv or .claude/settings.json.
# Without it, a guard could be off while every check is green.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd -P)
T=$(mktemp -d "${TMPDIR:-/tmp}/guards-on.XXXXXX") && trap 'rm -rf -- "${T:?}"' EXIT
mkdir -p "$T/hq/bin" && cp -r "$R/setup" "$R/.claude" "$T/hq/" && cp -r "$R/bin/gate" "$R/bin/main-ops" "$T/hq/bin/" || exit 1
rm -f "$T/hq/.claude/settings.local.json"
python3 -I - "$T/hq" <<'PY'
import json, os, re, subprocess, sys
from pathlib import Path

hq = Path(sys.argv[1])
settings, table = hq / ".claude/settings.json", hq / "setup/hooks.tsv"
bad = 0


def guards():
    p = subprocess.run([sys.executable, str(hq / "setup/mdaai-setup"), "guards"], capture_output=True, text=True)
    return p.returncode, p.stdout + p.stderr


def ck(what, ok, out=""):
    global bad
    bad += not ok
    if not ok:
        print("FAIL", what, out.strip()[:300])


orig = settings.read_text()
rows = [x.split("\t") for x in table.read_text().splitlines() if x and x[0] != "#"]
wired = [
    [e, g.get("matcher") or "-", h["command"]]
    for e, gs in json.loads(orig)["hooks"].items() for g in gs for h in g["hooks"]
]
ck("hooks.tsv has exactly the hooks of settings.json", sorted(rows) == sorted(wired))
rc, out = guards()
ck("all on: rc 0", rc == 0, out)
files = set()
for event, matcher, command in rows:
    name = re.findall(r'\$CLAUDE_PROJECT_DIR"?/([\w./-]+)', command)[-1]
    files.add(name)
    s = json.loads(orig)
    for g in s["hooks"][event]:
        if (g.get("matcher") or "-") == matcher:
            g["hooks"] = [h for h in g["hooks"] if h["command"] != command]
    settings.write_text(json.dumps(s))
    rc, out = guards()
    ck(f"off: {event} {name}", rc == 1 and name in out and f"({event}, {matcher})" in out and out.count("\n") == 1, out)
settings.write_text(orig)
for f in sorted(files):
    os.rename(hq / f, hq / "away")
    rc, out = guards()
    ck(f"file gone: {f}", rc == 1 and f"the file {f} is gone" in out, out)
    os.rename(hq / "away", hq / f)
local = hq / ".claude/settings.local.json"
local.write_text('{"disableAllHooks": true}')
ck("disableAllHooks", guards()[0] == 1)
local.unlink()
os.rename(table, hq / "away")
ck("the list itself is gone", guards()[0] == 1)
os.rename(hq / "away", table)
rc, out = guards()
ck("all on again", rc == 0, out)
print("%s: %d guards switched off once, %d files taken away once" % ("FAIL" if bad else "PASS", len(rows), len(files)))
sys.exit(bad > 0)
PY
