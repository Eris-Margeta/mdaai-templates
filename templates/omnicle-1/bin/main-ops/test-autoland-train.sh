#!/bin/bash
# test-autoland-train.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
AUTOLAND=${AUTOLAND_BIN:-$HERE/autoland}
T=$(mktemp -d "${TMPDIR:-/tmp}/test-autoland-train.XXXXXX")
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT
fail=0 n=0
ok() {
  n=$((n + 1))
  echo "PASS $1"
}
bad() {
  n=$((n + 1))
  fail=1
  echo "FAIL $1"
}
is() {
  if [ "$2" = "$3" ]; then ok "$1"; else bad "$1: got '$2' want '$3'"; fi
}
has() {
  if grep -qE -- "$3" <<<"$2"; then ok "$1"; else bad "$1: no '$3' in '${2:0:300}'"; fi
}
unset LAND_RULES_OK LAND_SCOPE_OK CI_LOCAL_SKIP LAND_GROUP LANDER_LOCK_FD LAND_SNAPSHOT_ROOT AUTOLAND_DIRTY_ALARM 2>/dev/null
export PYTHONDONTWRITEBYTECODE=1 CARDGATE_TREECACHE=0 CARDGATE_PLACE=0 GIT_CONFIG_GLOBAL=$T/gitconfig TMPDIR=$T/tmp
mkdir -p "$T/tmp"
git config --file "$T/gitconfig" user.name t
git config --file "$T/gitconfig" user.email t@t

