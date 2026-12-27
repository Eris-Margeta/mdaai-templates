#!/bin/bash
# test-brief-reuse-guard.sh: tests brief-reuse-guard.py with sample cards in a temporary folder.
# Run it by hand after changing the guard.
# It catches a guard that lets a used card ID be overwritten, or blocks a new one.
set -u

HERE=$(dirname "$(readlink -f "$0")")
REPO=$(readlink -f "$HERE/../..")
G="$HERE/brief-reuse-guard.py"

T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT

mkdir -p "$T/state/workers" "$T/state/cards" "$T/other/state/workers"

printf '# W9999-RES brief\n' >"$T/state/workers/W9999-RES.brief.md"
printf 'DID W9999-RES abc1234\n' >"$T/state/workers/W9999-RES.result"

printf '# W9999-LOG brief\n' >"$T/state/workers/W9999-LOG.brief.md"
printf 'some log\n' >"$T/state/workers/W9999-LOG.log"

printf '# W9999-LED brief\n' >"$T/state/workers/W9999-LED.brief.md"

printf '# W9999-UNL brief\n' >"$T/state/workers/W9999-UNL.brief.md"

printf '# W9999-CUT brief\n' >"$T/state/workers/W9999-CUT.brief.md"

printf '# W9999-LED2 brief\n' >"$T/state/workers/W9999-LED2.brief.md"

printf '# W9999-RES outside\n' >"$T/other/state/workers/W9999-RES.brief.md"

cat >"$T/state/cards/LEDGER.tsv" <<'TSV'
# card-ledger
id	state	age	lane	owner	waiting	evidence
W9999-CUT	CUT	1m	?	-	0	brief only
W9999-LED	LANDED	10m	claude	-	0	landed
TSV

pass=0
fail=0
total=0

run_hook() {
  local payload=$1 errfile=$2
  printf '%s' "$payload" | MDAAI_ROOT="$T" python3 -I "$G" 2>"$errfile"
  return $?
}

mk_write() {
  python3 -I -c 'import json,sys; print(json.dumps({"tool_name":"Write","cwd":sys.argv[2],"tool_input":{"file_path":sys.argv[1],"content":"x"}}))' "$1" "$2"
}

mk_edit() {
  python3 -I -c 'import json,sys; print(json.dumps({"tool_name":"Edit","cwd":sys.argv[2],"tool_input":{"file_path":sys.argv[1],"old_string":"a","new_string":"b"}}))' "$1" "$2"
}

mk_bash() {
  python3 -I -c 'import json,sys; print(json.dumps({"tool_name":"Bash","cwd":sys.argv[2],"tool_input":{"command":sys.argv[1]}}))' "$1" "$2"
}

chk() {
  local name=$1 payload=$2 want_rc=$3 want_err=${4:-}
  local errf="$T/err.txt" rc
  total=$((total + 1))
  run_hook "$payload" "$errf"
  rc=$?
  if [ "$rc" != "$want_rc" ]; then
    echo "FAIL $name: rc=$rc want=$want_rc stderr=$(cat "$errf")"
    fail=$((fail + 1))
    return
  fi
  if [ -n "$want_err" ] && ! grep -qF "$want_err" "$errf"; then
    echo "FAIL $name: stderr missing '$want_err' got='$(cat "$errf")'"
    fail=$((fail + 1))
    return
  fi
  echo "ok   $name"
  pass=$((pass + 1))
}

chk "Write refused on ran ID (.result, abs)" \
  "$(mk_write "$T/state/workers/W9999-RES.brief.md" "$T")" 2 \
  "WHY:ID-REUSE W9999-RES already ran: pick a new ID (or Edit the brief)"

chk "Write refused on ran ID (.log, rel)" \
  "$(mk_write "state/workers/W9999-LOG.brief.md" "$T")" 2 \
  "WHY:ID-REUSE W9999-LOG already ran: pick a new ID (or Edit the brief)"

chk "Write refused on ran ID (LEDGER LANDED)" \
  "$(mk_write "$T/state/workers/W9999-LED.brief.md" "/tmp")" 2 \
  "WHY:ID-REUSE W9999-LED already ran: pick a new ID (or Edit the brief)"

chk "Write allowed for new ID" \
  "$(mk_write "$T/state/workers/W9999-NEW.brief.md" "$T")" 0

chk "Write allowed for unlaunched existing brief" \
  "$(mk_write "$T/state/workers/W9999-UNL.brief.md" "$T")" 0

