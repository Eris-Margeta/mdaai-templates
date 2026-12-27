#!/usr/bin/env bash
# test-owner-cmd-lint.sh: tests the check on commands that the session asks the owner to run. Run it by hand.
# It guards against instructions that do not work from the owner's own computer.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
HOOK="$HERE/owner-cmd-lint.py"
T="$(mktemp -d "${TMPDIR:-/tmp}/ocl.XXXXXX")"
trap 'rm -rf "$T"' EXIT

pass=0
fail=0
total=0

ok() {
  total=$((total + 1))
  if [ "$2" = 1 ]; then
    pass=$((pass + 1))
    echo "ok   $1"
  else
    fail=$((fail + 1))
    echo "FAIL $1"
  fi
}

run() {
  OUT="$(printf '%s' "$1" | env -u MDAAI_WORKER_ID -u MDAAI_ROLE python3 "$HOOK" 2>"$T/err")"
  RC=$?
}

run_worker() {
  OUT="$(printf '%s' "$1" | MDAAI_WORKER_ID=W9999-TEST env -u MDAAI_ROLE python3 "$HOOK" 2>"$T/err")"
  RC=$?
}

inp() {
  python3 -c 'import json,sys;print(json.dumps({"session_id":"s1","stop_hook_active":sys.argv[2]=="1","last_assistant_message":sys.argv[1],"transcript_path":"/nonexistent"}))' "$@"
}

blocked() {
  printf '%s' "$OUT" | python3 -c 'import json,sys;d=json.load(sys.stdin);sys.exit(0 if d.get("decision")=="block" and "ssh -t user@192.0.2.10" in d.get("reason","") else 1)' 2>/dev/null
}

MSG_GOOD_SINGLE=$'Run this from your Mac:\n```bash\nssh -t user@192.0.2.10 \'cd /opt/mdaai/hq && bin/main-ops/board\'\n```'
run "$(inp "$MSG_GOOD_SINGLE" 0)"
ok "a good single-line ssh-wrapped bash block -> allow" "$([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)"

MSG_GOOD_MULTI=$'Run this:\n```sh\nssh -t user@192.0.2.10 \'\n  cd /opt/mdaai/hq\n  sudo systemctl status mdaai-autoland\n\'\n```'
run "$(inp "$MSG_GOOD_MULTI" 0)"
ok "b good multi-line ssh-wrapped sh block -> allow" "$([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)"

MSG_BARE_SRV=$'Check the repo:\n```bash\ncd /opt/mdaai/hq && git status\n```'
run "$(inp "$MSG_BARE_SRV" 0)"
ok "c bare /opt/mdaai/data/ path in bash block -> block with ssh fix" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

MSG_BARE_WORK=$'Run:\n```zsh\nls /opt/mdaai/work/worktrees && bin/main-ops/board\n```'
run "$(inp "$MSG_BARE_WORK" 0)"
ok "d bare /opt/mdaai/work/ + bin/main-ops/ in zsh block -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

MSG_BARE_SUDO=$'Restart it:\n```\nsudo systemctl restart myservice\n```'
run "$(inp "$MSG_BARE_SUDO" 0)"
ok "e bare sudo/systemctl in unlabeled fence -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

MSG_AFTER_SSH=$'```bash\nssh -t user@192.0.2.10 \'echo ok\'\nsystemctl --user status foo\n```'
run "$(inp "$MSG_AFTER_SSH" 0)"
ok "f bare systemctl after ssh line -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

MSG_PYTHON=$'Example:\n```python\nROOT = "/opt/mdaai/hq"\n```'
run "$(inp "$MSG_PYTHON" 0)"
ok "g non-shell python block with /opt/mdaai/data/ -> allow" "$([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)"

run "$(inp "Just log in as you usually do and check the logs." 0)"
ok "h phrase 'log in as you usually do' -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

run "$(inp "On the server run the check script." 0)"
ok "i phrase 'on the server run' -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

run "$(inp "After logging in, inspect the queue." 0)"
ok "j phrase 'after logging in' -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

python3 - "$T/tr.jsonl" <<'PY'
import json, sys
rows = [
    {"type": "user", "message": {"role": "user", "content": "how do I check?"}},
    {
        "type": "assistant",
        "message": {
            "role": "assistant",
            "content": [{"type": "text", "text": "Run:\n```bash\ncat /opt/mdaai/hq/state/main/NOW\n```"}],
        },
    },
]
with open(sys.argv[1], "w") as f:
    for r in rows:
        f.write(json.dumps(r) + "\n")
PY
run "{\"session_id\":\"s2\",\"transcript_path\":\"$T/tr.jsonl\"}"
ok "k transcript-only bare /opt/mdaai/data/ -> block" "$([ $RC = 0 ] && blocked && echo 1 || echo 0)"

run_worker "$(inp "$MSG_BARE_SRV" 0)"
ok "l MDAAI_WORKER_ID set -> skip (allow)" "$([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)"

run "$(inp "$MSG_BARE_SRV" 1)"
ok "m stop_hook_active=true -> allow" "$([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)"

run "not json{{{"
ok "n garbage stdin -> exit 0 silent" "$([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)"

s_ok="$(python3 - "$HERE/../.." <<'PY'
import json, sys
try:
    d = json.load(open(f"{sys.argv[1]}/.claude/settings.json"))
    stops = d["hooks"]["Stop"]
    last_cmds = [x.get("command", "") for x in stops[-1]["hooks"]]
    print(1 if any("owner-cmd-lint.py" in c for c in last_cmds) else 0)
except Exception:
    print(0)
PY
)"
ok "o settings.json valid JSON and owner-cmd-lint.py last in Stop" "$s_ok"

echo "$pass/$total"
[ "$fail" = 0 ]
