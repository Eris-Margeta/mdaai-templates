#!/usr/bin/env bash
# privacy-scan.sh <denylist-file> [root]
# Scans every tracked text file under root (default: the repository this script lives in) for
#   1. the denylist: one extended regex per line, case-insensitive ('#' comments and blank lines skipped);
#      the denylist holds private terms, so it must NOT be committed to the scanned repository;
#   2. generic patterns: e-mail addresses, IPv4 addresses, server paths, private-network names, key/token shapes.
# Prints `file:line: pattern <n> (<kind>)` per hit (matched text masked) and a final line
#   PRIVACY-SCAN hits=<n> files=<scanned> hitfiles=<n> patterns=<n> root=<root>
# Exit 0 = 0 hits, 1 = hits or 0 files scanned, 2 = usage error.
set -euo pipefail
deny="${1:-}"
root="${2:-$(cd "$(dirname "$0")/.." && pwd)}"
if [[ -z "$deny" || ! -r "$deny" ]]; then echo "usage: privacy-scan.sh <denylist-file> [root]" >&2; exit 2; fi
deny_abs="$(cd "$(dirname "$deny")" && pwd)/$(basename "$deny")"
case "$deny_abs" in "$root"/*)
  if git -C "$root" ls-files --error-unmatch "${deny_abs#"$root"/}" >/dev/null 2>&1; then
    echo "REFUSED: the denylist is committed in the scanned repository; keep it outside" >&2; exit 2; fi ;;
esac

# Generic patterns are written so that this file does not match itself.
generic=(
  'email|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}'
  'ipv4|\b([0-9]{1,3}\.){3}[0-9]{1,3}\b'
  'server-path|/s[r]v/'
  'private-network|tail[n]et|tail[s]cale|\.t[s]\.net\b'
  'private-key|B[E]GIN [A-Z ]*PRIVATE KEY'
  'token|\bgh[p]_[A-Za-z0-9]{20,}|\bs[k]-[A-Za-z0-9]{20,}'
)
patterns=(); kinds=()
for g in "${generic[@]}"; do kinds+=("${g%%|*}"); patterns+=("${g#*|}"); done
while IFS= read -r line || [[ -n "$line" ]]; do
  line="${line%$'\r'}"
  [[ -z "${line//[[:space:]]/}" || "$line" == \#* ]] && continue
  kinds+=("denylist"); patterns+=("$line")
done < "$deny"

# Scan exactly the tracked files (git ls-files from the root, any cwd); outside git: every file except .git.
flist="$(mktemp)"; trap 'rm -f "$flist"' EXIT
if git -C "$root" rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git -C "$root" ls-files -z --cached --others --exclude-standard > "$flist"
else
  (cd "$root" && find . -path ./.git -prune -o -type f -print0 | sed -z 's|^\./||') > "$flist"
fi
files=$(tr -cd '\0' < "$flist" | wc -c)
if [[ "$files" -eq 0 ]]; then echo "PRIVACY-SCAN hits=0 files=0 ERROR: no files scanned, root=$root" >&2; exit 1; fi

hits=0; declare -A hitfiles=()
for i in "${!patterns[@]}"; do
  out="$(cd "$root" && xargs -0 -a "$flist" grep -nIiE -H -e "${patterns[$i]}" -- 2>/dev/null || true)"
  [[ -z "$out" ]] && continue
  while IFS= read -r h; do
    f="${h%%:*}"; rest="${h#*:}"; ln="${rest%%:*}"
    echo "$f:$ln: pattern $i (${kinds[$i]})"
    hits=$((hits+1)); hitfiles["$f"]=1
  done <<< "$out"
done
echo "PRIVACY-SCAN hits=$hits files=$files hitfiles=${#hitfiles[@]} patterns=${#patterns[@]} root=$(basename "$root")"
[[ $hits -eq 0 ]]
