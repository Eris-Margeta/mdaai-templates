#!/usr/bin/env bash
# check-structure.sh [root]  The scaffold keeps the shape STRUCTURE.md describes.
set -euo pipefail
root="${1:-$(cd "$(dirname "$0")/../.." && pwd)}"
need=(AGENTS.md README.md STRUCTURE.md VERSION LICENSE NOTICE
  owner/orders/INDEX.md owner/CORRECTIONS.md owner/WAITING.md owner/PROMISES.md
  state/rules/STANDING.md state/rules/FACTORY.md state/rules/LESSONS.md state/rules/MISTAKES.md state/rules/LIMITS.md state/rules/MODE
  state/main/NOW.md state/main/QUEUE.md state/main/HANDOVER.md state/cards/LEDGER.tsv state/registry/REGISTRY.md
  company/PROFILE.md people/_template/README.md clients/_template/README.md projects/_template/README.md
  projects/_template/data/raw/README.md code/REPOS.md knowledge/GLOSSARY.md tools/privacy-scan.sh)
miss=0
for p in "${need[@]}"; do [[ -e "$root/$p" ]] || { echo "MISSING $p"; miss=$((miss+1)); }; done
size=$(wc -c < "$root/AGENTS.md"); [[ $size -le 25600 ]] || { echo "TOO-BIG AGENTS.md $size > 25600"; miss=$((miss+1)); }
size=$(wc -c < "$root/state/main/NOW.md"); [[ $size -le 4096 ]] || { echo "TOO-BIG state/main/NOW.md $size > 4096"; miss=$((miss+1)); }
echo "STRUCTURE missing=$miss checked=${#need[@]}"
[[ $miss -eq 0 ]]
