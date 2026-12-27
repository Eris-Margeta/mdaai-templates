#!/bin/bash
# test-done-guard.sh: tests that the worker launcher refuses work already marked done unless it is reopened.
# Run it by hand. It guards against paying twice for the same item.
set -u
R=/opt/mdaai/hq
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export DONE_FILE=$T/DONE.md CLAUDE_DRY=1 MDAAI_STATE_DIR=$T/state
mkdir -p "$T/state/workers"
echo "- 01.01 00:00 | SAMPLE-ITEM | sample item, sampleword | abc1234 test" >"$DONE_FILE"
p=0
t=0
chk() {
  t=$((t + 1))
  if [ "$2" = "$3" ]; then
    p=$((p + 1))
    echo "ok   $1"
  else echo "FAIL $1 got=$2 want=$3"; fi
}
brief() { printf '%s\nfoo\nDID %s x\nDIDNT %s WHY:x\n%s\n' "$2" "$1" "$1" "${3:-}" >"$T/b.md"; }
git init -q "$T/repo" && git -C "$T/repo" -c user.name=t -c user.email=t@example.com commit -q --allow-empty -m base &&
  git -C "$T/repo" worktree add -q "$T/wt" 2>/dev/null
run() { ID_REUSE=1 bash $R/bin/main-ops/claude-worker.sh "$1" sonnet "$T/b.md" "$T/wt" 2>&1 | grep -c "REFUSED.*DONE item"; }
brief K9999-CARD61429 "# Sample item tests again"
chk "refuse on match" "$(run K9999-CARD61429)" 1
touch "$T/o.md"
mkdir -p $R/private/orders
F=$(ls $R/private/orders | grep -m1 '^20')
F=${F:-INDEX.md}
brief K9999-CARD61429 "# Sample item tests again" "REOPEN: private/orders/$F"
chk "pass with REOPEN" "$(run K9999-CARD61429)" 0
brief K9999-CARD61429 "# Sample item tests again" "REOPEN: private/orders/nonexistent.md"
chk "REOPEN of missing file refused" "$(run K9999-CARD61429)" 1
brief K9999-JRUST "# Judge sample item"
chk "judge exempt" "$(run K9999-JRUST)" 0
brief W9999-TF3 "# upload sample item build"
chk "TF exempt" "$(run W9999-TF3)" 0
brief K9999-CARD67541 "# Something unrelated"
chk "unrelated passes" "$(run K9999-CARD67541)" 0
chk "word match only" "$(
  python3 $R/bin/main-ops/donelib.py match 'trusty backends' >/dev/null
  echo $?
)" 1
chk "filter drops" "$(printf 'a sample item line\nkeep me\n' | python3 $R/bin/main-ops/donelib.py filter)" "keep me"
chk "done-add refuses no sha" "$(
  $R/bin/main-ops/done-add K2 kw 'no sha here' >/dev/null 2>&1
  echo $?
)" 1
chk "done-add accepts sha" "$(
  $R/bin/main-ops/done-add K2 kw 'commit abc123456' >/dev/null 2>&1
  echo $?
)" 0
chk "done-add line written" "$(grep -c '| K2 | kw |' "$DONE_FILE")" 1
echo "tests=$p/$t"
[ $p = $t ]
