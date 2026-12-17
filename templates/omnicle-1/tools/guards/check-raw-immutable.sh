#!/usr/bin/env bash
# check-raw-immutable.sh <raw-dir>  Every file in a raw data folder is listed in SHA256SUMS and unchanged.
# Exit 0 = intact; 1 = refused (unlisted, changed or missing file). README.md, SHA256SUMS, CORRECTIONS.txt are exempt.
set -euo pipefail
d="${1:?usage: check-raw-immutable.sh <raw-dir>}"
cd "$d"
mapfile -t files < <(find . -type f ! -name README.md ! -name SHA256SUMS ! -name CORRECTIONS.txt ! -name .gitkeep | sed 's|^\./||' | sort)
if [[ ${#files[@]} -eq 0 ]]; then echo "OK raw $d files=0"; exit 0; fi
[[ -f SHA256SUMS ]] || { echo "REFUSED raw $d WHY:NOMANIFEST add: sha256sum <files> >> SHA256SUMS"; exit 1; }
for f in "${files[@]}"; do
  grep -qE "^[0-9a-f]{64}  (\./)?$(printf '%s' "$f" | sed 's/[][\.*^$/]/\\&/g')$" SHA256SUMS \
    || { echo "REFUSED raw $d WHY:UNLISTED $f"; exit 1; }
done
sha256sum --quiet -c SHA256SUMS >/dev/null 2>&1 || { echo "REFUSED raw $d WHY:CHANGED $(sha256sum --quiet -c SHA256SUMS 2>&1 | head -1)"; exit 1; }
echo "OK raw $d files=${#files[@]}"
