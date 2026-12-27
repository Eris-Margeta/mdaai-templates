#!/usr/bin/env bash
# test-feed.sh
here=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/test-feed.XXXXXX")
trap 'rm -rf "$T"' EXIT
export PYTHONDONTWRITEBYTECODE=1
fails=0
ok() { if eval "$2"; then echo "ok   $1"; else
  echo "FAIL $1"
  fails=$((fails + 1))
fi; }

cat >"$T/run.py" <<'PY'
import os, runpy, subprocess, sys, time
now = [float(os.environ.get("START", "1000000"))]; end = now[0] + float(os.environ.get("SPAN", "100"))
nap = time.sleep
def sleep(s):
    # subprocess naps while a child ends: those are real and must not move the planted clock
    if sys._getframe(1).f_globals.get("__name__") != "__main__": return nap(s)
    now[0] += s
    if now[0] > end: raise SystemExit(0)
real = subprocess.run
def run(a, **k):
    p = real(a, **k)
    if p.returncode == 99: raise subprocess.TimeoutExpired(a, 170)
    return p
time.time, time.sleep, subprocess.run = lambda: now[0], sleep, run
prog = sys.argv[1]; sys.argv = [prog] + sys.argv[2:]
runpy.run_path(prog, run_name="__main__")
PY

