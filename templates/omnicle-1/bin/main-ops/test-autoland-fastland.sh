#!/bin/bash
# test-autoland-fastland.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
AUTOLAND=${AUTOLAND_BIN:-$HERE/autoland}
T=$(mktemp -d "${TMPDIR:-/tmp}/test-autoland-fastland.XXXXXX")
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

flow() {
  printf '# repo\troad\tQ\tbuilders\tgroup\tcheck\tjudge\tdaily\n%s\t%s\t6\t6\t\ttests\t%s\t\n' "$K" "${2:-fast}" "$1" >"$R/state/rules/FLOW.tsv"
}
setup() {
  S=$T/$1 R=$T/$1/root K=$T/$1/k/trainrepo
  mkdir -p "$R"/state/{jobs,main,inbox,workers,out,ci-local,cards,rules} "$S/plan" "$S/wts" "$S/scratch"
  : >"$R/state/inbox/inbox.tsv"
  : | tee "$S/launches" "$S/active" "$S/ci.calls" "$S/testruns" "$S/wake" "$S/doors" "$S/al.out" "$S/bg.out" >/dev/null
  git init -q -b main "$K"
  (cd "$K" && printf '1\n2\n3\n4\n5\n6\n7\n8\n9\n' >shared && mkdir -p state/main && echo a >state/main/NOW && git add . && git commit -qm init)
  printf '%s\tmain\n' "$K" >"$S/repos.tsv"
  flow after
  printf 'opus\t**/*payment*\n' >"$R/state/rules/JUDGE-TIERS.tsv"
  printf 'nosuchrepo\t*.tsx\n' >"$R/state/rules/UI-FILES.tsv"
  printf '*\tstrict/**\n' >"$R/state/rules/FLOW-STRICT-PATHS"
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

judges() { grep -cE '^J[0-9A-Z-]+-AJ[0-9]+ ' "$S/launches"; }
review() { head -1 "$R/state/jobs/$1.review.md" 2>/dev/null; }
rec() {
  python3 - "$R/state/autoland/after" "$K" <<'PY'
import glob, json, subprocess, sys
g = lambda *a: subprocess.run(["git", "-C", sys.argv[2], *a], capture_output=True, text=True).stdout.strip()
for f in sorted(glob.glob(sys.argv[1] + "/*.json")):
    d = json.load(open(f))
    for c in d["cards"]:
        ok = (g("rev-parse", c["merge"] + "^2") == c["tip"] == g("rev-parse", "refs/autoland/kept/" + c["id"])
              and f.endswith("/%s.json" % c["train"]) and d["train"] == c["train"])
        print(c["id"], c["lines"], "ok" if ok else "WRONG", end="; ")
PY
}
busy() {
  echo "echo mdaai-w-J${1:1}-AJ1.service >>$S/active" >"$S/plan/J${1:1}-AJ1"
}
verdict() {
  echo "$2: read" >"$R/state/jobs/$1.review.md"
  sed -i "/J${1:1}-AJ1/d" "$S/active"
}
landing() {
  setup "$1"
  three
  echo 'case $id in land-*) echo "WHY:LOAD host-main is above its limit"; exit 75 ;; esac' >"$S/bgplan"
  sed -i 's/^case "$id" in AB-\*)/case "$id" in AB-* | land-*)/' "$S/bg"
  local c
  for c in 1 2 3; do busy T1-C$c; done
  passes 2
  is "$1 they stand at the landing with the honest text" "$(ends T1-C1 T1-C2 T1-C3) $(review T1-C1) $(judges) $(merges)" "land land land GOOD road:fast 0 0"
}

s1() {
  setup s1
  local t b
  three
  printf 'line\nline\n' >>"$S/wts/T1-C1/a.txt"
  git -C "$S/wts/T1-C1" commit -qam more
  t=$(git -C "$K" rev-parse card/T1-C1)
  passes 6
  b=$(cd "$R/state/out/train" && echo AB-*)
  is "1 all three land" "$(ends T1-C1 T1-C2 T1-C3)" "LANDED LANDED LANDED"
  is "1 by one check run, no judge was started" "$(runs) $(judges) $(merges)" "1 0 3"
  is "1 the base holds the tested tree" "$(tree)" "$(greens)"
  has "1 the text is honest" "$(cat "$R/state/jobs/T1-C1.review.md")" "No judge has read this card yet"
  is "1 it names train, run, tree and tip" "$(sed -nE 's/^(train|run|tree|tip): //p' "$R/state/jobs/T1-C1.review.md" | tr '\n' ' ')" "$b $b-alci1 $(tree) $t "
  is "1 one record, one entry per card" "$(ls "$R/state/autoland/after") $(rec)" "$b.json T1-C1 3 ok; T1-C2 1 ok; T1-C3 1 ok; "
  is "1 the branches are gone, the kept tip stands" "$(git -C "$K" branch --list 'card/*' | wc -l) $(git -C "$K" rev-parse refs/autoland/kept/T1-C1)" "0 $t"
  dump
}

s2() {
  setup s2
  three
  mkdir -p "$S/wts/T1-C2/strict"
  echo x >"$S/wts/T1-C2/strict/x"
  git -C "$S/wts/T1-C2" add -A
  git -C "$S/wts/T1-C2" commit -qm strict
  busy T1-C2
  passes 8
  is "2 the fast ones land, the strict one waits for its judge" "$(ends T1-C1 T1-C2 T1-C3) $(merges)" "LANDED judge-wait LANDED 2"
  has "2 its judge was started beside the check" "$(path T1-C2)" judge-beside
  is "2 only its judge; the others had a run of their own tree" "$(judges) $(runs)" "1 2"
  is "2 the base holds a tested tree" "$(greens | grep -c "$(tree)")" 1
  is "2 the strict card is not in the base" "$(git -C "$K" ls-tree --name-only main strict b.txt | wc -l)" 0
  verdict T1-C2 GOOD
  passes 6
  is "2 with GOOD it lands, on a tree that ran green" "$(st T1-C2) $(merges) $(greens | grep -c "$(tree)")" "LANDED 3 1"
  is "2 the record holds the fast ones only" "$(rec)" "T1-C1 1 ok; T1-C3 1 ok; "
  dump
}

s3() {
  landing s3tip
  echo more >"$S/wts/T1-C1/more"
  git -C "$S/wts/T1-C1" add -A
  git -C "$S/wts/T1-C1" commit -qm more
  rm "$S/bgplan"
  passes 6
  is "3 a new tip: a real judge, not merged; the others land" "$(ends T1-C1 T1-C2 T1-C3) $(judges) $(git -C "$K" ls-tree --name-only main a.txt | wc -l)" "judge-wait LANDED LANDED 1 0"
  is "3 the honest text is moved aside" "$(review T1-C1)$(cat "$R"/state/jobs/T1-C1.review-fast-*.md | grep -c road:fast)" 1
  verdict T1-C1 GOOD
  passes 6
  is "3 it lands with the judge's GOOD, no record" "$(st T1-C1) $(review T1-C1) $(rec)" "LANDED GOOD: read T1-C2 1 ok; T1-C3 1 ok; "
  dump

  landing s3batch
  rm "$S/bgplan" "$R"/state/autoland/batch/AB-*.json
  passes 4
  is "3 a lost batch: three real judges, no merge" "$(ends T1-C1 T1-C2 T1-C3) $(judges) $(merges) $(review T1-C1)" "judge-wait judge-wait judge-wait 3 0 "
  dump

  landing s3retry
  rm "$S/bgplan"
  AL --retry-land T1-C1 >>"$S/al.out" 2>&1
  is "3 --retry-land: a real judge, no landing" "$(st T1-C1) $(judges) $(merges) $(review T1-C1)" "judge-wait 1 0 "
  dump

  landing s3again
  rm "$S/bgplan"
  flow after strict
  AL --restart T1-C1 >>"$S/al.out" 2>&1
  has "3 a fresh start on the strict road: the judge reads beside the check" "$(path T1-C1)" "judge-beside"
  dump

  landing s3off
  rm "$S/bgplan"
  flow ""
  passes 3
  is "3 the switch is off: real judges, no merge" "$(ends T1-C1 T1-C2 T1-C3) $(judges) $(merges)" "judge-wait judge-wait judge-wait 3 0"
  dump
}

s4() {
  local what c
  for what in noafter other road list tool scope; do
    setup "s4$what"
    three
    for c in 1 2 3; do busy T1-C$c; done
    case $what in
    noafter) flow "" ;;
    other) flow before ;;
    road) flow after strict ;;
    list) printf 'one column\n' >"$R/state/rules/FLOW-STRICT-PATHS" ;;
    tool) rm "$R/state/rules/FLOW-STRICT-PATHS" ;;
    scope) for c in 1 2 3; do echo "FILES: other.txt" >>"$R/state/workers/T1-C$c.brief.md"; done ;;
    esac
    passes 4
    is "4 $what: judges beside the check, nothing merged" "$(judges) $(merges) $(runs) $(ends T1-C1 T1-C2 T1-C3)" "3 0 1 judge-wait judge-wait judge-wait"
    has "4 $what: beside" "$(path T1-C1)" judge-beside
    [ $what = noafter ] || continue
    for c in 1 2 3; do verdict T1-C$c GOOD; done
    passes 5
    is "4 as before: all land with GOOD, no record, no kept tip" "$(ends T1-C1 T1-C2 T1-C3) $(runs) $(rec)$(git -C "$K" for-each-ref refs/autoland | wc -l)" "LANDED LANDED LANDED 1 0"
  done
  dump
}

