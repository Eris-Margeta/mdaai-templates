#!/bin/bash
# test-ctx-preguard.sh: tests the rule in ctx-preguard.py against broad searches over the state folder.
# Run it by hand after changing the guard.
# It catches a rule that stops blocking the main session, or starts blocking others.
set -u
T=$(mktemp -d "${TMPDIR:-/tmp}/preguard.XXXXXX")
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/state/main" "$T/state/workers" "$T/bin/main-ops"
echo MAINSID >"$T/state/main/session-id"
: >"$T/state/workers/A.result"
G=${PREGUARD:-/opt/mdaai/hq/bin/gate/ctx-preguard.py}
run() {
  python3 -c 'import json,sys;print(json.dumps({"session_id":sys.argv[1],"tool_name":"Bash","tool_input":{"command":sys.argv[2]}}))' "$1" "$2" |
    (
      cd "$T" && MDAAI_GATE_ROOT=$T python3 $G >/dev/null 2>&1
      echo $?
    )
}
fail=0
chk() { [ "$(run "$2" "$3")" = "$1" ] || {
  echo "FAIL want rc=$1 [$2] $3"
  fail=1
}; }
chk 2 MAINSID 'grep -rl x state/out/*.log'
chk 2 MAINSID 'grep -r x state'
chk 2 MAINSID 'rg x state/'
chk 2 MAINSID 'cd /x && grep -n x state/out/*.log | head'
chk 0 MAINSID 'grep x state/workers/A.result'
chk 0 MAINSID 'grep -r x bin/main-ops'
chk 0 OTHERSID 'grep -rl x state/out/*.log'
chk 0 OTHERSID 'rg x state/'
[ $fail = 0 ] && echo "PASS 8/8" || exit 1
