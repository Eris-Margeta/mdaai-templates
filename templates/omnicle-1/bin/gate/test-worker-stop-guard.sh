#!/usr/bin/env bash
# test-worker-stop-guard.sh: tests that worker-stop-guard.py blocks and allows a worker's stop as it should.
# Run by hand after changing that guard.
# Without it, a broken guard could let a worker quit while its job is still running.
set -u
HERE="$(cd "$(dirname "$0")" && pwd)"
HOOK="$HERE/worker-stop-guard.py"
T="$(mktemp -d "${TMPDIR:-/tmp}/wsg.XXXXXX")"
trap 'rm -rf "$T"' EXIT
ID=W9999-SG1
mkdir -p "$T/state/workers"
: >"$T/state/workers/$ID.run.sh"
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
  OUT="$(printf '%s' "$1" | MDAAI_ROOT="$T" python3 "$HOOK" 2>"$T/err")"
  RC=$?
}
inp() { python3 -c 'import json,sys;print(json.dumps({"session_id":sys.argv[1],"stop_hook_active":sys.argv[3]=="1","last_assistant_message":sys.argv[2],"transcript_path":"/nonexistent"}))' "$@"; }
blocked() { printf '%s' "$OUT" | python3 -c 'import json,sys;d=json.load(sys.stdin);sys.exit(0 if d.get("decision")=="block" else 1)' 2>/dev/null; }

unset EXAMPLETOOL_CALLER
unset WSG_UNITS
export WSG_UNITS=""
run "$(inp s1 'gate still active' 0)"
ok "a no EXAMPLETOOL_CALLER -> allow silent" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
export EXAMPLETOOL_CALLER=W9999-CARD7605
run "$(inp s1 'x' 0)"
ok "b caller without run.sh -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
export EXAMPLETOOL_CALLER=$ID
run "$(inp s2 "done
DID $ID sha=abc" 0)"
ok "c DID line -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
run "$(inp s3 "DIDNT $ID WHY:DEP x" 0)"
ok "d DIDNT line -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
run "$(inp s4 "$ID GOOD: ok" 0)"
ok "e judge GOOD -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
export WSG_UNITS="mdaai-bg-$ID-gate"
run "$(inp s5 'gate still active' 0)"
ok "f active unit -> block naming unit + foreground" $(blocked && printf '%s' "$OUT" | grep -q "mdaai-bg-$ID-gate" && printf '%s' "$OUT" | grep -qi foreground && echo 1 || echo 0)
g=1
for i in 1 2 3 4 5; do
  run "$(inp s5 'gate still active' 1)"
  blocked || g=0
done
ok "g unit active, stop_hook_active x5 -> still block" $g
export WSG_UNITS=""
run "$(inp s6 'nothing' 0)"
b1=0
blocked && b1=1
run "$(inp s6 'nothing' 1)"
b2=0
blocked && b2=1
run "$(inp s6 'nothing' 1)"
b3=0
blocked && b3=1
ok "h no unit: block, block, then allow" $([ $b1 = 1 ] && [ $b2 = 1 ] && [ $b3 = 0 ] && [ $RC = 0 ] && echo 1 || echo 0)
printf '%s\n' '{"type":"user","message":{"role":"user","content":"hi"}}' \
  "{\"type\":\"assistant\",\"message\":{\"role\":\"assistant\",\"content\":[{\"type\":\"text\",\"text\":\"ok\\nDID $ID sha=1\"}]}}" >"$T/tr.jsonl"
run "{\"session_id\":\"s7\",\"transcript_path\":\"$T/tr.jsonl\"}"
ok "i transcript-only result line -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
run "not json{{"
ok "j malformed stdin -> exit 0 + WARN" $([ $RC = 0 ] && grep -q WARN "$T/err" && echo 1 || echo 0)
k=$(python3 - "$HERE/../.." <<'PY'
import json,sys
r=sys.argv[1];h="bin/gate/worker-stop-guard.py"
for f in (".claude/settings.json",".claude/htim-worker-settings.json"):
    try:
        d=json.load(open(f"{r}/{f}"))
        if not any(h in x.get("command","") for e in d["hooks"]["Stop"] for x in e["hooks"]): print(0);sys.exit()
    except Exception: print(0);sys.exit()
print(1)
PY
)
ok "k settings parse + list hook under Stop" "$k"
export WSG_UNITS="mdaai-bg-$ID-red.service"
run "$(inp t1 "DIDNT $ID WHY:INFRA host down" 0)"
ok "l INFRA + own unit -> block naming job + bg wait" $(blocked && printf '%s' "$OUT" | grep -q "$ID-red" && printf '%s' "$OUT" | grep -q 'bg wait' && echo 1 || echo 0)
export WSG_UNITS=""
run "$(inp t2 "DIDNT $ID WHY:INFRA host down" 0)"
ok "m INFRA, no unit -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
export WSG_UNITS="mdaai-bg-$ID-red.service"
run "$(inp t3 "DIDNT $ID WHY:DEP x" 0)"
ok "n DEP + unit -> block" $(blocked && echo 1 || echo 0)
run "$(inp t4 "DIDNT $ID WHY:LIMIT x" 0)"
ok "o LIMIT + unit -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
run "$(inp t5 "DID $ID sha=1" 0)"
ok "p DID + unit -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
c=1
for i in $(seq 1 120); do
  run "$(inp t6 "DIDNT $ID WHY:INFRA x" 0)"
  blocked || c=0
done
run "$(inp t6 "DIDNT $ID WHY:INFRA x" 0)"
ok "q 121st call same session -> allow (cap)" $([ $c = 1 ] && [ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
export WSG_UNITS="mdaai-bg-OTHER-x.service"
run "$(inp t7 "DIDNT $ID WHY:INFRA x" 0)"
ok "r other id's unit only -> allow" $([ $RC = 0 ] && [ -z "$OUT" ] && echo 1 || echo 0)
echo "$pass/$total"
[ $fail = 0 ]
