#!/usr/bin/env bash
# check-card.sh <card.md>...  Refuses a card brief that misses a required field (AGENTS.md section 4).
# Exit 0 all good; 1 refused (prints `REFUSED <file> WHY:<reason>` and the legal path).
set -euo pipefail
[[ $# -ge 1 ]] || { echo "usage: check-card.sh <card.md>..." >&2; exit 2; }
rc=0
for f in "$@"; do
  why=""
  head -1 "$f" | grep -qE '^# [A-Za-z0-9{}_-]+ \([^)]+\) .+' || why="FIRSTLINE expected '# <ID> (<tier>; wall <min>) <goal>'"
  for k in ORDER TIER FILES ACCEPT TEST RESULT; do
    [[ -n "$why" ]] && break
    grep -qE "^$k:[[:space:]]*[^[:space:]]" "$f" || why="FIELD $k missing or empty"
  done
  if [[ -z "$why" ]] && grep -qiE '^TIER:.*high' "$f" && ! grep -qiE '^TIER:.*WHY:' "$f"; then
    why="TIER above baseline needs 'WHY: <reason>'"; fi
  if [[ -z "$why" ]] && grep -iE '^(# |DO:|FILES:)' "$f" | grep -qiE 'backup|restore|retention|delete|prune|migrat|overwrite|data/raw'; then
    grep -qE '^DATASAFE:.*P1.*P2.*P3.*P4' "$f" || why="DATASAFE data card needs 'DATASAFE: P1 .. | P2 .. | P3 .. | P4 ..'"
  fi
  if [[ -z "$why" ]] && ! grep -qE '^RESULT:.*DID .*DIDNT .*WHY:' "$f"; then why="RESULT needs both DID and DIDNT WHY: shapes"; fi
  if [[ -n "$why" ]]; then echo "REFUSED $f WHY:$why (template: state/cards/_template.md)"; rc=1; else echo "OK $f"; fi
done
exit $rc
