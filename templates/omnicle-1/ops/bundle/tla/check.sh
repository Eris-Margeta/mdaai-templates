#!/usr/bin/env bash
# check.sh: checks the model of bin/main-ops/ship with TLC; each built-in fault must be found.
# Run by hand after a change of ship; TLA_TOOLS names the jar.
# Without it, a change can bring back a push of a commit nobody checked.
set -euo pipefail
J=${TLA_TOOLS:-/opt/mdaai/work/tools/tla/tla2tools.jar}
[[ -r "$J" ]] || {
  echo "missing TLC jar: $J" >&2; exit 1
}
J=$(realpath "$J")
cd "$(dirname "$0")" || exit 1
run=$(mktemp -d "${TMPDIR:-/tmp}/bundleship-tlc.XXXXXX")
tlc() { java -XX:+UseParallelGC -cp "$J" tlc2.TLC -noGenerateSpecTE -config "$1.cfg" -workers "${TLC_WORKERS:-4}" \
  -metadir "$run/$1" BundleShip.tla >"$run/$1.log" 2>&1; }
rc=0
if tlc BundleShip && grep -q 'No error has been found' "$run/BundleShip.log"; then
  echo "PASS model BundleShip ($(grep -o "[0-9,]* distinct states found" "$run/BundleShip.log" | tail -1))"
else
  echo "FAIL model BundleShip: see $run/BundleShip.log"
  rc=1
fi
caught=0 n=0
for m in ShipWhileRed:NoPushOfRedTree PushNoGreen:PushOnlyGreen LedgerDrop:LedgerComplete \
  AppsOlderMarker:MarkerNeverBack UnlockBeforeDeploy:LiveNeverBack; do
  cfg=BundleShip_${m%%:*}
  inv=${m#*:}
  n=$((n + 1))
  if tlc "$cfg"; then
    echo "MISSED mutant $cfg (TLC passed)"
    rc=1
  elif grep -q "Invariant $inv is violated" "$run/$cfg.log"; then
    echo "CAUGHT mutant $cfg by $inv"
    caught=$((caught + 1))
  else
    echo "BROKEN mutant $cfg: failed without $inv; see $run/$cfg.log"
    rc=1
  fi
done
echo "mutants caught: $caught/$n"
[[ $rc == 0 ]] && rm -rf "$run"
exit $rc
