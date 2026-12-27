#!/bin/bash
# worker-scratch-lib.sh: writes the shell lines that give each worker run its own temp folder.
# Loaded by claude-worker.sh; the lines also clean that folder up when the run ends.
# Without it, runs can clash over temp files or leave them to fill the disk.
worker_scratch_head() {
  local id=$1 t=${WORKER_TMP_ROOT:-/opt/mdaai/work/tmp} a=${WORKER_ART_ROOT:-/opt/mdaai/work/artifacts}
  cat <<EOT
export CARD_SCRATCH=$t/$id CARD_ARTIFACTS=$a/$id; mkdir -p "\$CARD_SCRATCH" "\$CARD_ARTIFACTS"
export TMPDIR=$t/$id/.run-\$\$; mkdir -p "\$TMPDIR"
EOT
}
worker_scratch_exit() {
  local id=$1 mode=${2:-} t=${WORKER_TMP_ROOT:-/opt/mdaai/work/tmp}
  local keep=
  [ "$mode" = claude ] && keep='_u=0; for _e in /proc/[0-9]*/environ; do [ "$_e" = /proc/$$/environ ] && continue; while IFS= read -r -d "" _kv; do [ "$_kv" = "TMPDIR=$TMPDIR" ] && { _u=1; break; }; done < "$_e" 2>/dev/null; [ $_u = 1 ] && break; done; if [ $_u = 1 ]; then echo "KEEP TMPDIR $TMPDIR: bg jobs of '"$id"' still use it (W9999-CARD3934; scratch-reap removes it later)" >&2; else '
  local end=
  [ -n "$keep" ] && end='; fi'
  cat <<EOT
case "\$TMPDIR" in $t/$id/.run-*) ${keep}find "\$TMPDIR" -mindepth 1 -delete 2>/dev/null; rmdir "\$TMPDIR" 2>/dev/null${end};; esac  # only the per-run dir
rmdir $t/$id 2>/dev/null || true  # parent only when empty; outputs (brief files) stay for the judge
EOT
}
