#!/bin/bash
# test-step-time.sh: tests that step-time logs each step, keeps its exit code and warns when one is slow.
# Run it by hand after changing step-time.
# It catches a change that would silently hide slow or failed steps.
set -u
R=$(mktemp -d)
trap 'rm -rf "$R"' EXIT
mkdir -p "$R/state/inbox" "$R/.htim"
for i in 1 2 3 4 5; do printf '2026-01-0%sT00:00:00+00:00\tstep-time:-\tstep\tx\t1.0\tfg\tok\n' $i; done >"$R/.htim/steps.tsv"
S=$(cd "$(dirname "$0")/../.." && pwd)/bin/main-ops/step-time
MDAAI_ROOT=$R $S x -- true || {
  echo FAIL rc; exit 1
}
[ ! -s "$R/state/inbox/inbox.tsv" ] || {
  echo FAIL false-alarm; exit 1
}
MDAAI_ROOT=$R $S x k -- bash -c 'sleep 16; exit 3'
[ $? = 3 ] || {
  echo FAIL rc-pass; exit 1
}
grep -q 'WHY:SLOW x' "$R/state/inbox/inbox.tsv" || {
  echo FAIL no-alarm; exit 1
}
[ "$(grep -c $'\tstep\tx\t' "$R/.htim/steps.tsv")" = 7 ] && grep -q $'\tstep-time:k\tstep\tx\t1[67]\.[0-9]\tfg\tfail' "$R/.htim/steps.tsv" || {
  echo FAIL ledger; exit 1
}
echo PASS