s5() {
  setup s5
  three
  local t
  t=$(git -C "$K" rev-parse card/T1-C1)
  printf '#!/bin/bash\npython3 -I %s/lander "$@"\nrc=$?\n[ -e %s/killed ] || { touch %s/killed; kill -9 $PPID; }\nexit $rc\n' "$HERE" "$S" "$S" >"$S/lander"
  chmod +x "$S/lander"
  export AUTOLAND_LANDER=$S/lander
  for _ in 1 2 3 4 5 6; do
    [ -e "$S/killed" ] || steps 1
    [ -e "$S/killed" ] || AL --card T1-C2 >>"$S/al.out" 2>&1
    [ -e "$S/killed" ] || AL --card T1-C3 >>"$S/al.out" 2>&1
  done
  is "5 merged, killed: branch gone, no record yet, the tip is kept" "$(merges) $(git -C "$K" branch --list card/T1-C1 | wc -l) $(rec)$(git -C "$K" rev-parse refs/autoland/kept/T1-C1)" "1 0 $t"
  rm -rf "$R/state/autoland/after"
  : >"$R/state/autoland/after"
  passes 3
  is "5 no record: the card does not end, no other is merged" "$(st T1-C1) $(merges)" "land 1"
  is "5 one ALARM for it" "$(inboxed | grep -c 'WHY:AFTERRECORD T1-C1')" 1
  rm "$R/state/autoland/after"
  passes 8
  is "5 then all end" "$(ends T1-C1 T1-C2 T1-C3) $(merges)" "LANDED LANDED LANDED 3"
  is "5 each card is on record once" "$(rec | sed 's/; */\n/g' | sort | tr '\n' ';')" "T1-C1 1 ok;T1-C2 1 ok;T1-C3 1 ok;"
  dump
}

