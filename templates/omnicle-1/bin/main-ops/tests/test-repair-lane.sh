#!/bin/bash
# test-repair-lane.sh
set -u
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
CW="$HERE/claude-worker.sh"
grep -q "repair round of" "$CW" || {
  echo "SKIP the choice between two model lanes: this version has one lane, claude"
  exit 77
}
T=$(mktemp -d "${TMPDIR:-/tmp}/repairlane.XXXXXX")
trap 'rm -rf "$T"' EXIT
export MDAAI_STATE_DIR=$T/state EXTLANE_RULES_DIR=$T/rules WORKTREES_ROOT=$T/wt EXTLANE_USAGE_LOG=$T/usage.log EXTLANE_USAGE_CACHE=$T/cache.json \
  EXTLANE_INBOX=$T/inbox.tsv EXTLANE_COST_TSV=$T/cost.tsv EXTLANE_GUARD_NO_REFRESH=1 EXTLANE_CLAUDE_RUNNING="" DUP_OK=test
unset EXTLANE_USAGE_JSON EXTLANE_USAGE_CMD EXTLANE_SLOTS EXTLANE_MAIN_DECISION CLAUDE_CLI MDAAI_WORKER_ID EXTLANE_ONLY_OVERRIDE LANE CW_EFFORT
export EXTLANE_DRY=1 EXTLANE_TEST_JOBS_ROOT=$T/jobs
W=$T/state/workers
mkdir -p "$W" "$T/state/rules" "$T/rules" "$T/wt"
echo "$(TZ=${TZ:-UTC} date '+%F %T') X m gem5h 0.9->0.9 gemwk 0.9->0.9 cg5h 1.000->1.0 cgwk 1.000->0.81" >"$T/usage.log"
FAIL=0
chk() {
  if [ "$3" = "$4" ] && [[ $2 == *"$5"* ]]; then echo "PASS $1"; else
    echo "FAIL $1 :: rc=$3 (want $4) want '$5' got: ${2:0:600}"
    FAIL=1
  fi
}
repo() {
  git init -q "$T/repos/$1"
  git -C "$T/repos/$1" -c user.name=t -c user.email=t@t.invalid commit -q --allow-empty -m i
}
repo plain
repo samplert
repo sample-runtime
wt() { git -C "$T/repos/$1" worktree add -q -b "card/$2" "$T/wt/$2" >/dev/null 2>&1 || exit 2; }
card() { printf '# %s (sonnet, v1 01.01; wall 5) t\n%sRESULT: DID %s x\n' "$1" "$2" "$1" >"$W/$1.brief.md"; }
round() {
  printf '# %s-AF1 (sonnet, v1 01.01; wall 5) t\nROLE: sonnet fix round (AF) for card %s (autoland).\n%sRESULT: DID %s-AF1 x\n' \
    "$1" "$1" "${2:-}" "$1" >"$T/$1-AF1.md"
}
route() {
  OUT=$(bash "$CW" --extlanec-route "$1" "$2" "$3" "" "$4" 2>&1)
  RC=$?
}
dry() {
  OUT=$(CLAUDE_DRY=1 bash "$CW" "$1" "$2" "$3" "$4" 2>&1)
  RC=$?
}
nogo() { chk "$1: no extlane route" "$(grep -cE 'ROUTED extlane|route[= ]extlane' <<<"$OUT")" 0 0 0; }

card W9999-CLI $'LANE: claude-cli\n'
round W9999-CLI
wt plain W9999-CLI-AF1
route W9999-CLI-AF1 sonnet "$T/W9999-CLI-AF1.md" "$T/wt/W9999-CLI-AF1"
chk "claude-cli card: route" "$OUT" $RC 3 $'cli\trepair round of W9999-CLI: LANE claude-cli'
dry W9999-CLI-AF1 sonnet "$T/W9999-CLI-AF1.md" "$T/wt/W9999-CLI-AF1"
chk "claude-cli card: dry launch" "$OUT" $RC 0 "claude -p --model sonnet --permission-mode bypassPermissions cwd=$T/wt/W9999-CLI-AF1 route=cli (repair round of W9999-CLI: LANE claude-cli)"
nogo "claude-cli card"
round W9999-CLI $'LANE: extlane\n'
dry W9999-CLI-AF1 gemini-c-high "$T/W9999-CLI-AF1.md" "$T/wt/W9999-CLI-AF1"
chk "claude-cli card, gemini model: opus on CLI" "$OUT" $RC 0 "claude -p --model opus "
chk "claude-cli card, gemini model: said" "$OUT" $RC 0 "ROUND-MODEL W9999-CLI-AF1 opus instead of gemini-c-high"
nogo "claude-cli card, gemini model"

