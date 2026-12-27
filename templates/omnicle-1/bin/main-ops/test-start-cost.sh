#!/usr/bin/env bash
# test-start-cost.sh
set -u
cd "$(dirname "$0")/../.." || exit 1
SC=$PWD/bin/main-ops/start-cost
T=$(mktemp -d "${TMPDIR:-/tmp}/start-cost.XXXXXX")
trap 'rm -rf "$T"' EXIT
N=0 F=0
ok() {
  N=$((N + 1))
  if [ "$1" = 0 ]; then echo "ok $N $2"; else
    F=$((F + 1))
    echo "not ok $N $2 :: ${3:-}" | cut -c1-900
  fi
}
export MDAAI_ROOT=$T/root MDAAI_TRANSCRIPTS=$T/tr
mkdir -p "$T/tr" "$MDAAI_ROOT/state/main"
A=aaaaaaaa-0000-4000-8000-000000000001 B=bbbbbbbb-0000-4000-8000-000000000002
cat >"$MDAAI_ROOT/state/main/restarts.log" <<E2
2026-01-02T08:59:00+0000 start fresh v7 $A mode=bare
2026-01-02T09:03:00Z handover v7 READ-IN-FULL proven
2026-01-02T09:05:00Z handover v7 CONFIRMED by v6; archived x
2026-01-02T10:59:00+0000 start fresh v8 $B mode=bare
E2
cat >"$T/make.py" <<'E2'
import json, sys

path, mode = sys.argv[1:3]
out = open(path, "w")
w = lambda **d: out.write(json.dumps(d) + "\n")
at = lambda m, s=0: f"2026-01-02T09:{m:02d}:{s:02d}.000Z"
if mode != "noshape":
    w(type="api-request-shape", timestamp=at(0), shape={"system": [{"text": "s" * 1000}], "tools": [{"name": "Bash", "description": "d" * 3000}]})


def ask(rid, base, keep, tail, minute):
    w(type="api-request", id=rid, base=base, keep=keep, tail=tail, timestamp=at(minute), querySource="repl_main_thread")


def blob(h, role, content):
    w(type="api-request-blob", hash=h, message={"role": role, "content": content})


def reply(mid, minute, ctx, out_tokens, calls):
    for cid, name, arg in calls:
        key = "file_path" if name == "Read" else "command"
        w(type="assistant", timestamp=at(minute, 5), message={"id": mid, "role": "assistant", "content": [{"type": "tool_use", "id": cid, "name": name, "input": {key: arg}}],
          "usage": {"input_tokens": 0, "cache_creation_input_tokens": ctx, "cache_read_input_tokens": 0, "output_tokens": out_tokens}})


def result(cid, text):
    return {"type": "tool_result", "tool_use_id": cid, "content": text}


blob("h1", "user", [{"type": "text", "text": "<system-reminder>" + "r" * 483}, {"type": "text", "text": "# MAIN CORE " + "c" * 5488}])
ask("r1", None, 0, ["h1"], 1)
reply("m1", 1, 5000, 100, [("t1", "Read", "/x/private/main/pack/current/1-ENTRY.md"), ("t2", "Bash", "bin/main-ops/enforce-doctor")])
blob("h2", "assistant", [{"type": "tool_use", "id": "t1", "input": {}}, {"type": "tool_use", "id": "t2", "input": {}}])
blob("h3", "user", [result("t1", "p" * 9000), result("t2", "k" * 1000)])
ask("r2", "r1", 1, ["h2", "h3"], 2)
reply("m2", 2, 10100, 50, [("t3", "Bash", "ls")])
blob("h4", "assistant", [{"type": "tool_use", "id": "t3", "input": {}}])
# this result was never written down as sent (no blob h5); its plain record has it
if mode != "lost":
    w(type="user", timestamp=at(2, 30), message={"role": "user", "content": [result("t3", "o" * 2000)]})
