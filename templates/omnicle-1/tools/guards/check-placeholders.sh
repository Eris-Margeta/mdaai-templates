#!/usr/bin/env bash
# check-placeholders.sh [--strict] [root]  Lists unfilled {{PLACEHOLDERS}} outside templates, profiles and tools.
# Default exit 0 (report); --strict exits 1 when any remain (use after adoption).
set -euo pipefail
strict=0; [[ "${1:-}" == --strict ]] && { strict=1; shift; }
root="${1:-$(cd "$(dirname "$0")/../.." && pwd)}"
out="$(grep -rnoE --exclude-dir=.git --exclude-dir=_template --exclude-dir=profiles --exclude-dir=tools \
  --exclude=README.md --exclude=_template.md --exclude=NOTICE '\{\{[A-Z_*]+\}\}' "$root" || true)"
n=0; [[ -n "$out" ]] && n=$(printf '%s\n' "$out" | wc -l)
[[ -n "$out" ]] && printf '%s\n' "$out" | sed "s|^$root/||" | sort | awk -F: '{c[$1" "$3]++} END{for(k in c) print k}' | sort
echo "PLACEHOLDERS open=$n"
[[ $strict -eq 0 || $n -eq 0 ]]
