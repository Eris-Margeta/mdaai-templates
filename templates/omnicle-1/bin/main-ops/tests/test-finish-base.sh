#!/usr/bin/env bash
# test-finish-base.sh
set -uo pipefail
B=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/finishbase.XXXX")
trap 'rm -rf "$T"' EXIT
export CARDGATE_WORKERS=$T/workers CARGO_TARGET_DIR=$T/target TMPDIR=$T/tmp
export CARDGATE_VITEST_CMD=true CARDGATE_TSC_CMD=true
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
FR=$T/root
mkdir -p "$T/workers" "$T/tmp" "$T/bin" "$FR/state/rules" "$FR/state/screens" "$FR/state/autoland" "$FR/state/main"
printf '*\t*.tsx\n' >"$FR/state/rules/UI-FILES.tsv"
printf 'repo\tstart\nfork\tyes\n' >"$FR/state/rules/SCREENS-REPOS.tsv"
F=0
check() { if eval "$2"; then echo "ok   $1"; else
  F=$((F + 1))
  echo "FAIL $1"
  sed 's/^/     /' "$T/$ID.out" | head -8
fi; }
g() { git -C "$R" "$@"; }
put() {
  mkdir -p "$R/$(dirname "$1")"
  echo "$2" >"$R/$1"
  g add -A
  g commit -qm "$2"
}
on() { g checkout -q "$1"; }
merge() { g merge -q --no-ff -m "merge develop" develop; }
repo() {
  ID=$1 R=$T/$1/fork
  mkdir -p "$R"
  g init -q -b develop
  put base.txt base
  g update-ref refs/remotes/origin/develop HEAD
  g branch "card/$ID"
}
finish() {
  printf '# %s\nRESULT: last line exactly `DID %s` or `DIDNT %s WHY:<reason>`\n' "$ID" "$ID" "$ID" >"$T/workers/$ID.brief.md"
  echo "DID $ID" >"$T/workers/$ID.result"
  CARDGATE_ROOT=$T/st-$ID MDAAI_ROOT=$FR python3 -I "$B/cardgate_lane.py" post claude "$ID" "$R" "$T/workers/$ID.result" >"$T/$ID.out" 2>&1
  RC=$?
}
asked() { grep -q "^DIDNT $ID WHY:SCREENS" "$T/workers/$ID.result"; }
not_asked() { ! grep -q SCREENS "$T/$ID.out" "$T/workers/$ID.result"; }
names() { grep -qF -- "--from-diff $R ${1:0:9} " "$T/workers/$ID.result"; }
claimed() { grep -rqF -- "$1" "$T/st-$ID" 2>/dev/null; }
moved() {
  on develop && put src/Other.tsx other-1 && MB=$(g rev-parse HEAD)
  on "card/$ID" && merge
}
move_on() { on develop && put src/Other.tsx other-2 && on "card/$ID"; }

repo MERGED
on card/$ID && put ci/run.sh ci
moved && move_on
finish
check "merged then develop moved on: no pictures asked" 'not_asked'
check "merged then develop moved on: the card's file is claimed" 'claimed ci/run.sh'
check "merged then develop moved on: the other card's file is not claimed" '! claimed src/Other.tsx'

repo BEFORE
on card/$ID && put src/Mine.tsx mine
moved && move_on
finish
check "screen changed before the merge: asked" 'asked && [ $RC = 10 ]'
check "screen changed before the merge: command names the merge-base" 'names $MB'

repo AFTER
on card/$ID && put ci/run.sh ci
moved && put src/Mine.tsx mine && move_on
finish
check "screen changed after the merge: asked" 'asked'
check "screen changed after the merge: command names the merge-base" 'names $MB'

repo SAME
on card/$ID && put ci/run.sh ci
moved
g update-ref refs/remotes/origin/develop develop
finish
check "origin = local develop, merged: no pictures asked" 'not_asked'

repo SAMEUI
on card/$ID && put src/Mine.tsx mine
moved
g update-ref refs/remotes/origin/develop develop
finish
check "origin = local develop, screen changed: asked from the merge-base" 'asked && names $MB'

repo PLAIN
FIRST=$(g rev-parse HEAD)
on card/$ID && put src/Mine.tsx mine
finish
check "no merge, screen changed: asked from the fork point" 'asked && names $FIRST'

repo PLAINCI
on card/$ID && put ci/run.sh ci
finish
check "no merge, no screen: no pictures asked" 'not_asked && claimed ci/run.sh'

repo NOMB
FIRST=$(g rev-parse HEAD)
on card/$ID && put ci/run.sh ci
moved && move_on
REAL=$(command -v git)
printf '#!/bin/sh\n[ "$3 $4 $5" = "merge-base %s HEAD" ] && exit 1\nexec %s "$@"\n' "$(g rev-parse develop)" "$REAL" >"$T/bin/git"
chmod +x "$T/bin/git"
PATH=$T/bin:$PATH finish
check "no merge-base: one line says so" '[ "$(grep -c "no merge-base" "$T/$ID.out")" = 1 ]'
check "no merge-base: behaves as before (asked, from the origin base)" 'asked && names $FIRST'

echo "test-finish-base: $F failed"
[ "$F" = 0 ]