chk "Write allowed for CUT-only existing brief" \
  "$(mk_write "$T/state/workers/W9999-CUT.brief.md" "$T")" 0

chk "Write allowed for prefix-collision unlaunched ID" \
  "$(mk_write "$T/state/workers/W9999-LED2.brief.md" "$T")" 0

chk "Write allowed outside MDAAI_ROOT" \
  "$(mk_write "$T/other/state/workers/W9999-RES.brief.md" "$T/other")" 0

chk "Write allowed for non-brief file in workers" \
  "$(mk_write "$T/state/workers/W9999-RES.notes.md" "$T")" 0

chk "Edit allowed on ran ID brief" \
  "$(mk_edit "$T/state/workers/W9999-RES.brief.md" "$T")" 0

chk "Bash > refused on ran ID (.result)" \
  "$(mk_bash $'cat > state/workers/W9999-RES.brief.md <<\'EOF\'\nnew\nEOF' "$T")" 2 \
  "WHY:ID-REUSE W9999-RES already ran: pick a new ID (or Edit the brief)"

chk "Bash heredoc-first > refused on ran ID (.log)" \
  "$(mk_bash $'cat <<\'EOF\' > state/workers/W9999-LOG.brief.md\nnew\nEOF' "$T")" 2 \
  "WHY:ID-REUSE W9999-LOG already ran: pick a new ID (or Edit the brief)"

chk "Bash >| refused on ran ID (LEDGER)" \
  "$(mk_bash "printf hi >| \"$T/state/workers/W9999-LED.brief.md\"" "/tmp")" 2 \
  "WHY:ID-REUSE W9999-LED already ran: pick a new ID (or Edit the brief)"

chk "Bash cd + > refused on ran ID" \
  "$(mk_bash "cd $T && echo x > state/workers/W9999-RES.brief.md" "/tmp")" 2 \
  "WHY:ID-REUSE W9999-RES already ran: pick a new ID (or Edit the brief)"

chk "Bash tee (overwrite) refused on ran ID" \
  "$(mk_bash "echo x | tee state/workers/W9999-RES.brief.md" "$T")" 2 \
  "WHY:ID-REUSE W9999-RES already ran: pick a new ID (or Edit the brief)"

chk "Bash >> append allowed on ran ID" \
  "$(mk_bash "echo relaunch >> state/workers/W9999-RES.brief.md" "$T")" 0

chk "Bash tee -a append allowed on ran ID" \
  "$(mk_bash "echo relaunch | tee -a state/workers/W9999-RES.brief.md" "$T")" 0

chk "Bash sed -i allowed on ran ID" \
  "$(mk_bash "sed -i 's/old/new/' state/workers/W9999-RES.brief.md" "$T")" 0

chk "Bash > allowed for new ID" \
  "$(mk_bash "echo hi > state/workers/W9999-NEW.brief.md" "$T")" 0

chk "Bash > allowed for unlaunched existing brief" \
  "$(mk_bash "echo hi > state/workers/W9999-UNL.brief.md" "$T")" 0

chk "Bash quoted > not treated as redirection" \
  "$(mk_bash 'echo "> state/workers/W9999-RES.brief.md"' "$T")" 0

chk "Bash heredoc body > not treated as redirection" \
  "$(mk_bash $'cat <<\'EOF\' > /tmp/not-a-brief.md\n> state/workers/W9999-RES.brief.md\nEOF' "$T")" 0

chk "Malformed JSON fails open with WARN" "{bad json" 0 "WARN brief-reuse-guard"
chk "Non-object JSON fails open with WARN" "[1, 2, 3]" 0 "WARN brief-reuse-guard"

for sf in .claude/settings.json .claude/htim-worker-settings.json; do
  total=$((total + 1))
  if python3 -I -c '
import json, sys
d = json.load(open(sys.argv[1]))
pre = d.get("hooks", {}).get("PreToolUse", [])
ok = any(
    e.get("matcher") == "Write|Bash"
    and any("brief-reuse-guard.py" in h.get("command", "") for h in e.get("hooks", []))
    for e in pre
)
assert ok, f"missing brief-reuse-guard.py registration in {sys.argv[1]}"
' "$REPO/$sf"; then
    echo "ok   registered in $sf"
    pass=$((pass + 1))
  else
    echo "FAIL registered in $sf"
    fail=$((fail + 1))
  fi
done

echo "RESULT: $pass/$total passed ($fail failed)"
[ "$fail" -eq 0 ]
