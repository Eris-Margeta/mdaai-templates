#!/bin/bash
# test-mdaai-issue-feeder.sh: tests mdaai-issue-feeder with an invented issue list; nothing is
# started.
# Run by hand after a change.
F="$(cd "$(dirname "$0")" && pwd)/mdaai-issue-feeder"
T=$(mktemp -d "${TMPDIR:-/tmp}/feeder.XXXXXX")
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/state/main" "$T/state/inbox" "$T/state/workers" "$T/bin"
cat >"$T/gh" <<'G'
#!/bin/bash
[ "${FAKE_GH_RC:-0}" != 0 ] && { echo "boom" >&2; exit "$FAKE_GH_RC"; }
cat "$FAKE_GH_JSON"
G
cat >"$T/worker" <<'G'
#!/bin/bash
echo "$1 $2 $3" >>"$MDAAI_ROOT/launches"
G
chmod +x "$T/gh" "$T/worker"
export ISSUE_REPO=me/hq
FIX=W$((9900 + 99))-ISS92
export MDAAI_ROOT=$T GH_BIN=$T/gh WORKER_BIN=$T/worker CUTTERS_RUNNING=0 FAKE_GH_JSON=$T/gh.json
pass=0 fail=0
ok() { if [ "$2" = ok ]; then pass=$((pass + 1)); else
  fail=$((fail + 1))
  echo "FAIL: $1"
fi; }
chk() { if eval "$2"; then ok "$1" ok; else ok "$1" no; fi; }
L() { [ -f "$T/launches" ] && wc -l <"$T/launches" || echo 0; }
I() { [ -f "$T/state/inbox/inbox.tsv" ] && grep -c "$1" "$T/state/inbox/inbox.tsv" || echo 0; }

echo '[{"number":50,"title":"new","labels":[],"updatedAt":"x","body":"fix it"}]' >"$T/gh.json"
$F >/dev/null
chk "new issue -> one cutter" '[ "$(L)" = 1 ] && grep -q "^ISS50-CUT opus " "$T/launches"'
chk "brief is a cutter brief with body" 'grep -q "ROLE: cutter" "$T/state/workers/ISS50-CUT.brief.md" && grep -q "fix it" "$T/state/workers/ISS50-CUT.brief.md"'
chk "brief routes project problems to transfer" 'grep -q "gh issue transfer" "$T/state/workers/ISS50-CUT.brief.md" && grep -q "state/ISSUE-REPOS.tsv" "$T/state/workers/ISS50-CUT.brief.md"'
chk "brief says REPO stands alone on its line" 'grep -q "stands alone on its line" "$T/state/workers/ISS50-CUT.brief.md"'
chk "brief carries the briefcheck sentence" 'grep -q "cutgate.py briefcheck <every brief> --round <ids>" "$T/state/workers/ISS50-CUT.brief.md" && grep -q "WHY:CUTCHECK" "$T/state/workers/ISS50-CUT.brief.md"'
chk "mapped" 'grep -q "^50.ISS50-CUT.cutter" "$T/state/main/mdaai-issue-cards.tsv"'
$F >/dev/null
chk "second tick -> none" '[ "$(L)" = 1 ]'
rm -f "$T/state/main/mdaai-issue-cards.tsv"
$F >/dev/null
chk "claim file blocks a second cutter" '[ "$(L)" = 1 ]'

echo '[{"number":51,"title":"h","labels":[{"name":"hold"}],"updatedAt":"x","body":""}]' >"$T/gh.json"
$F >/dev/null
$F >/dev/null
chk "hold label skipped, one inbox line" '[ "$(L)" = 1 ] && [ "$(I "51 skipped")" = 1 ]'

echo '[{"number":52,"title":"n","labels":[],"updatedAt":"x","body":""}]' >"$T/gh.json"
FAKE_GH_RC=1 $F >/dev/null
rc=$?
chk "gh failure -> ALARM, rc 1, no launch" '[ $rc = 1 ] && [ "$(L)" = 1 ] && [ "$(I ALARM)" = 1 ]'
echo 'not json' >"$T/gh.json"
$F >/dev/null
rc=$?
chk "bad json -> ALARM, no launch" '[ $rc = 1 ] && [ "$(L)" = 1 ] && [ "$(I ALARM)" = 2 ]'

echo '[{"number":53,"title":"d","labels":[],"updatedAt":"x","body":""}]' >"$T/gh.json"
printf '53\tW9-X\tcard\t\n' >>"$T/state/main/mdaai-issue-cards.tsv"
echo "DIDNT W9-X WHY:OWN nope" >"$T/state/workers/W9-X.result"
$F >/dev/null
$F >/dev/null
chk "DIDNT card -> one inbox line, no relaunch" '[ "$(I "53 card W9-X ended DIDNT")" = 1 ] && [ "$(L)" = 1 ]'

echo '[{"number":54,"title":"c","labels":[],"updatedAt":"x","body":""}]' >"$T/gh.json"
CUTTERS_RUNNING=2 $F >/dev/null
chk "max 2 cutters" '[ "$(L)" = 1 ]'
$F --dry-run >/dev/null
chk "dry-run launches nothing" '[ "$(L)" = 1 ]'
$F >/dev/null
chk "free slot launches" '[ "$(L)" = 2 ]'

