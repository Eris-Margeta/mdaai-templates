#!/usr/bin/env bash
# check.sh
set -u
cd "$(dirname "$0")" || exit 2
JAR=${TLA_JAR:-/opt/mdaai/work/tools/tla/tla2tools.jar}
W=$(mktemp -d) || exit 2
trap 'rm -rf "$W"' EXIT
fail=0
tlc() {
  local d=$W/$1 mut=$2 m
  shift 2
  mkdir -p "$d"
  cp ThreadDoor.tla "$d/"
  {
    echo CONSTANTS
    for m in MutNoSum MutDead MutPsiPrio MutPass MutHold; do
      [ "$m" = "$mut" ] && echo "  $m = TRUE" || echo "  $m = FALSE"
    done
    echo "SPECIFICATION Spec"
    printf '%s\n' "$@" "CHECK_DEADLOCK FALSE"
  } >"$d/ThreadDoor.cfg"
  (cd "$d" && java -XX:+UseSerialGC -Xmx1g -cp "$JAR" tlc2.TLC -workers 2 ThreadDoor.tla >out 2>&1)
}
tlc clean - "INVARIANTS TypeOK InBudget NobodyWaitsHolding" "PROPERTIES PrioStarts"
if grep -q 'No error has been found' "$W/clean/out"; then
  echo "PASS clean: $(grep 'distinct states found' "$W/clean/out" | tail -n 1)"
else
  echo "FAIL clean" && tail -n 40 "$W/clean/out" && fail=1
fi
broken() {
  tlc "$1" "$2" "$3 $4"
  if grep -qE "Invariant $4 is violated|Temporal propert(y|ies).* violated" "$W/$1/out"; then echo "PASS $1 breaks $4"; else
    echo "FAIL $1: $4 not violated" && tail -n 5 "$W/$1/out" && fail=1
  fi
}
broken reachable - INVARIANTS NeverPrioRuns
broken NoSum MutNoSum INVARIANTS InBudget
broken Dead MutDead PROPERTIES PrioStarts
broken PsiPrio MutPsiPrio PROPERTIES PrioStarts
broken Pass MutPass PROPERTIES PrioStarts
broken Hold MutHold INVARIANTS NobodyWaitsHolding
exit $fail
