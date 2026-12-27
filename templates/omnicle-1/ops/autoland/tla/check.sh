#!/bin/bash
# check.sh
set -u
cd "$(dirname "$0")" || exit 2
JAR=${TLA_JAR:-/opt/mdaai/work/tools/tla/tla2tools.jar}
W=$(mktemp -d) || exit 2
trap 'rm -rf "$W"' EXIT
tlc() {
  mkdir -p "$W/$1"
  cp "$M.tla" "$W/$1/"
  {
    echo "CONSTANTS $K"
    for m in $MUTS; do
      [ "$m" = "$2" ] && echo "  $m = TRUE" || echo "  $m = FALSE"
    done
    echo "SPECIFICATION Spec"
    echo "INVARIANTS $3"
    echo "CHECK_DEADLOCK FALSE"
  } >"$W/$1/$M.cfg"
  (cd "$W/$1" && java -XX:+UseSerialGC -Xmx1g -cp "$JAR" tlc2.TLC -workers 2 "$M.tla" >out 2>&1)
}
job() {
  while [ "$(jobs -rp | wc -l)" -ge 4 ]; do wait -n; done
  "$@" >"$W/$2.say" || : >"$W/failed" &
  order+=("$2")
}
order=()
holds() {
  if tlc "$1" - "$ALL" && grep -q 'No error has been found' "$W/$1/out"; then
    echo "PASS $1: $(grep 'distinct states found' "$W/$1/out" | tail -n1)"
  else
    echo "FAIL $1" && tail -40 "$W/$1/out" && return 1
  fi
}
broken() {
  tlc "$1" "$2" "${4:-$ALL}"
  if grep -q "Invariant $3 is violated" "$W/$1/out"; then echo "PASS $1 breaks $3"; else
    echo "FAIL $1: $3 not violated" && tail -5 "$W/$1/out" && return 1
  fi
}
M=JudgeBeside K="N = 4"
MUTS="MutAnyHead MutTipHead MutNoCheck MutBadLands MutStaleTree MutCutBad MutLateWrite"
ALL="TypeOK MergedMeansGood MergedMeansGreen BadNeverCut NoJudgeInFixRound"
job holds clean
job broken reachable - NeverMerged NeverMerged
job broken AnyHead MutAnyHead MergedMeansGood
job broken TipHead MutTipHead MergedMeansGood
job broken NoCheck MutNoCheck MergedMeansGreen
job broken BadLands MutBadLands MergedMeansGood
job broken StaleTree MutStaleTree MergedMeansGreen
job broken CutBad MutCutBad BadNeverCut
job broken LateWrite MutLateWrite NoJudgeInFixRound

M=GroupSearch K="C = {c1, c2, c3}
  F = f"
MUTS="MutTrustNames MutOthersGreen MutOldBase MutStopLoses MutStopDropsProof MutStopProves"
ALL="TypeOK MergedRanGreen NoGuiltyMerged NoCardLost ProofKept ProvenRanGreen CulpritIsGuilty"
job holds search
job broken all-merged - NeverAllMerged NeverAllMerged
job broken searched - NeverSearched NeverSearched
job broken TrustNames MutTrustNames ProvenRanGreen
job broken OthersGreen MutOthersGreen ProvenRanGreen
job broken OldBase MutOldBase MergedRanGreen MergedRanGreen
job broken StopLoses MutStopLoses NoCardLost
job broken StopDropsProof MutStopDropsProof ProofKept
job broken StopProves MutStopProves ProvenRanGreen
M=FastRoad K="C = {c1, c2}
  F = f
  MaxFix = 2"
MUTS="MutPlainMerge MutMarkLost MutNoWait MutOldBase MutTakeBackUnrun MutStrictFree MutGoodStays MutRoadOnce MutSilentCut MutSilentBack"
ALL="TypeOK MergedRanGreen ContentWhole StrictHasGood BadAnswered TakenBackIsOut"
job holds road
job broken returned - NeverReturned NeverReturned
job broken unjudged - NeverUnjudged NeverUnjudged
job broken strict-in - NeverStrictIn NeverStrictIn
job broken PlainMerge MutPlainMerge ContentWhole
job broken MarkLost MutMarkLost ContentWhole
job broken NoWait MutNoWait ContentWhole ContentWhole
job broken RoadOldBase MutOldBase MergedRanGreen MergedRanGreen
job broken TakeBackUnrun MutTakeBackUnrun MergedRanGreen
job broken StrictFree MutStrictFree StrictHasGood
job broken GoodStays MutGoodStays StrictHasGood
job broken RoadOnce MutRoadOnce StrictHasGood
job broken SilentCut MutSilentCut BadAnswered
job broken SilentBack MutSilentBack BadAnswered
wait
for x in "${order[@]}"; do cat "$W/$x.say"; done
[ ! -e "$W/failed" ]