s6() {
  setup s6
  three
  mkdir -p "$R/state/autoland"
  : >"$R/state/autoland/after"
  passes 2
  is "6 no merge, the branches stand" "$(merges) $(git -C "$K" branch --list 'card/*' | wc -l)" "0 3"
  has "6 ALARM" "$(inboxed)" "ALARM.*WHY:AFTERRECORD T1-C1"
  dump
}

s7() {
  setup s7
  three
  echo x >"$S/wts/T1-C2/payment.txt"
  git -C "$S/wts/T1-C2" add -A
  git -C "$S/wts/T1-C2" commit -qm pay
  echo "echo 'BAD: no' >$R/state/jobs/T1-C2.review.md" >"$S/plan/J1-C2-AJ1"
  echo "echo mdaai-w-T1-C2-AF1.service >>$S/active" >"$S/plan/T1-C2-AF1"
  passes 8
  is "7 BAD stays out, the fast ones land" "$(ends T1-C1 T1-C2 T1-C3) $(merges)" "LANDED fix-wait LANDED 2"
  dump
}

s8() {
  setup s8
  card T1-C1 "echo a >a.txt" false
  echo "echo mdaai-w-T1-C1-ACI1.service >>$S/active" >"$S/plan/T1-C1-ACI1"
  passes 4
  is "8 red: its fix round, no merge, no honest text" "$(st T1-C1) $(merges) $(review T1-C1)" "fix-wait 0 "
  dump
}

