#!/usr/bin/env bash
# test-flow-daily.sh
set -uo pipefail
HERE=$(cd -- "$(dirname -- "$0")" && pwd)
S=$(mktemp -d "${TMPDIR:-/tmp}/flow-daily.XXXXXX")
trap 'rm -rf -- "$S"' EXIT
R=$S/root K=$S/repo P=$S/plain
mkdir -p "$R/state/rules" "$R/state/autoland/batch" "$R/state/inbox" "$R/state/out" "$S/units"
fails=0
check() {
  local n=$1
  shift
  if "$@"; then echo "ok   $n"; else
    echo "FAIL $n"
    fails=$((fails + 1))
  fi
}
rc_is() {
  local want=$1
  shift
  "$@" >"$S/out" 2>&1
  local got=$?
  [ "$got" = "$want" ] || {
    echo "  rc=$got want=$want: $(tail -5 "$S/out")"
    return 1
  }
}
G() { git -C "$K" -c user.name=t -c user.email=t@t "$@"; }
merge_card() {
  G checkout -q -b "card/$1"
  mkdir -p "$(dirname "$K/$2")"
  echo "$3" >"$K/$2"
  G add -A
  G commit -qm "$1 work"
  G checkout -q main
  G merge -q --no-ff -m "Merge branch 'refs/heads/card/$1'" "card/$1"
}
git init -q -b main "$K"
git init -q -b main "$P"
git -C "$P" -c user.name=t -c user.email=t@t commit -q --allow-empty -m p
echo ok >"$K/state.txt"
G add -A
G commit -qm base

cat >"$S/bg" <<EOF
#!/usr/bin/env bash
if [ "\$1" = wait ]; then exit "\$(cat "$S/\$2.rc")"; fi
id=\$1; shift; [ "\$1" = -- ] && shift
echo "\$id" >>"$S/bg.calls"
"\$@" >"$R/state/out/bg-\$id.log" 2>&1
echo \$? >"$S/\$id.rc"
EOF
printf '#!/bin/bash\necho "$*" >>%s/doors\n[ -e %s/nothreads ] && { echo "no threads"; exit 75; }\necho "yes 4 -"\n' "$S" "$S" >"$S/door"
chmod +x "$S/bg" "$S/door"
cmd='echo run >>'$S'/runs; if grep -q bad src/a.test.ts 2>/dev/null; then echo "FAIL src/a.test.ts"; exit 1; fi'
row() { printf '%s\tfast\t3\t3\t\t%s\t\t%s\n' "$1" "${2:-}" "${3:-}"; }
{
  row "$K" "just test" "$cmd"
  row "$P"
} >"$R/state/rules/FLOW.tsv"
export FLOW_ROOT=$R FLOW_DAILY_BG=$S/bg FLOW_DAILY_DOOR=$S/door FLOW_DAILY_TMP=$S/wts
export FLOW_UNIT_DIR=$S/units FLOW_SYSTEMCTL=true
D() { python3 -I "$HERE/flow-daily" "$@"; }
green_train() {
  printf '{"repo":"%s","runs":[{"state":"green","set":["X"],"prefix":{"X":["%s","%s"]}}]}\n' \
    "$K" "$(G rev-parse HEAD)" "$(G rev-parse 'HEAD^{tree}')" >"$R/state/autoland/batch/$1.json"
}
rec=$R/state/flow/repo.daily

check "no record: ok answers 1" rc_is 1 D ok repo HEAD
check "train repo without a green train: no run" rc_is 75 D run repo
merge_card C1 src/a.test.ts good
green_train b1
c1=$(G rev-parse HEAD)
echo later >"$K/later.txt"
G add -A
G commit -qm "not checked"
c2=$(G rev-parse HEAD)
check "green run" rc_is 0 D run repo
check "record names the green commit" grep -q "$c1" "$rec"
check "ok for the green commit" rc_is 0 D ok repo "$c1"
check "ok 1 for the next commit with another tree" rc_is 1 D ok repo "$c2"
G commit -q --allow-empty -m same-tree
c3=$(G rev-parse HEAD)
G reset -q --hard "$c1"
G commit -q --allow-empty -m same-tree
check "ok for another commit with the same tree" rc_is 0 D ok repo HEAD
check "same tree again: not rerun" rc_is 0 D run repo
check "the command ran once" [ "$(wc -l <"$S/runs")" = 1 ]
check "asked the thread door" grep -q "ask host-main daily-repo" "$S/doors"
G reset -q --hard "$c2"

merge_card C2 src/a.test.ts bad
merge_card C3 other.txt x
green_train b2
mkdir -p "$R/state/autoland/batch/archive"
mv "$R/state/autoland/batch/b2.json" "$R/state/autoland/batch/archive/"
bad=$(G rev-parse HEAD)
before=$(cat "$rec")
check "red run" rc_is 1 D run repo
check "the older green record stays" [ "$(cat "$rec")" = "$before" ]
check "ok still answers 0 for the green commit" rc_is 0 D ok repo "$c1"
check "ok 1 for the red commit" rc_is 1 D ok repo "$bad"
md=$R/state/out/flow/daily-repo.md
check "red list names the failed item" grep -q 'src/a.test.ts' "$md"
check "red list names the card that touched it" grep -qw C2 "$md"
check "red list leaves the other card out" bash -c "! grep -qw C3 '$md'"
check "one inbox line with the item" [ "$(grep -c 'flow-daily.*src/a.test.ts' "$R/state/inbox/inbox.tsv")" = 1 ]

mkdir -p "$S/place" "$R/ops"
git clone -q --bare "$K" "$S/mirror.git"
printf '{"places":[{"workdir":"%s","mirror":"%s"}]}\n' "$S/place" "$S/mirror.git" >"$R/ops/examplelib-places.json"
row "$S/place" "" "true" >>"$R/state/rules/FLOW.tsv"
check "examplelib place: run on its mirror" rc_is 0 D run place
check "examplelib place: ok" rc_is 0 D ok place "$(git -C "$S/mirror.git" rev-parse HEAD)"
check "source repo got no worktree" [ "$(G worktree list | wc -l)" = 1 ]

check "no daily command: ok 1" rc_is 1 D ok plain HEAD
check "... and says why" grep -q "no daily command" "$S/out"
echo '{broken' >"$rec"
check "unreadable record: ok 1" rc_is 1 D ok repo "$c1"
rm "$rec"

merge_card C4 src/a.test.ts good
green_train b3
touch "$S/nothreads"
check "no threads: no verdict" rc_is 75 D run repo
check "... and no green record" [ ! -e "$rec" ]
rm "$S/nothreads"
old=$R/state/out/flow/daily/repo-1.log
mkdir -p "${old%/*}"
touch -d '20 days ago' "$old"
check "green again" rc_is 0 D run repo
check "old log removed" [ ! -e "$old" ]
touch -d '20 days ago' "$R"/state/out/flow/daily/repo-*.log
keep=$(python3 -I -c 'import json,sys;print(json.load(open(sys.argv[1]))["log"])' "$rec")
check "run-all goes over every fast repo" rc_is 0 D run-all
check "the newest green log stays" [ -e "$keep" ]

check "install" rc_is 0 D --install
check "timer at 22:00" grep -q 'OnCalendar=.*22:00' "$S/units/mdaai-flow-daily.timer"
check "registry row printed" grep -q 'mdaai-flow-daily' "$S/out"

echo "flow-daily: $fails failed"
[ "$fails" = 0 ]
