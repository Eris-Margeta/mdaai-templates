#!/bin/bash
# test-autoland-places.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
AUTOLAND=${AUTOLAND_BIN:-$HERE/autoland} DEP=${DEP_BIN:-$HERE/dep-launch}
T=$(mktemp -d "${TMPDIR:-/tmp}/test-autoland-places.XXXXXX")
mkdir -p "$T/res"
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "$T"' EXIT
ok() { echo "PASS $1"; }
bad() { echo "FAIL $1"; }
is() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1: got '$2' want '$3'"; fi; }
export PYTHONDONTWRITEBYTECODE=1 GIT_CONFIG_GLOBAL=$T/gitconfig
git config --file "$T/gitconfig" user.name t
git config --file "$T/gitconfig" user.email t@t

python3 -I - "$HERE" "$T" <<'PY'
import contextlib, io, pathlib, sys
here, t = sys.argv[1:]
sys.path.insert(0, here)
import worker_telemetry as W
W.limits = lambda root: {"lane": {"opus": {"CAP": 3.0}}}
W.total_cap = lambda root: (46, 3)
def text(name, wid, model, counts, brief="# XX (opus) t\n"):
    W.running_by_lane = lambda root: counts
    p = pathlib.Path(t, "brief"); p.write_text(brief)
    b = io.StringIO()
    with contextlib.redirect_stdout(b):
        rc = W.guard(t, wid, model, str(p))
    assert rc == 1, (name, rc, b.getvalue())
    pathlib.Path(t, "txt." + name).write_text(b.getvalue().strip().replace(wid, "XX") + "\n")
text("total", "T1-X", "opus", {"opus": 2, "sonnet": 44})
text("lane", "T1-X", "opus", {"opus": 3})
text("routing", "T1-X", "opus", {"opus": 1}, "# T1-X (opus) t\nTIER sonnet-low\n")
PY
one=$(cat "$T"/txt.* 2>/dev/null | grep -c '^REFUSED XX: ')
is "1 guard gave its three texts" "$one" 3
echo "WAIT overlap src/a.rs held by T9-B (running)" >"$T/txt.overlap"
echo "HELD XX WHY:LOAD host-main is above its limit: load 90. (override LOAD_OK=<reason>)" >"$T/txt.load"

setup() {
  S=$T/$1 R=$T/$1/root P=$T/$1/r1
  mkdir -p "$R"/state/{jobs,main,inbox,workers,out,autoland,ci-local} "$S/plan" "$S/wts"
  : >"$R/state/inbox/inbox.tsv"
  : | tee "$S/launches" "$S/asked" "$S/active" >/dev/null
  git init -q -b main "$P"
  (cd "$P" && echo a >a && git add a && git commit -qm init)
  printf '%s\tmain\n' "$P" >"$S/repos.tsv"
  cat >"$S/worker" <<EOF2
#!/bin/bash
echo "\$1" >>$S/asked
echo "ROUTE-CLI \$1 cli"; echo "PHASE cutgate-launchcheck 812"
no() { sed "s/XX/\$1/g" "$T/txt.\$2"; echo "PHASE guard 2113"; echo "KEEP \$1 worktree/branch not created in this call"; exit 1; }
[ -f $S/full ] && no "\$1" "\$(cat $S/full)"
if [ -f $S/room ]; then
  k=\$(cat $S/room); [ "\$k" -gt 0 ] || no "\$1" total
  echo \$((k - 1)) >$S/room
fi
echo "\$1 \$2" >>$S/launches
echo "mdaai-w-\$1.service" >>$S/active
[ -f $S/plan/\$1 ] && (cd "\$4" && R=$R . $S/plan/\$1)
echo "PHASE lessons 9"; echo "LAUNCHED \$1 pid=1"
EOF2
  cat >"$S/bg" <<EOF2
#!/bin/bash
while :; do case "\$1" in --heavy) shift ;; --alive | --alive-every | --after) shift 2 ;; *) break ;; esac; done
echo "\$1" >>$S/bgasked
[ -f $S/bgfull ] && { echo "WHY:LOAD host-main is above its limit: load 90. Running work goes first"; echo "PHASE guard 3"; exit 75; }
echo "bg \$1" >>$S/launches
echo "mdaai-bg-\$1.service" >>$S/active
echo "LAUNCHED bg \$1 unit=mdaai-bg-\$1"
EOF2
  printf '#!/bin/bash\n[ -f %s/ci.green ] && exit 0\necho "ci red: unit test failed"; exit 1\n' "$S" >"$S/cigate"
  chmod +x "$S"/{worker,bg,cigate}
  export AUTOLAND_ROOT=$R AUTOLAND_INBOX=$R/state/inbox/inbox.tsv AUTOLAND_REPOS=$S/repos.tsv AUTOLAND_BACKFILL=1
  export AUTOLAND_ACTIVE=$S/active AUTOLAND_WORKTREES=$S/wts AUTOLAND_WORKER=$S/worker AUTOLAND_BG=$S/bg AUTOLAND_CIGATE=$S/cigate
  export AUTOLAND_BATCH_WINDOW=0 AUTOLAND_BATCH_TMP=$S/btmp AUTOLAND_WAKE="" AUTOLAND_LANDER=/bin/true AUTOLAND_FIXOUT_BASE=$S/fixout
  export LANDER_ROOT=$R LANDER_REPOS=$S/repos.tsv LANDER_INBOX=$AUTOLAND_INBOX LANDER_LEDGER=/bin/true MDAAI_ROOT=$R CARD_WORKTREE_BASE=$S/nowhere
}
AL() { python3 -I "$AUTOLAND" "$@" >>"$S/al.out" 2>&1; }
card() {
  git -C "$1" worktree add -q -b "card/$2" "$S/wts/$2"
  (cd "$S/wts/$2" && echo x >"f-$2.py" && git add -A && git commit -qm "$2 work")
  printf '# %s (opus)\nWORKTREE: %s\n' "$2" "$S/wts/$2" >"$R/state/workers/$2.brief.md"
  did "$2"
}
did() {
  printf 'DID %s done\n' "$1" >"$R/state/workers/$1.result"
  printf '%s\thelper\t%s\tDID\t-\tx\t-\n' "$(TZ=${TZ:-UTC} date '+%F %T')" "$1" >>"$AUTOLAND_INBOX"
}
verdict() { printf 'printf "%%s: x\\n" "%s" >"$R/state/jobs/%s.review.md"; sed -i "/^mdaai-w-J%s-AJ/d" "%s/active"\n' "$2" "$1" "${1:1}" "$S" >"$S/plan/J${1:1}-AJ1"; }
rec() { python3 -c "import json;d=json.load(open('$R/state/autoland/$1.json'));print($2)" 2>&1 | tail -1; }
back() { python3 -c "import json;p='$R/state/autoland/$1.json';d=json.load(open(p));d['launch_wait']['since']-=$2;json.dump(d,open(p,'w'))"; }
W="d['step'], d.get('end'), bool(d.get('launch_wait')), d['n'].get('judge', 0)"

