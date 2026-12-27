#!/bin/bash
# target-guard.sh: fails a card that adds build output from a target folder to git.
# Called by land-card.sh before landing.
# Without it, large generated files can get into the history of the main branch.
main() {
  W=$1
  R=$2
  base=$(git -C "$W" merge-base HEAD "$(git -C "$R" rev-parse HEAD)" 2>/dev/null) || base=$(git -C "$R" rev-parse HEAD) || exit 1
  bad=$({
    git -C "$W" diff --name-only --diff-filter=A "$base" HEAD
    git -C "$W" diff --cached --name-only --diff-filter=A
  } | grep -E '(^|/)target/' | sort -u)
  if [ -n "$bad" ]; then
    echo "FAIL card adds target/ build output ($(echo "$bad" | wc -l) files, e.g. $(echo "$bad" | head -2 | tr '\n' ' ')); git rm --cached them, add target/ to .gitignore, rerun"
    exit 1
  fi
  exit 0
}
main "$@"; exit $?
