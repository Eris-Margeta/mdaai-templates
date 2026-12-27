#!/bin/bash
# test-lockclaim.sh
set -uo pipefail
D=${CARDGATE_TEST_D:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
T=$(mktemp -d "${TMPDIR:-/tmp}/lockclaim.XXXX")
trap 'rm -rf "$T"' EXIT
export CARDGATE_ROOT=$T/state CARDGATE_WORKERS=$T/workers
mkdir -p "$T/state" "$T/workers"
P=0 F=0
chk() { if [ "$1" = "$2" ]; then
  P=$((P + 1))
  echo "ok   $3"
else
  F=$((F + 1))
  echo "FAIL $3 (got '$1' want '$2')"
fi; }
cg() { python3 "$D/bin/main-ops/cardgate.py" "$@" 2>&1; }
claim() {
  cg claim "$2" --lane claude --repo "$T/$1" --files "$3" --no-dedupe --status did-unlanded
}
export GENERATED_TABLE=$T/table.tsv GENERATED_HQ=$T CARDGATE_OWNCHECK_LINKS=$T/none
for r in sample-runtime otherrepo; do
  git init -q "$T/$r"
  mkdir -p "$T/$r/crates/x"
  echo 'cat src.txt >Cargo.lock' >"$T/$r/lock.sh"
  tee "$T/$r/src.txt" "$T/$r/Cargo.lock" "$T/$r/bun.lock" "$T/$r/crates/x/Cargo.lock" <<<"v1" >/dev/null
  git -C "$T/$r" add -A
  git -C "$T/$r" -c user.name=t -c user.email=t@t.invalid commit -qm start
done
echo 'git checkout --ours Cargo.lock && bash lock.sh && git add Cargo.lock' >"$T/apptrain.sh"
printf '%s\tCargo.lock\tbash lock.sh\tlock.sh\tapptrain=apptrain.sh\tbash lock.sh\n' "$T/sample-runtime" >"$GENERATED_TABLE"
out=$(python3 -I "$D/bin/main-ops/generated_files.py" verify "$T/sample-runtime" 2>&1)
chk $? 0 "the declared lock file is verified ($out)"

out=$(claim sample-runtime CARD-A "Cargo.lock,src/a.rs")
chk $? 0 "first card claims ($out)"
out=$(claim sample-runtime CARD-B "Cargo.lock,src/b.rs")
chk $? 0 "only Cargo.lock shared = no wait ($out)"
chk "$(awk -F'\t' '$1=="CARD-B" && $3=="Cargo.lock"' "$T/state/CLAIMS.tsv" | wc -l)" 1 "Cargo.lock stays in the card's files"
out=$(cg overlap CARD-C --repo "$T/sample-runtime" --files Cargo.lock)
chk $? 0 "overlap verb agrees ($out)"
out=$(claim sample-runtime CARD-C "Cargo.lock,src/a.rs")
chk $? 5 "Cargo.lock and a source file shared = wait"
chk "$out" "WAIT overlap src/a.rs held by CARD-A (did-unlanded)" "the wait names the source file"

claim sample-runtime CARD-D "bun.lock,crates/x/Cargo.lock" >/dev/null
out=$(claim sample-runtime CARD-E bun.lock)
chk $? 5 "bun.lock: no road makes it anew, still waits ($out)"
out=$(claim sample-runtime CARD-E crates/x/Cargo.lock)
chk $? 5 "nested Cargo.lock: not made anew, still waits ($out)"
claim otherrepo CARD-F Cargo.lock >/dev/null
out=$(claim otherrepo CARD-G Cargo.lock)
chk $? 5 "other repo: Cargo.lock still waits ($out)"

echo "PASS=$P FAIL=$F"
[ "$F" = 0 ]