t2() {
  k=$1
  setup "s2$k"
  card "$P" T9999-A
  echo $k >"$S/full"
  AL
  is "2 $k: the card stays at its step, no counter used" "$(rec T9999-A "$W")" "judge None True 0"
  why=$(sed 's/XX/J9999-A-AJ1/g' "$T/txt.$k")
  is "2 $k: the reason is in the state file" "$(rec T9999-A "d['launch_wait']['why']")" "${why:0:200}"
  AL
  rm "$S/full"
  AL
  is "2 $k: the next pass with room starts it" "$(rec T9999-A "$W") $(cat "$S/launches")" "judge-wait None False 1 J9999-A-AJ1 opus"
  is "2 $k: one line to MAIN, with the reason" "$(grep -c 'EXTLANEWAIT' "$AUTOLAND_INBOX") $(grep EXTLANEWAIT "$AUTOLAND_INBOX" | grep -cF "${why:0:60}")" "1 1"
  grep -qP 'PHASE \S+ \d+(\t|$)' "$AUTOLAND_INBOX" && bad "2 $k: an inbox line ends with PHASE" || ok "2 $k: no inbox line ends with PHASE"
}

t3() {
  setup s3
  card "$P" T9999-A
  echo routing >"$S/full"
  AL
  is "3 routing refusal ends the card at once" "$(rec T9999-A "d['end'], 'launch_wait' in d")" "LAUNCHFAIL False"
  grep -P '\tDIDNT\tWHY:LAUNCHFAIL\t' "$AUTOLAND_INBOX" | grep -q 'J9999-A-AJ1: REFUSED J9999-A-AJ1: TIER sonnet-low but model opus' && ok "3 MAIN reads its REFUSED line" || bad "3 line: $(tail -1 "$AUTOLAND_INBOX")"
  sed 's/XX/T0-Z/' "$T/txt.routing" >"$T/txt.mixed"
  echo "note: WAIT overlap is what cardgate says; REFUSED T0-Z: claude total 9 >= 9 (TOTAL 9" >>"$T/txt.mixed"
  setup s3b
  card "$P" T9999-A
  echo mixed >"$S/full"
  AL
  is "3 capacity words in another line do not make it wait" "$(rec T9999-A "d['end']")" LAUNCHFAIL
}