timer() {
  printf '#!/bin/bash\nprintf "id\\tstate\\nT1-C1\\tDID-UNLANDED\\n"\n' >"$S/ledger"
  chmod +x "$S/ledger"
  LANDER_LEDGER=$S/ledger python3 -I "$HERE/lander" >"$S/timer.out" 2>&1
  cat "$S/timer.out" >>"$S/al.out"
}
unmerged() { git -C "$K" branch --list --no-merged main 'card/T1-C1' | wc -l; }

s9() {
  setup s9
  three
  printf '#!/bin/bash\n[[ " $* " == *" --card T1-C1 "* && ! -e %s/refused ]] && { touch %s/refused; echo "REFUSED T1-C1: gate"; exit 1; }\nexec python3 -I %s/lander "$@"\n' "$S" "$S" "$HERE" >"$S/lander"
  chmod +x "$S/lander"
  export AUTOLAND_LANDER=$S/lander
  busy T1-C1
  for _ in 1 2 3 4 5 6; do
    [ -e "$S/refused" ] || steps 1
    [ -e "$S/refused" ] || passes 1
  done
  passes 1
  is "9 the refused card ended" "$(st T1-C1)" LANDFAIL
  is "9 its honest text is moved aside" "$(review T1-C1)$(cat "$R"/state/jobs/T1-C1.review-fast-*.md 2>/dev/null | grep -c road:fast)" 1
  timer
  is "9 the lander timer does not merge it" "$(unmerged)" 1
  has "9 --retry-land says what to do" "$(AL --retry-land T1-C1 2>&1)" "autoland --restart T1-C1"
  flow after strict
  AL --restart T1-C1 >>"$S/al.out" 2>&1
  passes 2
  is "9 --restart: a real judge, not merged" "$(judges) $(unmerged)" "1 1"
  verdict T1-C1 GOOD
  passes 6
  is "9 with the judge's GOOD it lands" "$(st T1-C1) $(review T1-C1)" "LANDED GOOD: read"
  dump

  export AUTOLAND_LANDER="python3 -I $HERE/lander"
  landing s9restart
  touch "$R/state/main/AUTOLAND-HOLD"
  AL --restart T1-C1 >>"$S/al.out" 2>&1
  is "9 --restart leaves no honest text in place" "$(review T1-C1)$(cat "$R"/state/autoland/archive/T1-C1.*.review.md 2>/dev/null | grep -c road:fast)" 1
  timer
  is "9 nor does the timer merge the restarted card" "$(unmerged) $(merges)" "1 0"
  dump
}