mkdir "$T/path"
cat >"$T/path/systemctl" <<'SH'
#!/bin/sh
case "$*" in
  *list-units*) for f in "$FEED_ROOT"/units/*; do [ -e "$f" ] && [ ! -e "$f.hidden" ] && echo "mdaai-w-${f##*/}.service x"; done; true ;;
  *show*)
    [ -e "$FEED_ROOT/show.cmd" ] && . "$FEED_ROOT/show.cmd"
    for a; do u=$a; done; u=${u#mdaai-w-}; u=${u%.service}
    if [ -s "$FEED_ROOT/units/$u" ]; then cat "$FEED_ROOT/units/$u"
    elif [ -e "$FEED_ROOT/units/$u" ]; then echo active
    else echo inactive; fi ;;
esac
SH
cat >"$T/launcher" <<'SH'
#!/bin/bash
i=$1; R=$FEED_ROOT
echo "$i" >>"$R/calls"
n=$(grep -cx "$i" "$R/calls"); f=$R/answers/$i.$n
[ -e "$f" ] || f=$(ls "$R/answers/$i".* | sort -t. -k2 -n | tail -1)
. "$f"
SH
chmod +x "$T/path/systemctl" "$T/launcher"

new_case() {
  R=$T/$1
  D=$R/state/out/feed-run; shift
  mkdir -p "$D" "$R/bin/main-ops" "$R/state/workers" "$R/state/cards" "$R/state/inbox" "$R/state/autoland" "$R/units" "$R/answers" "$R/app/plan" "$R/work/tmp" "$R/work/worktrees"
  cp "$T/launcher" "$R/bin/main-ops/claude-worker.sh"
  : >"$R/state/cards/LEDGER.tsv"
  : >"$R/app/plan/STATUS.tsv"
  : >"$R/calls"
  : >"$D/feed.done"
  : >"$D/feed.tsv"
  echo 1000 >"$D/feed.disk"
  for c; do card "$c"; done
}
card() {
  printf '%s\tsonnet\t%s\t%s\t-\n' "$1" "${2:--}" "${3:--}" >>"$D/feed.tsv"
  printf '# %s\ntext\n' "$1" >"$R/state/workers/$1.brief.md"
}
answer() { echo "$3" >"$R/answers/$1.$2"; }
feed() {
  local prog=$here/feed rc=0
  if [ -n "${FEED_OLD:-}" ]; then
    prog=$R/old.py
    sed \
      -e 's#/opt/mdaai/work/sample-runtime#__FEED_APP__#g' \
      -e 's#/opt/mdaai/work/#__FEED_WORK__/#g' \
      -e 's#"/opt/mdaai/hq"#"__FEED_ROOT__"#g' \
      -e "s#__FEED_ROOT__#$R#g" \
      -e "s#__FEED_APP__#$R/app#g" \
      -e "s#__FEED_WORK__#$R/work#g" \
      "$FEED_OLD" >"$prog"
  fi
  SPAN=${1:-100} FEED_ROOT=$R FEED_APP=$R/app FEED_WORK=$R/work PATH=$T/path:$PATH timeout 600 python3 -I "$T/run.py" "$prog" >>"$R/out" 2>&1 || rc=$?
  if [ "$rc" -ne 0 ] || grep -q "Traceback" "$R/out"; then
    echo "FAIL feed crash (rc=$rc) in $R/out:" >&2
    tail -n 20 "$R/out" >&2
    fails=$((fails + 1))
    return 1
  fi
}
calls() { grep -cx "$1" "$R/calls"; }
last() { grep "^$1	" "$D/feed.done" | tail -1 | cut -f3; }
lines() { grep -c "^$1	" "$D/feed.done"; }
inbox() { cat "$R/state/inbox/inbox.tsv" 2>/dev/null | grep -c "$1"; }

CONF='echo "REFUSED lane claude: no cardgate conformance PASS for the committed cardgate.py; run bin/main-ops/test-cardgate-lane.sh claude"'
GO='echo "LAUNCHED $i pid=1"'

new_case conf A
answer A 1 "$CONF"
answer A 2 "$CONF"
answer A 3 "$GO"
feed 170
ok "conformance: second try not before 3 minutes" '[ "$(calls A)" = 1 ] && [ "$(lines A)" = 0 ]'
rm "$D/feed.wait" 2>/dev/null
: >"$R/calls"
feed 2000
ok "conformance missing twice, then free: started once" '[ "$(calls A)" = 3 ] && [ "$(lines A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ]'
ok "under 10 minutes of waiting: no inbox line" '[ "$(inbox "FEED A waits")" = 0 ]'

new_case nag A
answer A 1 "$CONF"
feed 1500
ok "after 10 minutes one inbox line with the cure" '[ "$(inbox "FEED A waits.*cure: bin/main-ops/test-cardgate-lane.sh claude")" = 1 ] && [ "$(lines A)" = 0 ]'
ok "3 minutes, then every 5" '[ "$(calls A)" = 6 ]'

new_case six A
answer A 1 "$CONF"
feed 100
python3 - "$D/feed.wait" <<'PY'
import json, sys
w = json.load(open(sys.argv[1]))
w["A"].update(since=1000000 - 6 * 3600 + 600, next=0)
json.dump(w, open(sys.argv[1], "w"))
PY
feed 500
ok "just under 6 hours: not final" '[ "$(lines A)" = 0 ]'
feed 1500
ok "6 hours over: final with the reason" '[ "$(lines A)" = 1 ] && case "$(last A)" in "REFUSED gave up after 6 h:"*conformance*) true;; *) false;; esac'
n=$(calls A)
feed 2000
ok "the 6 hour line stays final after a restart" '[ "$(calls A)" = "$n" ]'

new_case wall A B
answer A 1 'echo "REFUSED A WHY:WALL header wall 120 > lane sonnet WALL 90"'
answer B 1 'echo "something nobody knows"'
feed 1500
ok "WHY:WALL = final at once" '[ "$(calls A)" = 1 ] && case "$(last A)" in REFUSED*WHY:WALL*) true;; *) false;; esac'
ok "unknown text = final at once" '[ "$(calls B)" = 1 ] && case "$(last B)" in REFUSED*nobody*) true;; *) false;; esac'

new_case tunit A
answer A 1 'touch "$R/units/A" "$R/units/A.hidden"; exit 99'
feed 1500
ok "timeout and unit there = LAUNCHED, one start" '[ "$(calls A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ]'
new_case tres A
answer A 1 'echo "DID A" >"$R/state/workers/A.result"; exit 99'
feed 1500
ok "timeout and result there = LAUNCHED, one start" '[ "$(calls A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ]'
new_case tnone A
answer A 1 'exit 99'
answer A 2 "$GO"
feed 1000
ok "timeout and no unit: tried again" '[ "$(calls A)" = 2 ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'

new_case sysbus A
answer A 1 'printf "echo Failed to connect to bus >&2; exit 1\n" >"$R/show.cmd"; exit 99'
answer A 2 "$GO"
feed 600
ok "timeout then systemctl bus error: not LAUNCHED, not restarted" '[ "$(calls A)" = 1 ] && [ "$(lines A)" = 0 ]'
rm "$R/show.cmd"
START=1000620 feed 100
ok "systemctl recovers with no unit: retried and LAUNCHED" '[ "$(calls A)" = 2 ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'

new_case sysbus_live A
answer A 1 'echo failed >"$R/units/A"; touch "$R/units/A.hidden"; printf "echo Failed to connect to bus >&2; exit 1\n" >"$R/show.cmd"; exit 99'
answer A 2 "$GO"
feed 100
ok "timeout with unit then bus error: not LAUNCHED yet, not restarted" '[ "$(calls A)" = 1 ] && [ "$(lines A)" = 0 ]'
rm "$R/show.cmd"
START=1000120 feed 40
ok "systemctl recovers with failed unit: LAUNCHED once next round" '[ "$(calls A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'

new_case systo A
echo 'exit 99' >"$R/show.cmd"
answer A 1 "$GO"
feed 100
ok "systemctl show timeout: neither started nor LAUNCHED" '[ "$(calls A)" = 0 ] && [ "$(lines A)" = 0 ]'
rm "$R/show.cmd"
START=1000120 feed 100
ok "systemctl show timeout clears: started next round" '[ "$(calls A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'

USED='echo "REFUSED $i: ID already used (state/workers or card branch); pick a new ID or ID_REUSE=1" >&2; exit 3'
new_case used A
answer A 1 'exit 99'
answer A 2 "$USED"
answer A 3 "$GO"
feed 2000
ok "ID used after an own try: not final" '[ "$(calls A)" = 3 ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'
new_case usedr A
answer A 1 "$CONF"
answer A 2 'echo x >"$R/state/workers/A.result"; '"$USED"
feed 2000
ok "ID used after an own try, result there = LAUNCHED" '[ "$(calls A)" = 2 ] && [ "$(last A)" = "LAUNCHED sonnet" ]'
new_case usedf A
answer A 1 "$USED"
feed 2000
ok "ID used without an own try = final" '[ "$(calls A)" = 1 ] && case "$(last A)" in REFUSED*"ID already used"*) true;; *) false;; esac'

new_case old A B C E
printf 'A\t01:00\tREFUSED %s\n' "REFUSED lane claude: no cardgate conformance PASS for the committed cardgate.py" >>"$D/feed.done"
printf 'B\t01:00\tREFUSED %s\n' "REFUSED lane claude: no cardgate conformance PASS for the committed cardgate.py" >>"$D/feed.done"
printf 'C\t01:00\tREFUSED REFUSED C WHY:WALL header wall 120\nE\t01:00\tLAUNCHED sonnet\n' >>"$D/feed.done"
echo "DID B" >"$R/state/workers/B.result"
for c in A B C E; do answer $c 1 "$GO"; done
feed 1000
ok "old REFUSED line for a passing reason: started" '[ "$(calls A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ]'
ok "old passing line with a result, old WALL line, LAUNCHED line: left alone" '[ "$(calls B)$(calls C)$(calls E)" = 000 ]'

new_case alone A B C
touch "$R/units/A"
echo "DID B" >"$R/state/workers/B.result"
printf 'C\t01:00\tLAUNCHED sonnet\n' >"$D/feed.done"
for c in A B C; do answer $c 1 "$GO"; done
feed 1000
ok "unit, result or LAUNCHED line: never started again" '[ ! -s "$R/calls" ]'

new_case needs
card A N
answer A 1 "$GO"
feed 100
ok "unmet need: HOLD line, no start" '[ ! -s "$R/calls" ] && grep -q "^HOLD: FEED waits for N;" "$R/state/workers/A.brief.md"'
printf 'N\tLANDED\n' >"$R/state/cards/LEDGER.tsv"
feed 100
ok "need landed: HOLD line gone, started" '[ "$(calls A)" = 1 ] && ! grep -q "^HOLD:" "$R/state/workers/A.brief.md"'

new_case max A B
answer A 1 'touch "$R/units/$i"; '"$GO"
answer B 1 "$GO"
echo 1 >"$D/feed.max"
feed 200
ok "feed.max holds" '[ "$(calls A)" = 1 ] && [ "$(calls B)" = 0 ]'
new_case per A B
answer A 1 'touch "$R/units/$i"; '"$GO"
answer B 1 "$GO"
echo "opus=1 sonnet=1 haiku=1 extlane=5" >"$D/feed.per"
feed 200
ok "feed.per holds the second card of a model" '[ "$(calls A)" = 1 ] && [ "$(calls B)" = 0 ]'
new_case disk A
answer A 1 "$GO"
echo -1 >"$D/feed.disk"
feed 200
ok "disk limit holds" '[ ! -s "$R/calls" ]'
new_case stop A
answer A 1 "$GO"
touch "$D/feed.stop"
feed 200
ok "feed.stop ends the program" '[ ! -s "$R/calls" ] && grep -q "feeder off" "$R/out"'

new_case tree
card A - /planted
answer A 1 "$GO"
printf '#!/bin/sh\nif [ -e "%s/free" ]; then mkdir -p "%s/work/worktrees/$2"; else echo "REFUSED no free folder"; exit 1; fi\n' "$R" "$R" >"$R/bin/main-ops/card-worktree"
chmod +x "$R/bin/main-ops/card-worktree"
feed 100
ok "no folder: waits, not written as refused" '[ "$(lines A)" = 0 ] && [ ! -s "$R/calls" ]'
touch "$R/free"
START=1000400 feed 100
ok "folder free: started" '[ "$(calls A)" = 1 ] && [ "$(last A)" = "LAUNCHED sonnet" ]'

n=0
for why in 'REFUSED A WHY:LAUNCHING another launch of A is in progress' 'REFUSED A WHY:LOAD load 90' 'WAIT overlap bin/x held by B (card)' 'REFUSED A WHY:SLOTS no free slot' 'REFUSED A: earlier round mdaai-w-A-R1 still running'; do
  n=$((n + 1))
  new_case pass$n A
  answer A 1 "echo '$why'"
  answer A 2 "$GO"
  feed 1000
  ok "passing: $why" '[ "$(calls A)" = 2 ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'
done

new_case arg A
mv "$D" "$R/other"
D=$R/other
answer A 1 "$GO"
FEED_DIR=other feed 100
ok "FEED_DIR moves the data folder" '[ "$(last A)" = "LAUNCHED sonnet" ]'
ok "header says what it does" 'grep -q "^# feed: " "$here/feed"'
new_case badline
printf 'X\tsonnet\t-\t-\t/srv/nowhere\nonlyoneword\nY\tsonnet\t-\t-\tno-pipe\n' >"$D/feed.tsv"
card C
answer C 1 "$GO"
feed 200
ok "bad lines skipped, the good one starts" '[ "$(calls C)" = 1 ] && [ "$(calls X)$(calls Y)" = 00 ]'
ok "one inbox line per bad line, with number and fault" '[ "$(inbox "feed.tsv line 1 skipped: column 5")" = 1 ] && [ "$(inbox "feed.tsv line 2 skipped")" = 1 ] && [ "$(inbox "feed.tsv line 3 skipped: column 5")" = 1 ]'

new_case round
mkdir "$R/work/worktrees/W1-A" "$R/work/worktrees/W1-B"
printf 'W1-A-R2\tsonnet\t-\t-\t%s\nW1-C-R2\tsonnet\t-\t-\t%s\n' "$R/work/worktrees/W1-A" "$R/work/worktrees/W1-B" >"$D/feed.tsv"
for c in W1-A-R2 W1-C-R2; do
  printf '# %s\n' $c >"$R/state/workers/$c.brief.md"
  answer $c 1 'echo "$4" >"$R/cwd.$i"; '"$GO"
done
feed 200
ok "round tree in column 5 is used as it is" '[ "$(cat "$R/cwd.W1-A-R2" 2>/dev/null)" = "$R/work/worktrees/W1-A" ]'
ok "tree of another card in column 5: line skipped" '[ "$(calls W1-C-R2)" = 0 ] && [ "$(inbox "feed.tsv line 2 skipped")" = 1 ]'

LOAD='echo "REFUSED $i WHY:LOAD load 90"'
AGAIN='if [ "${ID_REUSE:-}" = 1 ]; then touch "$R/reused"; echo "LAUNCHED $i"; else '"$USED"'; fi'
tree_case() {
  new_case "$1"
  card A - /planted
  git init -q "$R/repo"
  git -C "$R/repo" -c user.name=t -c user.email=t@t commit -q --allow-empty -m base
  printf '#!/bin/sh\ngit -C "%s/repo" worktree add -q -b "card/$2" "%s/work/worktrees/$2" HEAD\n' "$R" "$R" >"$R/bin/main-ops/card-worktree"
  chmod +x "$R/bin/main-ops/card-worktree"
  answer A 1 "$2; $LOAD"
  answer A 2 "$AGAIN"
  feed 2000
}
refused_kept() { [ ! -e "$R/reused" ] && ! grep -q LAUNCHED "$D/feed.done"; }
tree_case made true
ok "own folder, load, ID used: started with ID_REUSE=1" '[ -e "$R/reused" ] && [ "$(last A)" = "LAUNCHED sonnet" ] && [ "$(lines A)" = 1 ]'
tree_case commit 'git -C "$R/work/worktrees/$i" -c user.name=t -c user.email=t@t commit -q --allow-empty -m own'
ok "tree with an own commit: never started again" refused_kept
tree_case dirty 'echo x >"$R/work/worktrees/$i/new"'
ok "dirty tree: never started again" refused_kept
tree_case result 'echo "DID A" >"$R/state/workers/A.result"'
ok "card with a result: never started again" '[ ! -e "$R/reused" ] && [ "$(calls A)" = 1 ]'
tree_case trace 'echo x >"$R/state/workers/A.log"'
ok "more than the brief in state/workers: never started again" refused_kept

new_case dup A
answer A 1 'echo "REFUSED A WHY:DUP same work as W0"'
feed 1000
ok "final refusal: one inbox line with card and reason" '[ "$(inbox "FEED A REFUSED.*WHY:DUP same work as W0")" = 1 ]'

flow_case() {
  new_case "$1"
  mkdir -p "$R/state/rules" "$R/state/idle-wait"
  printf '# c\n/srv/shopapp\tstrict\t12\t%s\t\tx y\t\t\n/srv/smpl\tfast\t8\t12\t\t\t\t\n' "$2" >"$R/state/rules/FLOW.tsv"
  [ "$3" = - ] || printf '%s\tW9999-CARD735701\thost-b\n' $((1000000 - $3)) >"$R/state/idle-wait/alarm.last"
  printf 'some avg10=1.00 avg60=%s avg300=1.00 total=1\n' "$4" >"$R/psi"
  [ $# = 5 ] || echo '{"/srv/shopapp": 4, "/srv/smpl": 12}' >"$R/state/idle-wait/builders.json"
  FEED_PSI=$R/psi feed 50
}
shopapp() { awk -F'\t' '$1=="/srv/shopapp"{print $4}' "$R/state/rules/FLOW.tsv"; }
force() { python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["/srv/shopapp"])' "$R/state/idle-wait/builders.json"; }
flow_case fresh 8 600 5.00
ok "4 -> 8 refused while the alarm is fresh, 4 stays in the file" '[ "$(shopapp)" = 4 ] && [ "$(force)" = 4 ]'
ok "one inbox line with both numbers and the reason" '[ "$(inbox "shopapp builders 4 -> 8 REFUSED, 4 stays: W9999-CARD735701 waited while host-b stood idle, 10 min ago")" = 1 ]'
ok "nothing else in FLOW.tsv changes" '[ "$(cat "$R/state/rules/FLOW.tsv")" = "$(printf "# c\n/srv/shopapp\tstrict\t12\t4\t\tx y\t\t\n/srv/smpl\tfast\t8\t12\t\t\t\t")" ]'
flow_case disk 8 - 50.10
ok "4 -> 8 refused while the disk wait of host-main is above 50 %" '[ "$(shopapp)" = 4 ] && [ "$(inbox "REFUSED, 4 stays: the disk wait of host-main is 50 %")" = 1 ]'
flow_case calm 8 1860 50.00
ok "alarm older than 30 min, disk at the limit: 8 goes and is in force" '[ "$(shopapp)" = 8 ] && [ "$(force)" = 8 ] && [ "$(inbox REFUSED)" = 0 ]'
flow_case lower 2 60 90.00
ok "a lower number always goes" '[ "$(shopapp)" = 2 ] && [ "$(force)" = 2 ] && [ "$(inbox REFUSED)" = 0 ]'
flow_case first 8 60 90.00 ""
ok "no number in force yet: the file as it is counts" '[ "$(shopapp)" = 8 ] && [ "$(force)" = 8 ]'

echo "test-feed: $fails failed"
[ "$fails" = 0 ]