flow() { printf '# repo\troad\tQ\tbuilders\tgroup\tcheck\tjudge\tdaily\n%s\tfast\t6\t6\t\t%s\t\t\n' "$K" "$1" >"$R/state/rules/FLOW.tsv"; }
setup() {
  S=$T/$1 R=$T/$1/root K=$T/$1/k/trainrepo
  mkdir -p "$R"/state/{jobs,main,inbox,workers,out,ci-local,cards,rules} "$S/plan" "$S/wts" "$S/scratch"
  : >"$R/state/inbox/inbox.tsv"
  : | tee "$S/launches" "$S/active" "$S/ci.calls" "$S/testruns" "$S/wake" "$S/doors" "$S/al.out" "$S/bg.out" >/dev/null
  git init -q -b main "$K"
  (cd "$K" && printf '1\n2\n3\n4\n5\n6\n7\n8\n9\n' >shared && mkdir -p state/main && echo a >state/main/NOW && git add . && git commit -qm init)
  printf '%s\tmain\n' "$K" >"$S/repos.tsv"
  flow tests
  printf '#!/bin/bash\necho "$1 $2" >>%s/launches\n[ -f %s/plan/$1 ] && (cd "$4" && R=%s . %s/plan/$1)\necho "LAUNCHED $1 pid=1"\n' "$S" "$S" "$R" "$S" >"$S/worker"
  cat >"$S/bg" <<EOS
#!/bin/bash
while :; do case "\$1" in --heavy) shift ;; --alive | --alive-every | --after) shift 2 ;; *) break ;; esac; done
id=\$1; shift; [ "\${1:-}" = -- ] && shift
echo "bg \$id" >>$S/launches
case "\$id" in AB-*) [ -f $S/bgplan ] && . $S/bgplan ;; esac
echo "LAUNCHED mdaai-bg-\$id.service"
"\$@" >$R/state/out/bg-\$id.log 2>&1
echo "== \$id rc=\$?" >>$S/bg.out
cat $R/state/out/bg-\$id.log >>$S/bg.out
exit 0
EOS
  printf '#!/bin/bash\necho "$*" >>%s/ci.calls\nexit 1\n' "$S" >"$S/cilocal"
  printf '#!/bin/bash\necho "$1 $2 $4 $5 prio=${CI_LOCAL_PRIO:-} al=${AUTOLAND_ROOT:-}" >>%s/doors\n[ -e %s/nothreads ] && echo "no threads" && exit 75\necho "yes $5 -"\n' "$S" "$S" >"$S/door"
  printf '#!/bin/bash\necho "$*" >>%s/wake\n' "$S" >"$S/wakestub"
  printf '#!/bin/bash\nexit 0\n' >"$S/stop"
  chmod +x "$S"/{stop,worker,bg,cilocal,door,wakestub}
  export AUTOLAND_ROOT=$R AUTOLAND_REPOS=$S/repos.tsv AUTOLAND_ACTIVE=$S/active AUTOLAND_WORKTREES=$S/wts AUTOLAND_BACKFILL=1
  export AUTOLAND_WORKER=$S/worker AUTOLAND_BG=$S/bg AUTOLAND_CILOCAL=$S/cilocal AUTOLAND_STOP=$S/stop AUTOLAND_LAND_POLL=0.1
  export AUTOLAND_LANDER="python3 -I $HERE/lander" AUTOLAND_SCRATCH_ROOT=$S/scratch AUTOLAND_DOOR=$S/door
  export AUTOLAND_BATCH_WINDOW=60 AUTOLAND_BATCH_TMP=$S/btmp AUTOLAND_WAKE="$S/wakestub {secs} {at}"
  export LANDER_ROOT=$R LANDER_REPOS=$S/repos.tsv LANDER_LAND=$HERE/land-card.sh LANDER_INBOX=$R/state/inbox/inbox.tsv
  export MDAAI_ROOT=$R CARD_WORKTREE_BASE=$S/nowhere CARDGATE_OWNCHECK_SETUP=$S/setup.tsv CARDGATE_OWNCHECK_LINKS=$S/links
}
AL() { python3 -I "$AUTOLAND" "$@"; }
card() {
  local t=${3:-true}
  git -C "$K" worktree add -q -b "card/$1" "$S/wts/$1" main
  (cd "$S/wts/$1" && eval "$2" && git add -A && git commit -qm "$1 work")
  printf '# %s\nWORKTREE: %s\n' "$1" "$S/wts/$1" >"$R/state/workers/$1.brief.md"
  [ "$t" = - ] || printf 'TEST: cd %s && echo "%s $PWD" >>%s/testruns && %s\n' "$S/wts/$1" "$1" "$S" "$t" >>"$R/state/workers/$1.brief.md"
  printf 'DID %s done\n' "$1" >"$R/state/workers/$1.result"
  printf '%s\thelper\t%s\tDID\t-\tx\t-\n' "$(TZ=${TZ:-UTC} date '+%F %T')" "$1" >>"$R/state/inbox/inbox.tsv"
  printf 'printf "%%s\\n" "GOOD: x" >"$R/state/jobs/%s.review.md"\n' "$1" | tee "$S/plan/J${1:1}-AJ1" "$S/plan/J${1:1}-AJ2" >/dev/null
}
three() {
  card T1-C1 "echo a >a.txt"
  card T1-C2 "echo b >b.txt" "${1:-true}"
  card T1-C3 "echo c >c.txt"
}
passes() { for _ in $(seq "$1"); do AL >>"$S/al.out" 2>&1; done; }
queued() {
  echo x >>"$K/shared"
  passes 1
  git -C "$K" checkout -q shared
}
steps() { for _ in $(seq "$1"); do AL --card T1-C1 >>"$S/al.out" 2>&1; done; }
st() { python3 -c "import json;d=json.load(open('$R/state/autoland/$1.json'));print(d.get('end') or d['step'])"; }
path() { python3 -c "import json;print('>'.join(json.load(open('$R/state/autoland/$1.json'))['path']))"; }
ends() {
  local o="" c
  for c in "$@"; do o="$o$(st "$c") "; done
  echo "${o% }"
}
runs() { grep -c '^bg AB-' "$S/launches"; }
fixes() { grep -cE -- '-A(F|C|CI)[0-9]' "$S/launches"; }
merges() { git -C "$K" rev-list --first-parent --merges --count main; }
tree() { git -C "$K" rev-parse 'main^{tree}'; }
greens() { cat "$R"/state/ci-local/AB-*.ok 2>/dev/null | sed -n 's/^tree=//p'; }
inboxed() { cat "$R/state/inbox/inbox.tsv"; }
dump() { [ $fail = 0 ] || {
  echo "--- $S"
  tail -30 "$S/al.out"
  tail -40 "$S/bg.out"
}; }