untouched() {
  timer
  timer
  is "10 $1: the timer merges nothing" "$(unmerged) $(git -C "$K" ls-tree --name-only main a.txt | wc -l)" "1 0"
}
recs() { rec | sed 's/; */\n/g' | sort | tr '\n' ';'; }
s10() {
  landing s10open
  untouched "open at the landing"
  is "10 nor does a lander run by hand" "$(
    python3 -I "$HERE/lander" --card T1-C1 >>"$S/al.out" 2>&1
    echo $?
  ) $(merges)" "4 0"
  : | tee "$S/active" >/dev/null
  rm "$S/bgplan"
  passes 6
  is "10 autoland lands them, unread, each on record" "$(ends T1-C1 T1-C2 T1-C3) $(judges) $(recs)" "LANDED LANDED LANDED 0 T1-C1 1 ok;T1-C2 1 ok;T1-C3 1 ok;"
  dump

  setup s10regroup
  three
  mkdir -p "$S/wts/T1-C2/strict"
  echo x >"$S/wts/T1-C2/strict/x"
  git -C "$S/wts/T1-C2" add -A
  git -C "$S/wts/T1-C2" commit -qm strict
  busy T1-C2
  echo "[ \$(grep -c '^bg AB-' $S/launches) -lt 2 ] || { echo mdaai-bg-\$id.service >>$S/active; echo LAUNCHED mdaai-bg-\$id.service; exit 0; }" >"$S/bgplan"
  passes 6
  is "10 the second run is out" "$(runs) $(st T1-C1) $(review T1-C1) $(merges)" "2 ci-batch GOOD road:fast 0"
  untouched "its train runs again"
  dump

  setup s10kill
  three
  printf '#!/bin/bash\n[ -e %s/killed ] || { touch %s/killed; kill -9 $PPID; exit 1; }\nexec python3 -I %s/lander "$@"\n' "$S" "$S" "$HERE" >"$S/lander"
  chmod +x "$S/lander"
  export AUTOLAND_LANDER=$S/lander
  for _ in 1 2 3 4 5 6; do
    [ -e "$S/killed" ] || for c in 1 2 3; do [ -e "$S/killed" ] || AL --card T1-C$c >>"$S/al.out" 2>&1; done
  done
  is "10 killed before the merge" "$([ -e "$S/killed" ] && echo killed) $(merges)" "killed 0"
  untouched "its landing unit was killed"
  passes 8
  is "10 the next unit lands them, each on record" "$(ends T1-C1 T1-C2 T1-C3) $(judges) $(recs)" "LANDED LANDED LANDED 0 T1-C1 1 ok;T1-C2 1 ok;T1-C3 1 ok;"
  dump

  setup s10during
  three
  cat >"$S/lander" <<EOS
#!/bin/bash
[ -e $S/during ] || { env -u LANDER_LOCK_FD LANDER_DRY=1 LANDER_LEDGER=$S/ledger python3 -I $S/pick.py >$S/during 2>&1; }
exec python3 -I $HERE/lander "\$@"
EOS
  printf '#!/bin/bash\nprintf "id\\tstate\\nT1-C1\\tDID-UNLANDED\\n"\n' >"$S/ledger"
  cat >"$S/pick.py" <<EOS
import subprocess
code = open("$HERE/lander").read().replace("sys.exit(main())", "print(candidates())")
print(subprocess.run(["python3", "-c", "__file__ = '$HERE/lander'\n" + code], capture_output=True, text=True).stdout)
EOS
  chmod +x "$S/lander" "$S/ledger"
  export AUTOLAND_LANDER=$S/lander
  passes 8
  is "10 the timer's pick during the landing is not good" "$(grep -o "'T1-C1', None, [A-Za-z]*" "$S/during")" "'T1-C1', None, False"
  is "10 the group landing itself went on" "$(ends T1-C1 T1-C2 T1-C3) $(judges)" "LANDED LANDED LANDED 0"
  dump
}

[ $# -gt 0 ] || set -- 1 2 3 4 5 6 7 8 9 10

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
echo "test-autoland-fastland: $n checks, $([ $fail = 0 ] && echo all passed || echo FAILURES)"
exit $fail