ask("r3", "r2", 3, ["h4", "h5"], 3)
reply("m3", 3, 11150, 10, [("t4", "Bash", "ls")])
# after the handover was confirmed: not part of the start
blob("h6", "user", [result("t4", "z" * 90000)])
ask("r4", "r3", 5, ["h6"], 9)
reply("m4", 9, 60000, 10, [("t5", "Bash", "ls")])
E2
python3 "$T/make.py" "$T/tr/$A.jsonl" full
o=$("$SC" v7 2>&1)
rc=$?
TSV=$MDAAI_ROOT/state/out/start-cost.tsv
val() { awk -F'\t' -v p="$1" -v i="${3:-aaaaaaaa}" '$2 == i && $4 == p {print $'"$2"'}' "$TSV"; }
[ $rc = 0 ] && [ -f "$TSV" ] && [ "$(val pack 5)" = 9000 ] && [ "$(val 'tool results: start checks' 5)" = 1000 ]
ok $? "pack and start checks counted in bytes" "rc=$rc $o $(cat "$TSV" 2>&1)"
[ "$(val 'start prompt (CORE)' 5)" = 5500 ] && [ "$(val 'system prompt' 5)" = 1000 ] && [ "$(val 'tool descriptions' 5)" -gt 3000 ]
ok $? "prompt, system prompt and tool descriptions counted" "$(cat "$TSV")"
[ "$(val pack 6)" = 4500 ] && [ "$(val 'tool results: start checks' 6)" = 500 ]
ok $? "tokens = share of the measured growth" "$(val pack 6)"
[ "$(val TOTAL 6)" = 11150 ] && grep -q '11k tokens at the end of the start (handover confirmed)' <<<"$o"
ok $? "the total is the API's number; what came after the confirmation is not in it" "$(val TOTAL 6) $o"
[ "$(val 'tool results: other' 5)" = 2000 ] && ! grep -q 'NOT MEASURED' "$TSV"
ok $? "a message without a sent record is taken from its plain record" "$(cat "$TSV")"
sum=$(awk -F'\t' '$4 != "TOTAL" && $6 ~ /^[0-9]+$/ {s += $6} END {print s}' "$TSV")
[ $((sum - 11150)) -le 5 ] && [ $((11150 - sum)) -le 5 ]
ok $? "the parts add up to the total" "$sum"
[ "$(val 'skill descriptions' 5)" = 0 ] && val 'skill descriptions' 8 | grep -q 'no list of skills'
ok $? "a part that was not sent is said, not left out"

"$SC" v7 >/dev/null 2>&1
[ "$(grep -c '	TOTAL	' "$TSV")" = 1 ]
ok $? "measured again: the rows are replaced" "$(grep -c TOTAL "$TSV")"
python3 "$T/make.py" "$T/tr/$B.jsonl" noshape
"$SC" "$B" >/dev/null 2>&1
val 'tool descriptions' 8 bbbbbbbb | grep -q 'NOT MEASURED' && [ "$(val 'tool descriptions' 5 bbbbbbbb)" = - ] && [ "$(grep -c '	TOTAL	' "$TSV")" = 2 ]
ok $? "no record of the tools: the part is named as not measured, the other session stays" "$(cat "$TSV")"
python3 "$T/make.py" "$T/tr/$B.jsonl" lost
"$SC" v8 --until 2026-01-02T09:05:00Z >/dev/null 2>&1
val 'messages without a record' 8 bbbbbbbb | grep -q 'NOT MEASURED: 1 '
ok $? "a message whose text is nowhere is named" "$(cat "$TSV")"

cp "$TSV" "$T/keep"
o=$("$SC" v99 2>&1)
rc=$?
[ $rc = 1 ] && grep -q 'NOT MEASURED v99' <<<"$o" && cmp -s "$TSV" "$T/keep"
ok $? "unknown session: refused, table untouched" "rc=$rc $o"
: >"$T/tr/$B.jsonl"
o=$("$SC" v8 2>&1)
rc=$?
[ $rc = 1 ] && grep -q 'no main request' <<<"$o" && cmp -s "$TSV" "$T/keep"
ok $? "empty transcript: refused, table untouched" "rc=$rc $o"

echo "$((N - F))/$N passed"
[ $F = 0 ]
