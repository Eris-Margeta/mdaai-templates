#!/bin/bash
# test-cutgate-policyfile.sh
set -uo pipefail
CG=$(dirname "$(readlink -f "$0")")/cutgate.py
T=$(mktemp -d "${TMPDIR:-/tmp}/test-policyfile.XXXXXX")
trap 'rm -rf "$T"' EXIT
fail=0
ok() { echo "PASS $1"; }
no() {
  echo "FAIL $1"
  fail=1
}

mkrepo() {
  git init -q -b main "$1"
  local f
  for f in scripts/verify-policy.json src/old.zig src/inline_all_test.zig src/x/a.zig \
    src/parts/alpha/store.zig src/parts/alpha/store_test.zig; do
    mkdir -p "$1/$(dirname "$f")"
    echo x >"$1/$f"
  done
  git -C "$1" add -A
  git -C "$1" -c user.name=t -c user.email=t@t.invalid commit -qm base
}
mkrepo "$T/exampledb"
mkrepo "$T/other"
mkdir -p "$T/notgit" "$T/workers"
export CUTGATE_WORKERS=$T/workers DUP_OK=1
export CUTGATE_REPOS="{\"exampledb\":{\"path\":\"$T/exampledb\",\"ref\":\"refs/heads/main\",\"fetch\":null,\"slug\":null,\"match\":[\"exampledb\"]}}"

run() {
  printf '# %s (sonnet) planted card\nROLE: worker\nREPO: %s\nFILES: %s\n%s\nTEST: `git diff --check`\n' \
    "$1" "$2" "$3" "${4:-}" >"$T/$1.md"
  out=$(python3 -I "$CG" briefcheck "$T/$1.md" 2>&1)
}
refused() { grep -q 'WHY:POLICY-FILE' <<<"$out" && ok "$1" || no "$1: $out"; }
free() { grep -q 'POLICY-FILE\|Traceback' <<<"$out" && no "$1: $out" || ok "$1"; }

run W1-NEW "$T/exampledb" "src/storage/new.zig"
refused new-file-refused
line=$(grep 'WHY:POLICY-FILE' <<<"$out")
grep -q 'src/storage/new.zig' <<<"$line" && grep -q 'add scripts/verify-policy.json to FILES' <<<"$line" &&
  grep -q 'python3 scripts/check_boundaries.py' <<<"$line" && ok line-says-what-to-add || no "line-says-what-to-add: $line"
run W1-WITH "$T/exampledb" "src/storage/new.zig scripts/verify-policy.json"
free with-policy-free
run W1-OLD "$T/exampledb" "src/old.zig"
free existing-file-free
run W1-OTHER "$T/other" "src/storage/new.zig"
free other-repo-free
run W1-PAT "$T/exampledb" "src/y/**"
free pattern-without-new-free
run W1-PATNEW "$T/exampledb" "src/y/**" "NEW: src/y/** (new)"
refused pattern-new-refused
run W1-BASE "$T/exampledb" "src/storage/new.zig" "WORKTREE: /nowhere (branch card/W1-BASE, base nosuchref)"
free unknown-base-no-refusal
[ "$(grep -c '^WARN W1-BASE: policy-file' <<<"$out")" = 1 ] && ok unknown-base-one-warning || no "unknown-base-one-warning: $out"
git -C "$T/exampledb" checkout -qb stacked
echo x >"$T/exampledb/src/stacked.zig"
git -C "$T/exampledb" add -A
git -C "$T/exampledb" -c user.name=t -c user.email=t@t.invalid commit -qm stacked
git -C "$T/exampledb" checkout -q main
run W1-STACK "$T/exampledb" "src/stacked.zig" "WORKTREE: /nowhere (branch card/W1-STACK, base stacked)"
free file-on-named-base-free
CUTGATE_REPOS="{\"exampledb\":{\"path\":\"$T/notgit\",\"ref\":\"refs/heads/main\",\"fetch\":null,\"slug\":null}}"
run W1-NOGIT exampledb "src/storage/new.zig"
free git-cannot-answer-no-refusal
[ "$(grep -c '^WARN W1-NOGIT: policy-file' <<<"$out")" = 1 ] && ok git-cannot-answer-one-warning || no "git-cannot-answer-one-warning: $out"
CUTGATE_REPOS="{\"exampledb\":{\"path\":\"$T/exampledb\",\"ref\":\"refs/heads/main\",\"fetch\":null,\"slug\":null}}"

run W9999-CARD935305 "$T/exampledb" "src/storage/replica_table.zig src/storage/head_statement.zig src/inline_all_test.zig" \
  "NEW: src/storage/replica_table.zig src/storage/head_statement.zig
TESTFILES: none here, scripts/verify-policy.json is written by W9999-CARD935309, which closes the train"
refused case-policy-missing-1
run W9999-CARD935307 "$T/exampledb" "src/parts/alpha/derived_builder.zig src/parts/alpha/store.zig src/parts/alpha/store_test.zig" \
  "NEW: src/parts/alpha/derived_builder.zig
TESTFILES: none here, scripts/verify-policy.json is written by W9999-CARD935309, which closes the train"
refused case-policy-missing-2

[ $fail = 0 ] && echo ALL-PASS || echo SOME-FAIL
exit $fail