t4() {
  setup s4
  for c in C B A; do card "$P" "T9999-$c"; done
  echo 0 >"$S/room"
  AL
  is "4 all three wait" "$(for c in A B C; do rec T9999-$c "d['step'], bool(d.get('launch_wait'))"; done | sort -u)" "judge True"
  back T9999-C 300
  back T9999-B 200
  back T9999-A 100
  card "$P" T9999-0NEW
  : >"$S/asked"
  AL
  is "4 a full pass asks the guard for the oldest only" "$(sort "$S/asked" | uniq)" "J9999-C-AJ1"
  for _ in 1 2 3 4; do
    echo 1 >"$S/room"
    AL
  done
  is "4 one place per pass: oldest first, the new card last" "$(cut -d' ' -f1 "$S/launches" | tr '\n' ' ')" "J9999-C-AJ1 J9999-B-AJ1 J9999-A-AJ1 J9999-0NEW-AJ1 "
}

t5() {
  setup s5
  card "$P" T9999-A
  verdict T9999-A BAD
  echo 1 >"$S/room"
  AL
  AL
  is "5 repair without a place: step verdict, fix not counted" "$(rec T9999-A "d['step'], d['n'].get('fix'), d['launch_wait']['wid']")" "verdict 0 T9999-A-AF1"
  echo 1 >"$S/room"
  AL
  is "5 room: the repair starts" "$(rec T9999-A "d['step'], d['n'].get('fix'), 'launch_wait' in d, d['job']")" "fix-wait 1 False T9999-A-AF1"
}

shopapp() {
  K=$S/k/shopapp
  git init -q -b develop "$K"
  (cd "$K" && echo k >k && git add k && git commit -qm init)
  printf '%s\tstaging\n' "$K" >>"$S/repos.tsv"
}
t5b() {
  setup s5b
  shopapp
  card "$K" T9999-K
  AL
  is "5 the check runs" "$(rec T9999-K "d['step']")" ci-wait
  : >"$S/active"
  echo total >"$S/full"
  AL
  is "5 red check, no place: cifix not counted, the red kept" "$(rec T9999-K "d['step'], d['n']['cifix'], 'unit test failed' in d['red_wait']['why']")" "ci-wait 0 True"
  printf '#!/bin/bash\necho "ci-local ran on tree aaa, card tree is bbb"; exit 1\n' >"$S/cigate"
  rm "$S/full"
  AL
  is "5 room: the repair starts for that red, no new check" "$(rec T9999-K "d['step'], d['n']['cifix'], d['n']['ci']") $(grep -c 'unit test failed' "$R/state/workers/T9999-K-ACI1.brief.md")" "fix-wait 1 1 1"
}

t7() {
  setup s7
  card "$P" T9999-A
  echo lane >"$S/full"
  AL
  back T9999-A 50000
  AL
  is "7 over LAUNCH_WAIT_MAX: ended" "$(rec T9999-A "d['end'], 'launch_wait' in d")" "LAUNCHFAIL False"
  grep -P '\tDIDNT\t' "$AUTOLAND_INBOX" | grep -q 'transient refusal for >12h: REFUSED J9999-A-AJ1: opus running 3 >= cap 3' && ok "7 clear line to MAIN" || bad "7 line: $(tail -1 "$AUTOLAND_INBOX")"
}

t8() {
  setup s8
  card "$P" T9999-A
  verdict T9999-A GOOD
  touch "$S/bgfull"
  AL
  AL
  is "8 land unit without room: waits at land" "$(rec T9999-A "d['step'], d.get('land_unit'), d['n'].get('land', 0), d['launch_wait']['why'][:8]")" "land None 0 WHY:LOAD"
  rm "$S/bgfull"
  AL
  is "8 room: the land unit starts" "$(rec T9999-A "d['step'], bool(d.get('land_unit')), 'launch_wait' in d")" "land True False"
}

