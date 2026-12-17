#!/usr/bin/env bash
# test-guards.sh  Proves each shipped guard refuses a bad input and passes a good one (AGENTS.md section 7).
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"; root="$(cd "$here/../.." && pwd)"
t="$(mktemp -d)"; trap 'rm -rf -- "$t"' EXIT
pass=0; fail=0
ok()  { if "$@" >/dev/null 2>&1; then pass=$((pass+1)); else echo "FAIL expected pass: $*"; fail=$((fail+1)); fi; }
bad() { if "$@" >/dev/null 2>&1; then echo "FAIL expected refusal: $*"; fail=$((fail+1)); else pass=$((pass+1)); fi; }

# check-card
cat > "$t/good.md" <<'C'
# X-1 (low; wall 20) Draft the offer letter
ORDER:    in-session: "draft the offer"
TIER:     low-medium
FILES:    projects/p1/offer.md NEW
ACCEPT:   1 offer.md exists with scope and price lines
TEST:     test -s projects/p1/offer.md
RESULT:   DID X-1 <evidence> | DIDNT X-1 WHY:<class> <reason>
C
sed '/^TEST:/d' "$t/good.md" > "$t/notest.md"
sed 's/Draft the offer letter/Delete old backups/' "$t/good.md" > "$t/data.md"
{ cat "$t/data.md"; echo "DATASAFE: P1 verify | P2 pipefail | P3 keep newest | P4 n/a: no backup made"; } > "$t/datasafe.md"
sed 's/^TIER:.*/TIER:     high-high/' "$t/good.md" > "$t/highnowhy.md"
ok  "$here/check-card.sh" "$t/good.md"
bad "$here/check-card.sh" "$t/notest.md"
bad "$here/check-card.sh" "$t/data.md"
ok  "$here/check-card.sh" "$t/datasafe.md"
bad "$here/check-card.sh" "$t/highnowhy.md"

# check-raw-immutable
mkdir -p "$t/raw"; echo "obs 1" > "$t/raw/a.txt"
bad "$here/check-raw-immutable.sh" "$t/raw"
(cd "$t/raw" && sha256sum a.txt > SHA256SUMS)
ok  "$here/check-raw-immutable.sh" "$t/raw"
echo "obs 2" > "$t/raw/b.txt"
bad "$here/check-raw-immutable.sh" "$t/raw"
rm "$t/raw/b.txt"; echo "edited" > "$t/raw/a.txt"
bad "$here/check-raw-immutable.sh" "$t/raw"

# privacy-scan
mkdir -p "$t/repo"; echo "clean text" > "$t/repo/a.md"; printf 'secretname\n' > "$t/deny.txt"
ok  bash "$root/tools/privacy-scan.sh" "$t/deny.txt" "$t/repo"
echo "contact: someone@"'example.org' > "$t/repo/b.md"
bad bash "$root/tools/privacy-scan.sh" "$t/deny.txt" "$t/repo"
rm "$t/repo/b.md"; echo "the SecretName project" > "$t/repo/c.md"
bad bash "$root/tools/privacy-scan.sh" "$t/deny.txt" "$t/repo"

# check-structure on this template
ok  "$here/check-structure.sh" "$root"
mkdir -p "$t/empty"; bad "$here/check-structure.sh" "$t/empty"

echo "GUARD-TESTS pass=$pass fail=$fail"
[[ $fail -eq 0 ]]
