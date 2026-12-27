#!/usr/bin/env bash
# format.sh: formats or checks the files of this repository with the tools that are installed
# (.fmtignore names what stays).
# Called by the git hooks and by hand (--staged, --all, --check).
# Without it, commits mix real changes with changes of layout.
set -u
export PATH="$HOME/.local/bin:$HOME/.bun/bin:$HOME/.cargo/bin:/usr/local/bin:$PATH"
mode=${1:---check}
shift || true
only=("$@")
cd "$(git rev-parse --show-toplevel)" || exit 2
case $mode in
--staged) list() { git diff --cached --name-only --diff-filter=ACMR; } ;;
--staged-paths) list() { git diff --cached --name-only --diff-filter=ACMR -- "${only[@]}"; } ;;
--all | --check) list() { git ls-files; } ;;
*)
  echo "usage: scripts/format.sh --staged|--check|--all" >&2; exit 2
  ;;
esac
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
list | { if [ -f .fmtignore ]; then grep -Ev -f <(grep -Ev '^(#|$)' .fmtignore) || true; else cat; fi; } | while IFS= read -r f; do [ -f "$f" ] && [ ! -L "$f" ] && echo "$f"; done >"$tmp/all"
if [ "$mode" != --check ]; then
  {
    git diff --name-only
    [ "$mode" != --all ] && git diff --name-only
  } | sort -u >"$tmp/dirty"
  grep -vxFf "$tmp/dirty" "$tmp/all" >"$tmp/ok" || true
  [ "$mode" = --all ] && { git diff --name-only HEAD; } >"$tmp/dirty2" && grep -vxFf "$tmp/dirty2" "$tmp/ok" >"$tmp/ok2" && mv "$tmp/ok2" "$tmp/ok"
  mv "$tmp/ok" "$tmp/all"
fi
: >"$tmp/rs"
: >"$tmp/js"
: >"$tmp/sh"
: >"$tmp/py"
while IFS= read -r f; do
  case $f in
  *.rs) echo "$f" >>"$tmp/rs" ;;
  *.js | *.jsx | *.mjs | *.cjs)
    sz=$(wc -c <"$f")
    ln=$(wc -l <"$f")
    if [ "$sz" -le 200000 ] && [ "$sz" -le $(((ln + 1) * 300)) ]; then echo "$f" >>"$tmp/js"; fi
    ;;
  *.ts | *.tsx | *.mts | *.cts | *.json | *.jsonc) echo "$f" >>"$tmp/js" ;;
  *.py) echo "$f" >>"$tmp/py" ;;
  *.sh | *.bash) {
    read -r first <"$f" 2>/dev/null || true
    case $first in *zsh*) ;; *) echo "$f" >>"$tmp/sh" ;; esac
  } ;;
  *.*) ;;
  *)
    first=''
    read -r first <"$f" 2>/dev/null || true
    case $first in '#!'*python*) echo "$f" >>"$tmp/py" ;; '#!'*bash* | '#!/bin/sh'* | '#!/usr/bin/env sh'*) echo "$f" >>"$tmp/sh" ;; esac
    ;;
  esac
done <"$tmp/all"
rc=0
have() { command -v "$1" >/dev/null 2>&1 || {
  echo "format.sh: $1 not installed, skipping" >&2; return 1
}; }
run() {
  local l=$1; shift
  [ -s "$l" ] || return 0
  tr '\n' '\0' <"$l" | xargs -0 -n 200 "$@" || return 1
}
if [ -s "$tmp/rs" ] && have rustfmt; then
  if [ "$mode" = --check ]; then
    out=$(run "$tmp/rs" rustfmt --check 2>&1)
    case $out in *"Diff in"*)
      echo "$out" | grep -A3 "Diff in" | head -40
      rc=1
      ;;
    esac
  else run "$tmp/rs" rustfmt -q || echo "format.sh: rustfmt reported errors (ignored)" >&2; fi
fi
if [ -s "$tmp/js" ] && have biome; then
  if [ "$mode" = --check ]; then run "$tmp/js" biome format --no-errors-on-unmatched --colors=off || rc=1; else {
    run "$tmp/js" biome format --write --no-errors-on-unmatched --colors=off >/dev/null 2>&1
    run "$tmp/js" biome format --write --no-errors-on-unmatched --colors=off >/dev/null 2>&1
  } || echo "format.sh: biome reported errors (ignored)" >&2; fi
fi
if [ -s "$tmp/sh" ] && have shfmt; then
  if [ "$mode" = --check ]; then
    bad=$(tr '\n' '\0' <"$tmp/sh" | xargs -0 shfmt -l 2>/dev/null)
    [ -z "$bad" ] || {
      echo "$bad" | sed 's/^/needs format: /'
      rc=1
    }
  else tr '\n' '\0' <"$tmp/sh" | xargs -0 -n 200 shfmt -w 2>/dev/null || true; fi
fi
if [ -s "$tmp/py" ] && have ruff; then
  if [ "$mode" = --check ]; then run "$tmp/py" ruff format --check -q || rc=1; else run "$tmp/py" ruff format -q || echo "format.sh: ruff reported errors (ignored)" >&2; fi
fi
if [ "$mode" = --staged ] || [ "$mode" = --staged-paths ]; then
  git diff --name-only | grep -xFf "$tmp/all" | while IFS= read -r f; do git add -- "$f"; done
  case ${GIT_INDEX_FILE:-} in
  *next-index*) cp "$tmp/all" "$(git rev-parse --git-dir)/fmt-resync" ;;
  esac
fi
[ "$rc" = 0 ] || echo "format.sh: formatting needed. Run: scripts/format.sh --all   (or commit: the pre-commit hook formats staged files)" >&2
exit $rc