card W9999-NOL ""
card W9999-EXTLANE $'LANE: extlane\n'
for c in W9999-NOL W9999-EXTLANE; do
  round "$c"
  wt plain "$c-AF1"
  route "$c-AF1" sonnet "$T/$c-AF1.md" "$T/wt/$c-AF1"
  chk "$c round stays on extlane" "$OUT" $RC 0 "claude-sonnet-"
done

for r in samplert sample-runtime; do
  c=W9999-${r##*-}
  card "$c" $'LANE: extlane\n'
  round "$c" $'LANE: extlane\n'
  wt "$r" "$c-AF1"
  route "$c-AF1" sonnet "$T/$c-AF1.md" "$T/wt/$c-AF1"
  chk "$r round: route" "$OUT" $RC 3 $'cli\trepair round of '"$c: $r stays on the Claude CLI"
  dry "$c-AF1" gemini-c-high "$T/$c-AF1.md" "$T/wt/$c-AF1"
  chk "$r round: opus on CLI" "$OUT" $RC 0 "claude -p --model opus "
  chk "$r round: one line says so" "$(grep -c "^ROUND-MODEL $c-AF1 opus instead of gemini-c-high" <<<"$OUT")" 0 0 1
  nogo "$r round"
done

round W9999-GONE
wt plain W9999-GONE-AF1
route W9999-GONE-AF1 sonnet "$T/W9999-GONE-AF1.md" "$T/wt/W9999-GONE-AF1"
chk "card brief missing: CLI, one line" "$OUT" $RC 3 $'cli\trepair round of W9999-GONE: brief of W9999-GONE missing or unreadable'
chk "card brief missing: exactly one line" "$(wc -l <<<"$OUT")" 0 0 1
mkdir "$W/W9999-GONE.brief.md"
route W9999-GONE-AF1 sonnet "$T/W9999-GONE-AF1.md" "$T/wt/W9999-GONE-AF1"
chk "card brief unreadable: CLI" "$OUT" $RC 3 "missing or unreadable"

card W9999-NORM ""
wt plain W9999-NORM
route W9999-NORM sonnet "$W/W9999-NORM.brief.md" "$T/wt/W9999-NORM"
chk "normal card stays on extlane" "$OUT" $RC 0 "claude-sonnet-"
wt samplert W9999-SMPL
card W9999-SMPL ""
route W9999-SMPL sonnet "$W/W9999-SMPL.brief.md" "$T/wt/W9999-SMPL"
chk "normal Samplert card as before" "$OUT" $RC 0 "claude-sonnet-"

echo 'until=2099-01-01T00:00 local time order=/x' >"$T/rules/EXTLANE-ONLY"
for c in W9999-CLI W9999-samplert W9999-GONE; do
  route "$c-AF1" sonnet "$T/$c-AF1.md" "$T/wt/$c-AF1"
  chk "EXTLANE-ONLY $c round refused" "$OUT" $RC 4 $'refused\tWHY:EXTLANEONLY repair round of '"$c"
done
dry W9999-CLI-AF1 sonnet "$T/W9999-CLI-AF1.md" "$T/wt/W9999-CLI-AF1"
chk "EXTLANE-ONLY dry launch refused" "$OUT" $RC 1 "DRY W9999-CLI-AF1 REFUSED WHY:EXTLANEONLY"
route W9999-NOL-AF1 sonnet "$T/W9999-NOL-AF1.md" "$T/wt/W9999-NOL-AF1"
chk "EXTLANE-ONLY round without LANE as before" "$OUT" $RC 0 "claude-sonnet-"

exit $FAIL
