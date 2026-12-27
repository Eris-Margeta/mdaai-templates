#!/bin/bash
# test-cardgate-generated.sh
set -uo pipefail
D=${CARDGATE_TEST_D:-$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)}
T=$(mktemp -d "${TMPDIR:-/tmp}/cgen.XXXX")
trap 'rm -rf "$T"' EXIT
export CARDGATE_ROOT=$T/state CARDGATE_WORKERS=$T/workers CARDGATE_OWNCHECK_LINKS=$T/none
export GENERATED_TABLE=$T/table.tsv GENERATED_HQ=$T/hq GENERATED_INBOX=$T/inbox.tsv GENERATED_BG=$T/bg
mkdir -p "$T/state" "$T/workers" "$T/hq"
: >"$GENERATED_INBOX"
: >"$T/bg.calls"
printf '#!/bin/bash\necho "$*" >>"%s/bg.calls"\n' "$T" >"$T/bg"
chmod +x "$T/bg"
P=0 F=0
chk() { if [ "$1" = "$2" ]; then
  P=$((P + 1))
  echo "ok   $3"
else
  F=$((F + 1))
  echo "FAIL $3 (got '$1' want '$2')"
fi; }
has() { case "$1" in *"$2"*) chk 0 0 "$3" ;; *) chk "$1" "*$2*" "$3" ;; esac; }
gen() { python3 -I "$D/bin/main-ops/generated_files.py" "$@" 2>&1; }
cg() { python3 -I "$D/bin/main-ops/cardgate.py" "$@" 2>&1; }
N=0
share() {
  N=$((N + 1))
  cg claim "HOLD$N" --lane claude --repo "$1" --files "$2" --no-dedupe --status running >/dev/null
  out=$(cg claim "NEXT$N" --lane claude --repo "$1" --files "${3:-$2}" --no-dedupe)
  rc=$?
  cg release "HOLD$N" DIDNT >/dev/null
  cg release "NEXT$N" DIDNT >/dev/null
}
commit() {
  git -C "$1" add -A
  git -C "$1" -c user.name=t -c user.email=t@t.invalid commit -qm "${2:-change}"
}
row() { printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$@"; }
lines() { grep -c . "$1" 2>/dev/null || true; }

A=$T/alpha B=$T/beta
git init -q "$A"
git init -q "$B"
cat >"$A/lock.sh" <<'S'
# one line per dependency: the version it had, else 9
while read -r d; do grep "^$d " Cargo.lock 2>/dev/null || echo "$d 9"; done <deps >new.tmp
mv new.tmp Cargo.lock
S
mkdir -p "$A/src" "$B/spec/build" "$B/src"
echo a >"$A/deps"
echo "a 1" >"$A/Cargo.lock"
echo x >"$A/src/a.rs"
commit "$A"
printf 'a\nb\n' >"$A/deps"
printf 'a 1\nb 9\n' >"$A/Cargo.lock"
commit "$A"
echo 'mkdir -p spec/build; echo "{\"n\": $(ls src | wc -l)}" >spec/build/coverage.json' >"$B/cover.sh"
echo x >"$B/src/a.rs"
(cd "$B" && bash cover.sh)
commit "$B"
printf '# bash lock.sh\ngit checkout --ours Cargo.lock\nbash lock.sh && git add Cargo.lock\n' >"$T/hq/train.sh"
echo 'bash cover.sh && git add spec/build/coverage.json' >"$T/hq/road.sh"
LOCK=$(row "$A" Cargo.lock "bash lock.sh" lock.sh train=train.sh "bash lock.sh")
COV=$(row "$B" spec/build/coverage.json "bash cover.sh" cover.sh road=road.sh "bash cover.sh")

share "$A" Cargo.lock
chk "$rc $out" "5 WAIT overlap Cargo.lock held by HOLD1 (running)" "nobody declared it = wait, as before"
chk "$(lines "$GENERATED_INBOX")" 0 "and no inbox line: nothing is declared"

printf '%s\n%s\n' "$LOCK" "$COV" >"$GENERATED_TABLE"
share "$A" Cargo.lock
chk $rc 5 "declared, never verified = wait"
out=$(gen verify "$A")
chk $? 0 "verify: a lock file that keeps its versions ($out)"
out=$(gen verify "$B")
chk $? 0 "verify: a file made from nothing ($out)"
share "$A" "Cargo.lock,src/a.rs" "Cargo.lock,src/b.rs"
chk $rc 0 "Cargo.lock: declaration, stamp and road = no wait ($out)"
share "$B" "spec/build/coverage.json,src/a.rs" "spec/build/coverage.json,src/b.rs"
chk $rc 0 "coverage.json: declaration, stamp and road = no wait ($out)"
share "$A" "Cargo.lock,src/a.rs"
has "$rc $out" "5 WAIT overlap src/a.rs held by" "a generated and a source file shared = wait, named by the source file"
share "$B" "spec/build/coverage.json" "spec/build/"
chk $rc 5 "a claim on the whole folder = wait"
git -C "$A" worktree add -q "$T/wt" -b card/x
share "$T/wt" Cargo.lock
chk $rc 0 "the same from a card worktree with another folder name"

: >"$GENERATED_INBOX"
printf 'a 1\nb 8\n' >"$A/Cargo.lock"
commit "$A"
share "$A" Cargo.lock
chk $rc 0 "a landing changed only the generated file = still no wait"
out=$(gen check "$A")
chk $? 0 "check: the command explains the new content"
printf 'a 1\nb 8\nzz 1\n' >"$A/Cargo.lock"
commit "$A"
out=$(gen check "$A")
chk $? 1 "check: a difference the command does not explain is red ($out)"
git -C "$A" reset -q --hard HEAD~1

echo '# version 2' >>"$A/lock.sh"
commit "$A"
share "$A" Cargo.lock
chk $rc 5 "a changed generator = wait"
share "$A" Cargo.lock
chk $rc 5 "and still"
chk "$(lines "$GENERATED_INBOX")" 1 "one inbox line, not one per card"
has "$(cat "$GENERATED_INBOX")" "$A wait again: changed since it was verified: tools" "it names the project and the reason"
chk "$(lines "$T/bg.calls")" 0 "no claim and no DIDNT starts a verify"
cg claim LANDS --lane claude --repo "$A" --files src/z.rs --no-dedupe >/dev/null
cg release LANDS LANDED >/dev/null
cg release LANDS LANDED >/dev/null
chk "$(lines "$T/bg.calls")" 1 "the landing starts it, once for a row of landings"
has "$(cat "$T/bg.calls")" "generated-alpha -- python3 -I" "as a job of its own"
out=$(gen refresh "$A")
chk $? 0 "refresh is green ($out)"
share "$A" Cargo.lock
chk $rc 0 "then no wait again"
has "$(gen refresh "$A")" "the stamp is valid" "refresh does nothing when the stamp is valid"
rm -f "$T/state/generated/alpha/refresh.started"
: >"$T/bg.calls"
cg release LANDS LANDED >/dev/null
chk "$(lines "$T/bg.calls")" 0 "a landing with valid stamps starts nothing"

sed -i 's/^bash lock.sh.*/bash lock.sh --new \&\& git add Cargo.lock/' "$T/hq/train.sh"
share "$A" Cargo.lock
chk $rc 5 "the step of the road changed = wait"
gen verify "$A" >/dev/null
share "$A" Cargo.lock
chk $rc 0 "until it is verified"
sed -i '/^bash lock.sh/d' "$T/hq/train.sh"
share "$A" Cargo.lock
chk $rc 5 "the road does not run the command (a comment does not count) = wait"
out=$(gen verify "$A")
chk $? 1 "and verify gives no stamp ($out)"
echo 'bash lock.sh' >"$T/hq/train.sh"
gen verify "$A" >/dev/null
share "$A" Cargo.lock
chk $rc 0 "the road runs it again = no wait"
row "$A" Cargo.lock "bash lock.sh" lock.sh - "bash lock.sh" >"$GENERATED_TABLE"
share "$A" Cargo.lock
chk $rc 5 "no road named = wait"
row "$A" Cargo.lock "bash  lock.sh" lock.sh train=train.sh "bash lock.sh" >"$GENERATED_TABLE"
share "$A" Cargo.lock
chk $rc 5 "another declaration than the verified one = wait"
echo "broken line" >"$GENERATED_TABLE"
share "$A" Cargo.lock
chk $rc 5 "a table that cannot be read = wait"

bad() {
  row "$B" spec/build/coverage.json "$1" cover.sh road=road.sh "bash cover.sh" >"$GENERATED_TABLE"
  out=$(gen verify "$B")
  chk $? 1 "$3"
  has "$out" "$2" "  and says so"
  share "$B" spec/build/coverage.json
  chk $rc 5 "  and the card waits"
}
bad true "does not write the file" "verify: a command that writes nothing"
bad "echo 1 >spec/build/coverage.json" "gives another file" "verify: a command that gives another file"
bad "[ -f spec/build/coverage.json ] || echo 1 >spec/build/coverage.json" "gives another file" "verify: a command that leaves an old file as it is"
bad "bash cover.sh; echo y >src/a.rs" "also changes src/a.rs" "verify: a command that changes a source file"
bad "bash cover.sh; exit 3" "rc 3" "verify: a command that fails"
GENERATED_TIMEOUT=1 bad "sleep 30" "longer than 1 s" "verify: a command that does not end"
chk "$(git -C "$B" status --porcelain)" "" "the project itself is never written to"

printf 'spec/build/coverage.json\tbash cover.sh\tcover.sh\troad=road.sh\tbash cover.sh\n' >"$B/.mdaai-generated.tsv"
commit "$B"
gen verify "$B" >/dev/null
share "$B" spec/build/coverage.json
chk $rc 0 "declared in the project itself = no wait ($out)"

printf 'project\trepo\nbeta\tx/beta\ngone\tx/gone\n' >"$T/repos.tsv"
echo '{}' >"$B/bun.lock"
commit "$B"
row "$A" Cargo.lock "bash lock.sh" lock.sh train=train.sh "bash lock.sh" >"$GENERATED_TABLE"
out=$(GENERATED_REPOS=$T/repos.tsv GENERATED_CLONES=$T gen list)
has "$out" $'declared\tspec/build/coverage.json\tno wait' "list: a declared file"
has "$out" $'NOT declared\tbun.lock' "list: a lock file nobody declared"
has "$out" $'gone\tno local clone' "list: a project without a clone"
has "$out" $'alpha\t' "list: a project only the table names"

names=$(grep -v '^#' "$D/state/rules/GENERATED-FILES.tsv" | cut -f1 | xargs -n1 basename)
for n in $names; do
  python3 - "$D/bin/main-ops/cardgate.py" "$D/bin/main-ops/generated_files.py" "$n" <<'S'
import ast, sys
rule = {"live_overlap", "generated_mod", "generated_free", "cmd_claim", "cmd_release"}
gate = [x for x in ast.parse(open(sys.argv[1]).read()).body if getattr(x, "name", "") in rule]
assert len(gate) == len(rule)
for part in [*gate, ast.parse(open(sys.argv[2]).read())]:
    for x in ast.walk(part):
        if isinstance(x, ast.Constant) and x.value == sys.argv[3]:
            sys.exit(1)
S
  chk $? 0 "no name of a project of the table in the rule"
done
chk "$(grep -c REMADE_ON_LAND "$D/bin/main-ops/cardgate.py")" 0 "the old table of names is gone"

echo "PASS=$P FAIL=$F"
[ "$F" = 0 ]
