#!/bin/bash
# judge-card.sh: writes a review brief for one job card and starts a worker to judge it.
# Called by judge-unjudged with the card, its test command and what to focus on.
# Without it, work can be accepted on the word of the worker who wrote it.
main() {
  set -eu
  C=$1
  T=$2
  F=$3
  J=J${C#?}
  D=/opt/mdaai/hq
  B=$D/state/workers/$J.brief.md
  [ -d /opt/mdaai/work/worktrees/$C ] || {
    echo "FAIL no worktree /opt/mdaai/work/worktrees/$C"; exit 1
  }
  cat >"$B" <<EOF
ID $J
ROLE: Opus judge. Review Jobs card $C: uncommitted changes in worktree /opt/mdaai/work/worktrees/$C. Card text: $D/state/jobs/prompts/src/$C.md. READ ONLY: no edits/commits; writes only under /opt/mdaai/work/tmp/$J (NEVER /tmp: tmpfs = RAM; use CARGO_TARGET_DIR=/opt/mdaai/work/tmp/$J/target and rm -rf it at the end).
Check:
1. Card DO/CHECK delivered (every DO item present, CHECK acceptance tests exist and pass).
2. Security focus: $F. Also: no secrets committed, output escaped, server-side authz + CSRF on every write.
3. Run: cd /opt/mdaai/work/worktrees/$C && umask 022 && $T 2>&1 | tail -n 5
4. no private IPs/hostnames, no AI attribution.
Write findings to $D/state/jobs/$C.review.md (short; BAD items with file:line). FIRST LINE of the review file must be exactly \`$C GOOD: <reason>\` or \`$C BAD: <reason>\` (pipes parse it).
Return exactly one line: \`$C GOOD\` or \`$C BAD: <main reason>\`.
EOF
  exec "$D/bin/main-ops/claude-worker.sh" "$J" opus "$B" "/opt/mdaai/work/worktrees/$C"
}
main "$@"; exit $?
