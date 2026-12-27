#!/bin/bash
# test-rm-guard.sh: checks shell scripts for delete commands that could run in the wrong folder.
# Called by the pre-commit git hook, or run by hand.
# Without it, a failed folder change can let a delete wipe files it was never meant to touch.
R=$(cd "$(dirname "$0")/../.." && pwd -P) || exit 1
cd "$R" || exit 1
WL=bin/main-ops/rm-guard.whitelist
fail=0
case ${1:-} in
"") list=$(git ls-files bin/main-ops ops) ;;
--staged)
  staged() { git -c core.quotePath=false diff --cached --name-only --no-renames --diff-filter=d "$@" -- bin/main-ops ops; }
  list=$(staged)
  mh=$(git rev-parse --git-path MERGE_HEAD)
  if [ -f "$mh" ]; then
    while read -r p; do list=$({ echo "$list" && staged "$p"; } | sort | uniq -d); done <"$mh"
  fi
  ;;
*)
  echo "usage: test-rm-guard.sh [--staged]" >&2
  exit 2
  ;;
esac
files=$(echo "$list" | grep -vE '\.bak|\.(md|json|service|timer|tsv|txt)$' | while read -r f; do [ -f "$f" ] && head -1 "$f" | grep -qE '^#!.*(ba)?sh' && echo "$f"; done)
if [ -z "$files" ]; then
  :
elif command -v shellcheck >/dev/null; then
  out=$(echo "$files" | xargs shellcheck -f gcc -i SC2164,SC2115 2>/dev/null | grep -E 'SC2164|SC2115')
  if [ -f "$WL" ]; then out=$(echo "$out" | grep -vFf <(cut -d: -f1 "$WL" | grep .)); fi
  [ -n "$(echo "$out" | tr -d '[:space:]')" ] && {
    echo "FAIL shellcheck:"
    echo "$out" | head -20
    fail=1
  }
else
  if [ "${1:-}" = --staged ]; then
    echo "FAIL shellcheck missing: install it (apt install shellcheck)"
    fail=1
  else
    echo "SKIP the shellcheck part: shellcheck is not installed (apt install shellcheck)"
  fi
fi
h=$(echo "$files" | xargs -r grep -HnE '(^|[;&|] *)cd +[^;&|]+; *rm +-[a-zA-Z]*[rR]|\| *xargs( -r)? +rm +-[a-zA-Z]*[rR]' 2>/dev/null | grep -vE '^\S+:[0-9]+:\s*#' | grep -vE 'site-backup')
[ -n "$h" ] && {
  echo "FAIL cd;rm -rf pattern:"
  echo "$h" | head
  fail=1
}
if [ "${1:-}" != --staged ] || echo "$list" | grep -qxF ops/host-b/host-b-cache-cap.sh; then
  T=$(mktemp -d "${TMPDIR:-/tmp}/rmguard.XXXXXX") || exit 1
  mkdir -p "$T/cwd/canary" "$T/c/ws" "$T/c/tc"
  ln -s "$T/missing-disk/checkouts" "$T/ac"
  touch "$T/cwd/canary/f"
  (cd "$T/cwd" && C="$T/c" AC="$T/ac" ALARM="$T/alarm" bash "$R/ops/host-b/host-b-cache-cap.sh" >/dev/null 2>&1)
  [ -f "$T/cwd/canary/f" ] || {
    echo "FAIL host-b-cache-cap deleted cwd with dangling AC"
    fail=1
  }
  rm -rf -- "${T:?}"
fi
[ $fail = 0 ] && echo "PASS test-rm-guard ($(echo "$files" | grep -c .) scripts)"
exit $fail