t8b() {
  setup s8b
  shopapp
  export AUTOLAND_BATCH_WINDOW=60
  aged() { python3 -c "
import json,pathlib
for p in pathlib.Path('$R/state/autoland').glob('T*.json'):
    d=json.loads(p.read_text())
    if d['step']=='ci-queue': d['queued_at']-=1000; p.write_text(json.dumps(d))"; }
  echo total >"$S/full"
  card "$K" T9999-K
  AL
  aged
  touch "$S/bgfull"
  q=$(rec T9999-K "d['queued_at']")
  AL
  is "8 single check without room: its turn in the queue is kept" "$(rec T9999-K "d['step'], d['n']['ci'], d['queued_at'], bool(d.get('launch_wait'))")" "ci-queue 0 $q True"
  card "$K" T9999-L
  for c in K L; do verdict T9999-$c GOOD; done
  AL
  aged
  AL
  AL
  is "8 batch run without room: both wait in their batch, counted once" "$(for c in K L; do rec T9999-$c "d['step'], d['n']['ci'], bool(d.get('launch_wait')), d.get('end')"; done | sort -u)" "ci-batch 1 True None"
  is "8 one batch only" "$(ls "$R"/state/autoland/batch/AB-*.json | wc -l)" 1
  rm "$S/bgfull"
  AL
  is "8 room: the same batch runs" "$(rec T9999-K "d['step'], d['n']['ci'], 'launch_wait' in d") $(grep -c '^bg AB-.*alci' "$S/launches")" "ci-batch 1 False 1"
  : >"$S/active"
  job=$(rec T9999-K "d['job']")
  wt=$(python3 -c "import json,glob;print(json.load(open(glob.glob('$R/state/autoland/batch/AB-*.json')[0]))['runs'][-1]['wt'])")
  printf 'result=green\nid=%s\nhead=%s\ntree=%s\nmode=smoke\n' "$job" "$(git -C "$wt" rev-parse HEAD)" "$(git -C "$wt" rev-parse 'HEAD^{tree}')" | tee "$R/state/ci-local/$job.last" >"$R/state/ci-local/$job.ok"
  touch "$S/ci.green" "$S/bgfull"
  rm "$S/full"
  for _ in 1 2 3; do AL; done
  b="import json,glob;d=json.load(open(glob.glob('$R/state/autoland/batch/AB-*.json')[0]));print(d.get('group_n',0))"
  is "8 group land unit without room: both wait at land, no try counted" "$(for c in K L; do rec T9999-$c "d['step'], bool(d.get('launch_wait')), d.get('land_unit'), d.get('end')"; done | sort -u) $(python3 -c "$b")" "land True None None 0"
  rm "$S/bgfull"
  AL
  is "8 room: one group unit for both" "$(for c in K L; do rec T9999-$c "'launch_wait' in d, d.get('land_unit')"; done | sort -u | sed 's/AB-.*-g1-1/G/')" "False land-G"
}

t9() {
  D=$T/dep
  mkdir -p "$D"/state/{workers,out,rules,inbox} "$D/wt"
  printf 'TOTAL CAP=20 RESERVE=2\nLANE opus WALL=90 TOKENS=1 CAP=9\n' >"$D/state/rules/WORKER-LIMITS"
  mkdir -p "$D/state/cards"
  printf 'id\tstate\nW1-A1\tLANDED\n' >"$D/state/cards/LEDGER.tsv"
  for c in D1 D2; do printf '# %s (opus, v1) t\nHOLD: dependency wait (x): W1-A1 not landed; MAIN launches when they land\nROLE: worker\nREPO: /tmp/repo\n' $c >"$D/state/workers/$c.brief.md"; done
  mkdir -p "$D/wt/D1" "$D/wt/D2"
  printf '#!/bin/bash\necho "$1" >>%s/asked\nk=$(cat %s/kind)\n[ $k = none ] && { echo "LAUNCHED $1"; exit 0; }\nsed "s/XX/$1/g" %s/txt.$k; echo "PHASE guard 7"; exit 1\n' "$D" "$D" "$T" >"$D/worker"
  chmod +x "$D/worker"
  DL() { MDAAI_ROOT=$D DEP_RUNNING="" CARD_WORKTREE_BASE=$D/wt DEP_CLAUDE_WORKER=$D/worker python3 -I "$DEP" >>"$D/out" 2>&1; }
  echo total >"$D/kind"
  DL
  DL
  DL
  is "9 dep-launch: full total asks once per tick" "$(tr '\n' ' ' <"$D/asked" 2>/dev/null)" "D1 D1 D1 "
  is "9 a wait is not counted as a refusal" "$(grep -c 'WHY:DEP-REFUSED' "$D/state/inbox/inbox.tsv" 2>/dev/null)$(cat "$D/state/out/dep-launch.refusals" 2>/dev/null)" ""
  printf 'D1\t%d\tx\nD2\t%d\tx\n' "$(($(date +%s) - 100))" "$(($(date +%s) - 50000))" >"$D/state/out/dep-launch.waits"
  echo none >"$D/kind"
  : >"$D/asked"
  DL
  is "9 room: the longest wait goes first" "$(tr '\n' ' ' <"$D/asked")" "D2 D1 "
}

run() { ("$@" && echo END) >"$T/res/$(echo "$*" | tr ' ' .)" 2>&1 & }
for k in total lane overlap load; do run t2 $k; done
for k in t3 t4 t5 t5b t7 t8 t8b t9; do run $k; done
wait
for f in "$T"/res/*; do
  grep -v '^END$' "$f"
  tail -n1 "$f" | grep -qx END || echo "FAIL section ${f##*/} did not reach its end"
done | tee "$T/all"
n=$(($(grep -cE '^(PASS|FAIL) ' "$T/all") + 1))
fail=$(grep -c '^FAIL ' "$T/all")
[ "$one" = 3 ] || fail=$((fail + 1))
echo "tests=$n fail=$fail"
[ "$fail" = 0 ] && [ "$(ls "$T/res" | wc -l)" = 12 ]