s1() {
  setup s1
  card T1-C1 "echo a >a.txt"
  card T1-C2 "echo b >b.txt"
  card T1-C3 "echo c >c.txt" -
  passes 1
  is "1 the train leaves at once, no window" "$(runs)" 1
  has "1 the judge reads beside the check" "$(path T1-C1)" judge-beside
  has "1 its brief says what the train runs" "$(cat "$R/state/workers/J1-C1-AJ1.brief.md")" "runs in: the train, part of this card"
  passes 5
  is "1 all three land" "$(ends T1-C1 T1-C2 T1-C3)" "LANDED LANDED LANDED"
  is "1 one check run for three cards" "$(runs)" 1
  is "1 the base holds the tested tree" "$(tree)" "$(greens)"
  is "1 one merge per card" "$(merges)" 3
  is "1 each TEST line ran once, in the batch folder" "$(cut -d' ' -f1 "$S/testruns" | sort | tr '\n' ' ')$(grep -c "$S/btmp" "$S/testruns")" "T1-C1 T1-C2 2"
  is "1 every part went through the door with the mark" "$(grep -c '^ask host-main --threads 4 prio=1 al=$' "$S/doors")" 3
  is "1 ci-local is never called" "$(wc -l <"$S/ci.calls")" 0
  is "1 logs and results are kept" "$(ls "$R"/state/out/train/AB-*/*/results.json | wc -l)" 1
  is "1 folders and branches are gone" "$(git -C "$K" worktree list | wc -l) $(git -C "$K" branch --list 'card/*' 'batch/*' | wc -l) $(ls "$S/btmp" | wc -l)" "1 0 0"
  card T1-D1 "echo d >d.txt"
  passes 6
  is "1 one card alone rides too" "$(st T1-D1) $(runs) $(tree)" "LANDED 2 $(greens | tail -1)"
  dump
}

s2() {
  setup s2
  card T1-C1 "echo a >a.txt"
  card T1-C2 "echo 'echo broken; exit 1' >test-c2.sh" "bash test-c2.sh"
  card T1-C3 "echo c >c.txt"
  echo "echo mdaai-w-T1-C2-ACI1.service >>$S/active" >"$S/plan/T1-C2-ACI1"
  passes 8
  is "2 the others land, the guilty card has its fix round" "$(ends T1-C1 T1-C2 T1-C3)" "LANDED fix-wait LANDED"
  is "2 one more run" "$(runs)" 2
  has "2 the red run names the card" "$(inboxed)" "BATCH-RED AB-.*named T1-C2; failed T1-C2"
  has "2 the fix round reads the failed line" "$(cat "$R/state/workers/T1-C2-ACI1.brief.md")" "TEST of T1-C2 failed at: bash test-c2.sh"
  is "2 the base holds the tested tree" "$(tree)" "$(greens)"
  is "2 no other fix round" "$(fixes)" 1
  dump
}