W=$T/state/workers
MAPF=$T/state/main/mdaai-issue-cards.tsv
reset92() {
  rm -f "$W"/*.brief.md "$W"/*.result "$T/state/main/abandoned.txt" "$T/state/main/mdaai-issue-claims/92"
  sed -i '/^92\t/d' "$MAPF"
  : >"$T/launches"
}
cut92() { grep -c '^ISS92-CUT ' "$T/launches"; }
mkbrief() { printf '# %s (sonnet) fix me/hq#92 thing\nROLE: worker\nREPO /opt/mdaai/hq\n' "$1" >"$W/$1.brief.md"; }
echo '[{"number":90,"title":"a","labels":[],"updatedAt":"x","body":""},{"number":91,"title":"b","labels":[],"updatedAt":"x","body":""},{"number":92,"title":"c","labels":[],"updatedAt":"x","body":""}]' >"$T/gh.json"
printf '90\tW9-L\tcard\t\n91\tW9-L\tcard\t\n' >>"$MAPF"

reset92
mkbrief W9999-CARD4648
$F >/dev/null
chk "owned: fake worker not called for ISS92-CUT" '[ "$(cut92)" = 0 ]'
chk "owned: map row records owner" 'grep -q "^92.W9999-CARD4648.card" "$MAPF"'
chk "owned: one inbox line" '[ "$(I "92 owned by W9999-CARD4648")" = 1 ]'
$F >/dev/null
chk "owned: second tick no second line, no launch" '[ "$(I "92 owned by W9999-CARD4648")" = 1 ] && [ "$(cut92)" = 0 ]'

reset92
mkbrief W9999-CARD4648
$F --dry-run >/dev/null
chk "owned dry-run: nothing launched, map untouched" '[ "$(cut92)" = 0 ] && ! grep -q "^92" "$MAPF"'

reset92
mkbrief W9999-CARD4648
echo "W9999-CARD4648 duplicate" >"$T/state/main/abandoned.txt"
$F >/dev/null
chk "abandoned brief does not own" '[ "$(cut92)" = 1 ]'

reset92
mkbrief W9999-CARD4648
echo "DIDNT W9999-CARD4648 WHY:OWN x" >"$W/W9999-CARD4648.result"
$F >/dev/null
chk "DIDNT brief does not own" '[ "$(cut92)" = 1 ]'

reset92
mkbrief W9999-CARD4648
echo "DID W9999-CARD4648 ok" >"$W/W9999-CARD4648.result"
$F >/dev/null
chk "DID brief owns" '[ "$(cut92)" = 0 ] && grep -q "^92.W9999-CARD4648.card" "$MAPF"'

reset92
mkbrief W9999-CARD6811CUT
printf '# W9999-CARD0339 cutter\nROLE: cutter\nfix me/hq#92\n' >"$W/W9999-CARD0339.brief.md"
printf '# W9999-CARD8777 (sonnet)\nsee MISTAKE #92 and order #92\nREPO /opt/mdaai/hq\n' >"$W/W9999-CARD8777.brief.md"
printf '# W9999-CARD9668 (sonnet) shopapp#92\nexample-org/exampledb#92 and example-org/shopapp#92\n' >"$W/W9999-CARD9668.brief.md"
$F >/dev/null
chk "cutter/MISTAKE/order/other-repo briefs never own" '[ "$(cut92)" = 1 ]'

reset92
mkbrief W9999-CARD8669
touch -d '30 days ago' "$W/W9999-CARD8669.brief.md"
$F >/dev/null
chk "brief older than 14 days does not own" '[ "$(cut92)" = 1 ]'

reset92
printf '# W9999-CARD0062 (sonnet) fix issue #92 here\nROLE: worker\nREPO /opt/mdaai/hq\n' >"$W/W9999-CARD0062.brief.md"
$F >/dev/null
chk "title issue #92 in a MDAAI-HQ brief owns" '[ "$(cut92)" = 0 ] && grep -q "^92.W9999-CARD0062.card" "$MAPF"'

reset92
printf '# W9999-CARD99435 (sonnet) fix #386 flakes\nHOLD: dependency wait (me/hq#92): W9999-CARD043292 not landed\nROLE: worker\nREPO /opt/mdaai/hq\n' >"$W/W9999-CARD99435.brief.md"
$F >/dev/null
chk "HOLD waiter does not own" '[ "$(cut92)" = 1 ] && ! grep -q "^92.W9999-CARD99435" "$MAPF"'
reset92
printf '# W9999-CARD99435 (sonnet) fix #386 flakes\nUNHELD: deps landed: '"$FIX"'\nR4 failed on tooling only (me/hq#92, fixed by '"$FIX"')\nROLE: worker\nREPO /opt/mdaai/hq\n' >"$W/W9999-CARD99435.brief.md"
$F >/dev/null
chk "UNHELD + names fix card does not own" '[ "$(cut92)" = 1 ]'
reset92
printf '# W9999-CARD043292 (sonnet) fix me/hq#92\nROLE: worker\nREPO /opt/mdaai/hq\n' >"$W/W9999-CARD043292.brief.md"
$F >/dev/null
chk "ISS92 card owns" '[ "$(cut92)" = 0 ] && grep -q "^92.W9999-CARD043292.card" "$MAPF"'
reset92
printf '# W9999-CARD043292-R2 (sonnet) fix me/hq#92\nround 2 of W9999-CARD043292\nROLE: worker\nREPO /opt/mdaai/hq\n' >"$W/W9999-CARD043292-R2.brief.md"
$F >/dev/null
chk "ISS92 round owns" '[ "$(cut92)" = 0 ] && grep -q "^92.W9999-CARD043292-R2.card" "$MAPF"'
reset92
mkbrief W9999-CARD1987
$F >/dev/null
chk "plain me/hq#92 brief still owns" '[ "$(cut92)" = 0 ]'

echo "tests=$pass/$((pass + fail))"
[ $fail = 0 ]
