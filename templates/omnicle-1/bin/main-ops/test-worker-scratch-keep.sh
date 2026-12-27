#!/bin/bash
# test-worker-scratch-keep.sh: tests that the worker launchers give each worker its own temp and output folders
# and keep what should survive after the worker ends. Run it by hand.
D=$(cd "$(dirname "$0")" && pwd)
TMPDIR=${TMPDIR:-/opt/mdaai/work/tmp/W9999-CARD7016}
mkdir -p "$TMPDIR"
T=$(mktemp -d "$TMPDIR/wsk.XXXXXX")
trap 'rm -rf "$T"' EXIT
export WORKER_TMP_ROOT=$T/tmp WORKER_ART_ROOT=$T/art
n=0 f=0
ok() {
  n=$((n + 1))
  echo "ok $1"
}
bad() {
  n=$((n + 1))
  f=$((f + 1))
  echo "FAIL $1"
}
for l in claude-worker.sh; do
  grep -q 'worker_scratch_head "\$ID"' "$D/$l" && grep -q 'worker_scratch_exit "\$ID"' "$D/$l" && ! grep -q 'export TMPDIR=/opt/mdaai/work/tmp/\$ID' "$D/$l" && ok "wired $l" || bad "wired $l"
done
for lane in extlane claude; do
  ID=FAKE-$lane
  RS=$T/$lane.run.sh
  {
    echo '#!/bin/bash'
    (
      . "$D/worker-scratch-lib.sh"
      worker_scratch_head $ID
      echo 'echo prompt > "$TMPDIR/prompt.txt"; echo out > "$CARD_SCRATCH/out.txt"; echo x > "$CARD_ARTIFACTS/x"'
      worker_scratch_exit $ID $([ $lane = claude ] && echo claude)
    )
  } >"$RS"
  bash "$RS"
  [ -f "$T/tmp/$ID/out.txt" ] && ok "$lane out.txt survives exit" || bad "$lane out.txt wiped"
  [ -f "$T/art/$ID/x" ] && ok "$lane artifacts/x survives" || bad "$lane artifacts wiped"
  ls -d "$T/tmp/$ID"/.run-* >/dev/null 2>&1 && bad "$lane .run-<pid> left" || ok "$lane .run-<pid> removed"
  ID2=EMPTY-$lane
  {
    echo '#!/bin/bash'
    (
      . "$D/worker-scratch-lib.sh"
      worker_scratch_head $ID2
      echo 'echo p > "$TMPDIR/prompt.txt"'
      worker_scratch_exit $ID2 $([ $lane = claude ] && echo claude)
    )
  } >"$RS"
  bash "$RS"
  [ ! -e "$T/tmp/$ID2" ] && [ -d "$T/art/$ID2" ] && ok "$lane empty scratch parent rmdir'd, artifacts kept" || bad "$lane empty parent"
done
ID=BG-claude
{
  echo '#!/bin/bash'
  (
    . "$D/worker-scratch-lib.sh"
    worker_scratch_head $ID
    echo '(exec sleep 30) & echo $! > "$CARD_SCRATCH/pid"; sleep 0.3'
    worker_scratch_exit $ID claude
  )
} >"$T/bg.sh"
bash "$T/bg.sh" 2>/dev/null
ls -d "$T/tmp/$ID"/.run-* >/dev/null 2>&1 && ok "claude bg job keeps .run dir" || bad "claude bg keep"
kill "$(cat "$T/tmp/$ID/pid")" 2>/dev/null
echo "tests $((n - f))/$n"
[ $f -eq 0 ]