quiet() {
  queued
  steps 3
  is "$1: no merge, no green record of a disturbed run, no fix round" "$(runs) $(merges) $(greens | wc -l) $(fixes)" "${3:-2 0 0 0}"
  has "$1: it is said" "$(inboxed)" "TRAIN-DISTURBED AB-.*$2"
}
s3() {
  setup s3a
  three
  touch "$S/nothreads"
  quiet "3 no threads" "did not start .rc=75"
  passes 5
  has "3 the second time: its judge, then alone" "$(path T1-C1)" "train-left.*land-unit"
  is "3 alone they land, each with its own tests" "$(ends T1-C1 T1-C2 T1-C3) $(runs) $(wc -l <"$S/ci.calls")" "LANDED LANDED LANDED 2 0"

  setup s3b
  three 'kill -9 $PPID'
  quiet "3 a part is killed" "T1-C2: it ended without a result" "3 0 1 0"
  passes 1
  is "3 only its card goes alone, the others ride on" "$(python3 - "$R" <<'PY'
import json, sys
print([json.load(open(sys.argv[1] + "/state/autoland/T1-C%d.json" % i)).get("nobatch", False) for i in (1, 2, 3)])
PY
  )" "[False, True, False]"
  passes 6
  is "3 the others land after one run" "$(st T1-C1) $(st T1-C3) $(runs)" "LANDED LANDED 3"

  setup s3c
  three
  printf 'trainrepo\tfalse\tx\n' >"$S/setup.tsv"
  quiet "3 no setup" "owncheck setup failed"

  setup s3d
  three "no-such-tool-xyz"
  quiet "3 a missing tool" "rc=127" "3 0 1 0"

  setup s3e
  local all="for i in {1..600}; do [ \$((\$(wc -l <$S/testruns) % 3)) = 0 ] && break; sleep 0.1; done"
  card T1-C1 "echo a >a.txt" "for i in {1..600}; do git diff --quiet || break; sleep 0.1; done"
  card T1-C2 "echo b >b.txt" "$all; echo x >>shared"
  card T1-C3 "echo c >c.txt" "for i in {1..600}; do git diff --quiet || break; sleep 0.1; done"
  quiet "3 a part changes a tracked file" "tracked files changed during the check: shared"

  setup s3f
  three
  echo 'echo "LAUNCHED mdaai-bg-$id.service"; exit 0' >"$S/bgplan"
  quiet "3 the unit dies" "ended without a result"

  setup s3g
  three
  queued
  steps 1
  sed -i 's/^tree=.*/tree=0000/' "$R"/state/ci-local/AB-*.last
  steps 1
  is "3 a green result of another tree lands nothing" "$(merges) $(runs)" "0 2"
  has "3 and is said" "$(inboxed)" "TRAIN-DISTURBED AB-.*another tree"
  dump
}

s4() {
  setup s4
  card T1-C1 "sed -i 's/^1\$/one/' shared"
  card T1-C2 "sed -i 's/^1\$/two/' shared"
  card T1-C3 "echo c >c.txt"
  echo "echo mdaai-w-T1-C2-AC1.service >>$S/active" >"$S/plan/T1-C2-AC1"
  passes 6
  is "4 the others land with one run" "$(st T1-C1) $(st T1-C3) $(runs)" "LANDED LANDED 1"
  has "4 the card is left out by name" "$(inboxed)" "BATCH-CONFLICT T1-C2: merge conflicts with T1-C1"
  is "4 it has not landed" "$(st T1-C2)" fix-wait
  dump
}

s5() {
  local what
  for what in empty norow row lines bytes missing; do
    setup "s5$what"
    case $what in
    empty) flow "" ;;
    norow) echo "# nothing" >"$R/state/rules/FLOW.tsv" ;;
    row) printf '%s\tfast\tsix\t6\t\ttests\t\t\n' "$K" >"$R/state/rules/FLOW.tsv" ;;
    lines) echo "<<<<<<< HEAD" >>"$R/state/rules/FLOW.tsv" ;;
    bytes) printf '\xff\xfe' >>"$R/state/rules/FLOW.tsv" ;;
    missing) rm "$R/state/rules/FLOW.tsv" ;;
    esac
    card T1-C1 "echo a >a.txt"
    passes 1
    case $what in
    empty | norow) is "5 $what: nothing to say" "$(grep -c '^FLOW no train' "$S/al.out")" 0 ;;
    *) is "5 $what: one printed line" "$(grep -c '^FLOW no train' "$S/al.out")" 1 ;;
    esac
    passes 5
    is "5 $what: judged and landed alone, no train, no ci-local" "$(st T1-C1) $(runs) $(wc -l <"$S/ci.calls")" "LANDED 0 0"
  done
  setup s5way
  three
  echo x >>"$K/shared"
  passes 1
  is "5 waiting for the train" "$(ends T1-C1 T1-C2 T1-C3)" "ci-queue ci-queue ci-queue"
  git -C "$K" checkout -q shared
  flow ""
  passes 9
  is "5 the cell is emptied: the waiting cards land as before" "$(ends T1-C1 T1-C2 T1-C3) $(runs)" "LANDED LANDED LANDED 0"
  dump
}

s6() {
  setup s6
  three
  echo x >>"$K/shared"
  passes 2
  is "6 dirty base: no run, no alarm yet" "$(runs) $(inboxed | grep -c BASEDIRTY)" "0 0"
  has "6 the reason is printed" "$(cat "$S/al.out")" "TRAIN-WAIT .*the base is dirty: shared"
  python3 - "$R/state/autoland/batch/waits" <<'PY'
import json, sys
d = json.load(open(sys.argv[1]))
for w in d.values():
    w["since"] -= 901
json.dump(d, open(sys.argv[1], "w"))
PY
  passes 3
  is "6 one ALARM after 15 min" "$(inboxed | grep -c 'ALARM.*WHY:BASEDIRTY') $(runs)" "1 0"
  git -C "$K" checkout -q shared
  passes 1
  echo x >>"$K/shared"
  passes 3
  is "6 a green train does not land on a dirty base" "$(merges) $(runs)" "0 1"
  git -C "$K" checkout -q shared
  passes 4
  is "6 clean: they land, no second run" "$(ends T1-C1 T1-C2 T1-C3) $(runs)" "LANDED LANDED LANDED 1"
  dump
}

s7() {
  setup s7
  local d=$R/state/out/train old='15 days ago'
  mkdir -p "$d"/{AB-old,AB-new,AB-open,AB-active}/j "$R/state/out/other" "$S/outside" "$R/state/autoland/batch"
  for x in "$d"/AB-*/j "$R/state/out/other" "$S/outside"; do echo l >"$x/log"; done
  echo '{"id": "AB-open", "repo": "/x", "phase": "full", "cards": [], "runs": [], "infra": 0}' >"$R/state/autoland/batch/AB-open.json"
  echo f >"$d/file"
  ln -s "$S/outside" "$d/AB-link"
  find "$d" "$R/state/out/other" "$S/outside" ! -path '*/AB-new*' -exec touch -h -d "$old" {} +
  touch "$d/AB-active/j/log"
  touch -d '13 days ago' "$d/AB-new/j/log" "$d/AB-new/j" "$d/AB-new"
  passes 1
  is "7 only the old folder of no open batch goes" "$(ls "$d" | tr '\n' ' ')" "AB-active AB-link AB-new AB-open file "
  is "7 nothing outside is touched" "$(cat "$R/state/out/other/log" "$S/outside/log" | tr '\n' ' ')" "l l "
  dump
}

s8() {
  setup s8
  three
  passes 1
  (cd "$K" && echo moved >m.txt && git add m.txt && git commit -qm moved)
  local first
  first=$(greens)
  passes 7
  is "8 they land after a run of the new tree" "$(ends T1-C1 T1-C2 T1-C3) $(runs)" "LANDED LANDED LANDED 2"
  is "8 the base is a tree that ran green, not the first one" "$(greens | grep -c "^$(tree)$") $([ "$first" = "$(tree)" ] && echo same || echo other)" "1 other"
  dump
}

s9() {
  setup s9
  export LAND_SNAPSHOT_ROOT=$K
  three
  echo b >"$K/state/main/NOW"
  echo x >>"$K/shared"
  echo mine >"$K/c.txt"
  passes 1
  is "9 state files are committed before the cut" "$(git -C "$K" log -1 --format=%s) $(runs)" "state snapshot (pre-land train) 1"
  echo c >"$K/state/main/NOW"
  passes 5
  is "9 the others land with one run, no snapshot between" "$(st T1-C1) $(st T1-C2) $(st T1-C3) $(runs) $(git -C "$K" log --first-parent --reverse --format=%s | sed -n 's/^state snapshot.*/S/p; s/^Merge.*/M/p' | tr -d '\n')" "LANDED LANDED ci-queue 1 SMMS"
  is "9 the base holds the tested tree" "$(git -C "$K" rev-parse 'main~0^{tree}' main~1^{tree} | grep -c "$(greens)")" 1
  has "9 the held card is named by its file" "$(cat "$S/al.out")" "the base is dirty: c.txt"
  rm "$K/c.txt"
  passes 6
  is "9 it rides when the file is gone" "$(st T1-C3)" LANDED
  unset LAND_SNAPSHOT_ROOT
  dump
}

s10() {
  setup s10
  (cd "$K" && printf 'for f in src/*; do grep -q BOOM $f && { echo "$f:3:1: error: BOOM"; exit 1; }; done; echo run >>%s/testruns\n' "$S" >all.sh && mkdir src && echo z >src/z.zig && git add . && git commit -qm all)
  flow "bash all.sh"
  card T1-C1 "echo a >src/a.zig"
  card T1-C2 "echo BOOM >src/b.zig"
  card T1-C3 "echo c >src/c.zig"
  echo "echo mdaai-w-T1-C2-ACI1.service >>$S/active" >"$S/plan/T1-C2-ACI1"
  passes 8
  is "10 the command runs once per run, not per card" "$(runs) $(wc -l <"$S/doors") $(wc -l <"$S/testruns")" "2 2 1"
  is "10 the error line names the card" "$(ends T1-C1 T1-C2 T1-C3) $(fixes)" "LANDED fix-wait LANDED 1"
  dump
}

s11() {
  setup s11a
  three
  echo 'echo "WHY:LOAD host-main is above its limit: load 90. Running work goes first"; exit 75' >"$S/bgplan"
  queued
  steps 3
  is "11 no place: nothing lands, nobody is guilty" "$(merges) $(fixes) $(greens | wc -l)" "0 0 0"
  rm "$S/bgplan"
  passes 7
  is "11 with a place they land" "$(ends T1-C1 T1-C2 T1-C3)" "LANDED LANDED LANDED"
  setup s11b
  three
  echo 'echo "bg: broken"; exit 1' >"$S/bgplan"
  queued
  steps 2
  is "11 a unit that cannot start: nothing lands, no card is ended" "$(merges) $(fixes) $(ends T1-C1 T1-C2 T1-C3 | grep -c FAIL)" "0 0 0"
  passes 8
  is "11 they land alone in the end" "$(ends T1-C1 T1-C2 T1-C3)" "LANDED LANDED LANDED"
  dump
}

s12() {
  setup s12
  three
  echo 'printf "BAD: x\n" >"$R/state/jobs/T1-C2.review.md"' >"$S/plan/J1-C2-AJ1"
  echo "echo mdaai-w-T1-C2-AF1.service >>$S/active" >"$S/plan/T1-C2-AF1"
  passes 8
  is "12 BAD stays out, the others land after a run without it" "$(ends T1-C1 T1-C2 T1-C3) $(runs)" "LANDED fix-wait LANDED 2"
  is "12 the base holds a tree that ran green" "$(greens | grep -c "^$(tree)$")" 1
  dump
}

realdoor() {
  setup "$1"
  mkdir -m 700 "$S/fair"
  export AUTOLAND_DOOR=$HERE/fair-yield FAIR_STATE=$S/fair FAIR_USE=$S/fair/use.tsv SHOPAPP_YIELD_POLL=0.2
  export PLACE_FAKE_LOCAL="load_pct=10 io_psi=1 mem_gb=60 disk_gb=60 cpu_psi=1"
  unset FAIR_GRANT CI_LOCAL_PRIO MDAAI_WORKER_ID AUTOLAND_TRAIN_WAIT
  export PLACE_RULES=$S/machines.md
  printf '%s\n' "THREADS host-main 28" "CLASS-THREADS default 4" "LIMIT host-main load_pct 150" "LIMIT host-main cpu_psi 20" >"$PLACE_RULES"
  cat >"$S/look" <<EOS
#!/bin/bash
python3 -c 'import json,sys;r=json.load(open(sys.argv[1]));print(r["host"],r["threads"],r["prio"])' "$S/fair/\${FAIR_GRANT:-none}" >>$S/seen 2>&1
EOS
  chmod +x "$S/look"
}
s13() {
  local me=$BASHPID
  realdoor s13a
  three "$S/look"
  passes 6
  is "13 tests: the part holds threads at the real door" "$(cat "$S/seen")" "host-main 4 True"
  is "13 tests: they land" "$(ends T1-C1 T1-C2 T1-C3) $(runs)" "LANDED LANDED LANDED 1"

  realdoor s13b
  flow "$S/look"
  three
  passes 6
  is "13 a command holds threads at the real door" "$(cat "$S/seen")" "host-main 4 True"
  is "13 a command: they land" "$(ends T1-C1 T1-C2 T1-C3) $(runs)" "LANDED LANDED LANDED 1"
  is "13 the threads are given back" "$("$HERE/fair-yield" ask host-main all --threads 28 --pid "$me" | cut -d' ' -f1)" yes

  realdoor s13c
  export AUTOLAND_TRAIN_WAIT=1
  is "13 another job has the whole budget" "$("$HERE/fair-yield" ask host-main all --threads 28 --pid "$me" | cut -d' ' -f1)" yes
  three "$S/look"
  quiet "13 full budget" "did not start .rc=75"
  is "13 full budget: no part ran" "$(wc -l <"$S/testruns") $(ls "$R"/state/out/train/AB-*/*/*.start 2>/dev/null | wc -l) $(ls "$S/seen" 2>/dev/null)" "0 0 "

  realdoor s13d
  "$HERE/fair-yield" ask host-main most --threads 24 --pid "$me" >/dev/null
  local c
  for c in 1 2 3; do
    card "T1-C$c" "echo $c >$c.txt" "for i in {1..300}; do [ \$(ls $S/fair | grep -c '^w-[0-9]*\$') = 2 ] && break; sleep 0.1; done; echo x >>shared"
  done
  queued
  steps 1
  is "13 one part ran, the two that waited did not start" "$(wc -l <"$S/testruns")" 1
  is "13 only the one that ran is the suspect" "$(python3 -c "
import glob, json
print(*[sum(r['suspect'] for r in json.load(open(f))['results']) for f in glob.glob('$R/state/out/train/AB-*/*/results.json')])")" 1
  dump
}

[ $# -gt 0 ] || set -- 1 2 3 4 5 6 7 8 9 10 11 12 13
for i in "$@"; do
  while [ "$(jobs -rp | wc -l)" -ge "${GROUP_TEST_JOBS:-4}" ]; do wait -n; done
  (
    trap - EXIT
    "s$i"
    echo "$n $fail" >"$T/rc.$i"
  ) >"$T/out.$i" 2>&1 &
done
wait
for i in "$@"; do
  cat "$T/out.$i"
  read -r a b <"$T/rc.$i" 2>/dev/null || {
    a=1 b=1
    echo "FAIL scenario $i did not finish"
  }
  n=$((n + a))
  [ "$b" = 0 ] || fail=1
done
echo "test-autoland-train: $n checks, $([ $fail = 0 ] && echo all passed || echo FAILURES)"
exit $fail
