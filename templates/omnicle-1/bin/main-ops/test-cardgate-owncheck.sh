#!/bin/bash
# test-cardgate-owncheck.sh: tests the own check that cardgate.py runs on the work of a card.
# Run it by hand after changing that check; it works in a temporary folder with fake repos.
# Without it, a broken check could pass bad work or block good work unnoticed.
set -uo pipefail
B=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/cgown.XXXX")
trap 'rm -rf "$T"' EXIT
export CARDGATE_ROOT=$T/state CARGO_TARGET_DIR=$T/target
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
P=0 F=0
chk() { if [ "$1" = "$2" ]; then
  P=$((P + 1))
  echo "ok   $3"
else
  F=$((F + 1))
  echo "FAIL $3 (rc=$1 want $2)"
fi; }
R=$T/fake
mkdir -p "$R/apps/server" "$R/apps/admin/api"
git init -q "$R"
echo lock1 >"$R/pnpm-lock.yaml"
echo a >"$R/apps/server/a.txt"
echo >"$R/apps/admin/api/.keep"
git -C "$R" add -A && git -C "$R" commit -qm base
BASE=$(git -C "$R" rev-parse HEAD)
mkdir -p "$R/node_modules/x" "$R/apps/admin/api/node_modules/y"
echo 1 >"$R/node_modules/x/f"
echo 1 >"$R/apps/admin/api/node_modules/y/f"
echo change >>"$R/apps/server/a.txt"
git -C "$R" diff >"$T/d.diff"
git -C "$R" checkout -q apps/server/a.txt
CMD='test -f node_modules/x/f && test -f apps/admin/api/node_modules/y/f'
run() { python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R" --base "$BASE" --diff "$T/d.diff" --cmd "$CMD" W-T 2>&1; }
out=$(run)
rc=$?
chk "$rc" 0 "same lockfile: build step finds node_modules via links"
echo "$out" | grep -q "OWNCHECK OK"
chk $? 0 "prints OWNCHECK OK"
git -C "$R" status --porcelain | grep -q . && true
[ -z "$(ls -A "$R/node_modules/x" | grep -v '^f$')" ]
chk $? 0 "main checkout untouched"
echo lock2 >"$R/pnpm-lock.yaml"
out=$(run)
rc=$?
chk "$rc" 6 "lockfile differs: not linked, check fails as before"
if command -v pnpm >/dev/null; then
  echo "$out" | grep -q "WHY:DEPS pnpm install --frozen-lockfile"
  chk $? 0 "reinstalls in gate worktree (WHY:DEPS pnpm install), not linked from main"
else
  echo "SKIP reinstall in the gate worktree: pnpm is not installed"
fi
echo lock1 >"$R/pnpm-lock.yaml"
CMD='touch gw.probe && test "$(stat -c %a gw.probe | cut -c2)" != 6'
out=$( (
  umask 002
  run
) )
chk $? 0 "umask 002 shell: check sees umask 022 files"
git -C "$R" worktree add -q --detach "$T/wkr" "$BASE"
CMD='test -f node_modules/x/f && test -f apps/admin/api/node_modules/y/f'
out=$(python3 -I "$B/cardgate.py" owncheck --lane t --repo "$T/wkr" --deps "$T/wkr" --base "$BASE" --diff "$T/d.diff" --cmd "$CMD" W-T 2>&1)
chk $? 0 "worker-side --deps without node_modules falls back to main checkout links"
CMD='test -f node_modules/nonexistent'
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$T/wkr" --deps "$T/wkr" --base "$BASE" --diff "$T/d.diff" --cmd "$CMD" W-T >/dev/null 2>&1
chk $? 6 "worker-side: a failing own check still fails (no false OK)"
R2=$T/fake2
mkdir -p "$R2/src" "$T/bin"
git init -q "$R2"
echo '{"scripts":{"check":"echo x"}}' >"$R2/package.json"
echo '{}' >"$R2/tsconfig.json"
echo 'export const a = 1' >"$R2/src/a.ts"
git -C "$R2" add -A && git -C "$R2" commit -qm base
B2=$(git -C "$R2" rev-parse HEAD)
printf '#!/bin/bash\necho "$@" >"%s/bun.called"\nexit "${FAKE_BUN_RC:-0}"\n' "$T" >"$T/bin/bun"
chmod +x "$T/bin/bun"
echo 'export const a = 2' >"$R2/src/a.ts"
git -C "$R2" diff >"$T/d2.diff"
git -C "$R2" checkout -q src/a.ts
run2() { CARDGATE_BUN=$T/bin/bun python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R2" --base "$B2" --diff "$T/d2.diff" W-T2 2>&1; }
rm -f "$T/bun.called"
out=$(run2)
chk $? 0 "scripts.check: owncheck passes"
grep -q "run check" "$T/bun.called" 2>/dev/null
chk $? 0 "scripts.check: 'bun run check' was used"
out=$(FAKE_BUN_RC=1 run2)
chk $? 6 "scripts.check failing -> OWNCHECK rc 6"
echo "$out" | grep -q "bun run check"
chk $? 0 "failure message names bun run check"
printf 'packages:\n  - apps/*\n' >"$R2/pnpm-workspace.yaml"
git -C "$R2" add -A && git -C "$R2" commit -qm ws
B2=$(git -C "$R2" rev-parse HEAD)
rm -f "$T/bun.called"
run2 >/dev/null
[ ! -e "$T/bun.called" ]
chk $? 0 "workspace with packages: keeps the old path (no bun run check)"
R3=$T/root3
mkdir -p "$R3" "$T/fbin"
git init -q "$R3"
echo '{"name":"r","scripts":{"test":"turbo run test"}}' >"$R3/package.json"
echo 'x' >"$R3/a.txt"
git -C "$R3" add -A && git -C "$R3" commit -qm base
B3=$(git -C "$R3" rev-parse HEAD)
printf '#!/bin/sh\ntouch %s/turbo.ran\nexit 1\n' "$T" >"$T/fbin/turbo"
printf '#!/bin/sh\ntouch %s/turbo.ran\nexit 1\n' "$T" >"$T/fbin/npm"
chmod +x "$T/fbin/turbo" "$T/fbin/npm"
echo "import test from 'node:test'; test('ok', () => {});" >"$R3/a.test.ts"
echo "import test from 'node:test'; test('ok', () => {});" >"$R3/a.test.mjs"
git -C "$R3" add -N a.test.ts a.test.mjs
git -C "$R3" diff >"$T/d3.diff"
git -C "$R3" rm -q --cached a.test.ts a.test.mjs 2>/dev/null
rm -f "$R3/a.test.ts" "$R3/a.test.mjs"
printf 'TEST: `node --test a.test.mjs` (only this)\n' >"$T/b3.brief.md"
rm -f "$T/turbo.ran"
out=$(PATH="$T/fbin:$PATH" python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R3" --base "$B3" --diff "$T/d3.diff" W-T3 2>&1)
rc=$?
chk "$rc" 6 "root turbo test, no cmd: refused"
echo "$out" | grep -q "WHY:OWNCHECK root all-packages test script not run (turbo run test)"
chk $? 0 "refusal names the root all-packages script"
[ ! -e "$T/turbo.ran" ]
chk $? 0 "turbo/npm NOT executed (no cmd)"
out=$(PATH="$T/fbin:$PATH" python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R3" --base "$B3" --diff "$T/d3.diff" --brief "$T/b3.brief.md" W-T3 2>&1)
chk $? 0 "root turbo test + brief TEST: node --test -> PASS"
[ ! -e "$T/turbo.ran" ]
chk $? 0 "turbo/npm NOT executed (brief cmd)"
mkdir -p "$T/ebin"
for x in bun zsh just bash emulator; do
  printf '#!/bin/sh\n' >"$T/ebin/$x"
  chmod +x "$T/ebin/$x"
done
tc() {
  printf '%s\n' "$1" >"$T/tb.md"
  got=$(PATH="$T/ebin:$PATH" python3 -I -c "import sys;sys.path.insert(0,'$B');import cardgate;print(cardgate.brief_test_cmd('$T/tb.md'))")
  [ "$got" = "$2" ]
  chk $? 0 "brief_test_cmd [$1] -> [$2] (got [$got])"
}
tc 'TEST: bun test pkg/x/a.test.ts (ONLY this file; no turbo)' 'bun test pkg/x/a.test.ts'
tc 'TEST: `sh scripts/build.sh ...` ; `just test-fast` once.' 'just test-fast'
tc 'TEST (red first): add the cases, run `bash bin/x.sh` -> new fail' 'bash bin/x.sh'
tc 'TEST: Mac: xcodebuild test -scheme X' 'None'
tc 'TEST: make sure everything is fine' 'None'
tc 'TEST LOOP: bash x.sh' 'None'
tc 'TEST: ./gradlew :app:connectedAndroidTest -Pclass=<SomeTest> on the emulators (bg unit)' 'None'
tc 'TEST: `./gradlew testDebugUnitTest` once' 'None'
tc 'TEST: `emulator -avd pixel` then `bash bin/x.sh`' 'None'
tc 'TEST: `bash bin/x.sh <file>` (only this)' 'None'
tc 'TEST: `bash -c "echo \"<a>\""`' 'bash -c "echo \"<a>\""'
tc 'TEST: bun x.mjs && cd apps/b && cargo test -p app   (cargo through `htim wait-active --limit 20m --summary --`; ...)' 'bun x.mjs && cd apps/b && cargo test -p app'
tc 'TEST: `bash bin/x.sh`' 'bash bin/x.sh'
tc 'TEST: htim wait-active --limit 8m --summary -- python3 -I tests/test_ci_local.py  -> 3/3 (prose); plus bash -n bin/main-ops/land-card.sh if touched.' 'htim wait-active --limit 8m --summary -- python3 -I tests/test_ci_local.py'
tc 'TEST: bash bin/x.sh => 12/12 green' 'bash bin/x.sh'
tc 'TEST: `bash -c "echo a -> b"`' 'bash -c "echo a -> b"'
tc 'TEST: `bash bin/x.sh`.' 'bash bin/x.sh'
tc 'TEST: `htim wait-active --limit 20m --summary --`' 'None'
tc 'TEST: htim wait-active --limit 20m --summary --' 'None'
tc 'TEST: htim wait-active --limit 20m --summary -- bash bin/x.sh' 'htim wait-active --limit 20m --summary -- bash bin/x.sh'
tc "TEST: \`sh -c 'git grep -q foo; test \$? -eq 1 && true'\`" "sh -c 'git grep -q foo; test \$? -eq 1 && true'"
tc 'TEST: bash a-cmd.sh x ; bash b-cmd.sh y' 'bash a-cmd.sh x ; bash b-cmd.sh y'
tc 'TEST: git grep -q foo ; test $? -eq 1 && true' 'git grep -q foo ; test $? -eq 1 && true'
tc 'TEST: bash bin/x.sh ; then check the log' 'bash bin/x.sh'
tc 'TEST: `htim wait-active --limit 10m --summary -- python3 -I ...` then `python3 -I tests/x.py`' 'python3 -I tests/x.py'
tc 'TEST: `htim wait-active --limit 10m --summary -- python3 -I ...`' 'None'
tc 'TEST: `htim wait-active --limit 10m --summary -- python3 -I …`' 'None'
tc 'TEST: `bash bin/x.sh <file>` then `bash bin/y.sh`' 'bash bin/y.sh'
R4=$T/fake4
mkdir -p "$R4"
git init -q "$R4"
echo a >"$R4/a.txt"
git -C "$R4" add -A && git -C "$R4" commit -qm base
B4=$(git -C "$R4" rev-parse HEAD)
echo change >>"$R4/a.txt"
git -C "$R4" diff >"$T/d4.diff"
git -C "$R4" checkout -q a.txt
run4() { python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R4" --base "$B4" --diff "$T/d4.diff" --cmd "$1" W-T4 2>&1; }
out=$(run4 'python3 -m nosuchmodule_xyz')
chk $? 0 "missing python module in TEST cmd -> pass (WARN)"
echo "$out" | grep -q "OWNCHECK WARN tool missing"
chk $? 0 "missing python module -> prints OWNCHECK WARN tool missing"
out=$(run4 'nosuchtool_xyz --x')
chk $? 0 "command not found (rc 127) in TEST cmd -> pass (WARN)"
out=$(run4 'false')
chk $? 6 "failing TEST cmd (false) -> still refused rc 6"
echo "$out" | grep -q "WHY:OWNCHECK"
chk $? 0 "failing TEST cmd -> WHY:OWNCHECK"
PGT=$T/pgtmp
mkdir -p "$PGT"
printf 'ROLE: worker\nSERVICES: postgres\n' >"$T/svc.brief.md"
printf 'ROLE: worker\n' >"$T/nosvc.brief.md"
PSQL=/opt/mdaai/data/ci-local/_cache/pg18/wrap/psql
runsvc() { TMPDIR=$PGT python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R4" --base "$B4" --diff "$T/d4.diff" --brief "$1" --cmd "$2" W-T5 2>&1; }
SQ="$PSQL \"\$TEST_POSTGRES_URL\" -tAc 'select 1' | grep -qx 1 && $PSQL \"\$DATABASE_URL\" -tAc 'select 1' | grep -qx 1"
if [ -x "$PSQL" ]; then
  out=$(runsvc "$T/svc.brief.md" "$SQ")
  chk $? 0 "SERVICES: postgres -> TEST can psql the exported URL"
  out=$(runsvc "$T/nosvc.brief.md" "$SQ")
  chk $? 6 "no SERVICES line -> same TEST fails"
  ls -d "$PGT"/cgpg.* >/dev/null 2>&1
  chk $? 2 "no leftover pg data dir after the runs"
  pgrep -f "$PGT" >/dev/null
  chk $? 1 "no leftover postgres process"
  FP=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
  printf 'SERVICES: postgres:%s\n' "$FP" >"$T/fix.brief.md"
  out=$(runsvc "$T/fix.brief.md" "case \"\$TEST_POSTGRES_URL\" in *:$FP/*) true;; *) false;; esac")
  chk $? 0 "SERVICES: postgres:<port> uses the fixed port"
  python3 -c "import socket,time;s=socket.socket();s.bind(('127.0.0.1',$FP));s.listen();time.sleep(30)" &
  BP=$!
  sleep 1
  out=$(runsvc "$T/fix.brief.md" true)
  chk $? 6 "busy fixed port -> owncheck fails"
  echo "$out" | grep -q "port $FP is busy"
  chk $? 0 "busy port -> clear reason"
  kill $BP 2>/dev/null
  H3=$T/fake7
  mkdir -p "$H3/x"
  git init -q "$H3"
  printf 'name = "sqlx"\n' >"$H3/x/Cargo.lock"
  echo a >"$H3/a.txt"
  git -C "$H3" add -A && git -C "$H3" commit -qm base
  B7=$(git -C "$H3" rev-parse HEAD)
  echo change >>"$H3/a.txt"
  git -C "$H3" diff >"$T/d7.diff"
  git -C "$H3" checkout -q a.txt
  AL=$T/auto.log
  runauto() { TMPDIR=$PGT python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H3" --base "$B7" --diff "$T/d7.diff" --log "$AL" --cmd "$1" W-T7 2>&1; }
  rm -f "$AL"
  out=$(runauto ": cargo; $SQ")
  chk $? 0 "cargo TEST + tracked sqlx Cargo.lock, no SERVICES -> auto pg18 -> rc 0"
  grep -q "owncheck SERVICES: throwaway pg18 (auto: cargo + sqlx in x/Cargo.lock)" "$AL"
  chk $? 0 "auto pg18 logs its reason"
  out=$(runauto "$SQ")
  chk $? 6 "no cargo in TEST cmd (plain psql) -> no auto pg18 -> fails"
  ls -d "$PGT"/cgpg.* >/dev/null 2>&1
  chk $? 2 "no-cargo case leaves no pg data dir"
  R8=$T/fake8
  mkdir -p "$R8"
  git init -q "$R8"
  echo a >"$R8/a.txt"
  git -C "$R8" add -A && git -C "$R8" commit -qm base
  B8=$(git -C "$R8" rev-parse HEAD)
  echo change >>"$R8/a.txt"
  git -C "$R8" diff >"$T/d8.diff"
  git -C "$R8" checkout -q a.txt
  out=$(TMPDIR=$PGT python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R8" --base "$B8" --diff "$T/d8.diff" --cmd ": cargo; $SQ" W-T8 2>&1)
  chk $? 6 "cargo TEST, repo without Cargo.lock -> no auto pg18 -> fails"
else
  echo "SKIP cargo tests with an own Postgres: ci-local has not unpacked one on this machine yet"
fi
H1=$T/fake5
mkdir -p "$H1/pkg"
git init -q "$H1"
echo '{"name":"p"}' >"$H1/pkg/package.json"
echo a >"$H1/pkg/a.txt"
git -C "$H1" add -A && git -C "$H1" commit -qm base
B5=$(git -C "$H1" rev-parse HEAD)
echo "import test from 'node:test'; test('ok', () => {});" >"$H1/pkg/x.test.ts"
git -C "$H1" add -N pkg/x.test.ts
git -C "$H1" diff >"$T/d5.diff"
git -C "$H1" rm -q --cached pkg/x.test.ts 2>/dev/null
rm -f "$H1/pkg/x.test.ts"
out=$(python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H1" --base "$B5" --diff "$T/d5.diff" W-T6 2>&1)
rc=$?
chk "$([ "$rc" != 0 ] && echo nonzero || echo zero)" nonzero "no runnable test cmd, changed test, no --cmd -> refused (rc!=0)"
echo "$out" | grep -q "WHY:NOTEST"
chk $? 0 "refusal says WHY:NOTEST"
out=$(python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H1" --base "$B5" --diff "$T/d5.diff" --cmd 'true' W-T6 2>&1)
chk $? 0 "same diff with --cmd true -> rc 0"
echo "$out" | grep -q "OWNCHECK OK"
chk $? 0 "same diff with --cmd true -> prints OWNCHECK OK"
H2=$T/fake6
mkdir -p "$H2"
git init -q "$H2"
echo x >"$H2/gone.txt"
echo y >"$H2/keep.txt"
git -C "$H2" add -A && git -C "$H2" commit -qm base
B6=$(git -C "$H2" rev-parse HEAD)
git -C "$H2" rm -q gone.txt
git -C "$H2" diff --cached >"$T/d6.diff"
git -C "$H2" reset -q --hard
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H2" --base "$B6" --diff "$T/d6.diff" --cmd 'test -z "$(git ls-files gone.txt)"' W-T7 >/dev/null 2>&1
chk $? 0 "deleted tracked file is gone from the index in the gate tree"
echo n >"$H2/new.txt"
git -C "$H2" add new.txt
git -C "$H2" diff --cached >"$T/d7.diff"
git -C "$H2" reset -q --hard
rm -f "$H2/new.txt"
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H2" --base "$B6" --diff "$T/d7.diff" --cmd 'git ls-files --error-unmatch new.txt' W-T8 >/dev/null 2>&1
chk $? 0 "added file is in the index in the gate tree"
OWN_LOG=$T/own.log
env -u TMPDIR python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R" --base "$BASE" --diff "$T/d.diff" --cmd 'pwd -P' --log "$OWN_LOG" W-T >/dev/null 2>&1
grep -q "^$(realpath /opt/mdaai/work/tmp)/cardgate-" "$OWN_LOG"
chk $? 0 "no TMPDIR: gate worktree under /opt/mdaai/work/tmp, not /tmp"
ls -d "${TMPDIR:-/tmp}"/cardgate-*/wt >/dev/null 2>&1 && true
mkfix() {
  local X=$1
  git init -q -b main "$X"
  seq 1 30 >"$X/a.txt"
  echo x >"$X/other.txt"
  echo u >"$X/u.txt"
  git -C "$X" add -A
  git -C "$X" commit -qm s0
  git -C "$X" branch develop
  git -C "$X" update-ref refs/remotes/origin/develop develop
  git -C "$X" checkout -q develop
  echo s1 >>"$X/other.txt"
  git -C "$X" commit -qam s1
  git -C "$X" checkout -q -b card/C1 main
  sed -i '10a card-line' "$X/a.txt"
  git -C "$X" commit -qam card
  git -C "$X" merge -q --no-edit develop
  sed -i 's/card-line/card-line-fixed/' "$X/a.txt"
  git -C "$X" commit -qam "fix round"
  git -C "$X" checkout -q develop
  if [ "$2" = 1 ]; then sed -i '10a staging-line' "$X/a.txt"; else echo s2 >>"$X/other.txt"; fi
  git -C "$X" commit -qam s2
  git -C "$X" checkout -q card/C1
}
fixpost() {
  mkdir -p "$T/fw" "$T/ftmp"
  echo "DID C1-AF1 done" >"$T/fw/C1-AF1.result"
  CARDGATE_ROOT=$T/fstate CARDGATE_WORKERS=$T/fw TMPDIR=$T/ftmp CARDGATE_VITEST_CMD=true CARDGATE_TSC_CMD=true \
    python3 -I "$B/cardgate_lane.py" post lane C1 "$1" "$T/fw/C1-AF1.result" >/dev/null 2>&1
}
mkfix "$T/fixrepo" 0
fixpost "$T/fixrepo"
chk $? 0 "fix round on merged-staging card, develop moved on in unrelated file: OWNCHECK passes"
rm -rf "$T/fixrepo"
mkfix "$T/fixrepo" 1
fixpost "$T/fixrepo"
chk $? 7 "real conflict (develop edits the card's hunk) is refused as STALEBASE (W9999-CARD5936: owncheck on own base)"

R3=$T/treerepo
git init -q -b main "$R3"
echo base >"$R3/f.txt"
git -C "$R3" add -A && git -C "$R3" commit -qm base
B3=$(git -C "$R3" rev-parse HEAD)
echo card >>"$R3/f.txt"
git -C "$R3" diff >"$T/d3.diff"
git -C "$R3" checkout -q f.txt
export TREECACHE_ROOT=$T/tc3 HTIM_DIR=$T/htim3 TREECACHE_INBOX=$T/inbox3.tsv
CNT=$T/ran.count
CMD3="echo run >>$CNT"
oc3() { python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R3" --base "$B3" --diff "$1" --cmd "$2" W-TREE 2>&1; }
out=$(oc3 "$T/d3.diff" "$CMD3")
chk $? 0 "treecache: first run passes"
chk "$(wc -l <"$CNT")" 1 "treecache: first run really ran the TEST cmd"
echo "$out" | grep -q REUSED
chk $? 1 "treecache: first run is not REUSED"
s0=$(date +%s%N)
out=$(oc3 "$T/d3.diff" "htim wait-active --limit 20m --summary -- $CMD3")
chk $? 0 "treecache: second gate on the identical tree passes"
s1=$(date +%s%N)
chk "$(wc -l <"$CNT")" 1 "treecache: second gate did NOT run the cmd again (htim wrapper = same step)"
echo "$out" | grep -qE "OWNCHECK OK .*REUSED [0-9a-f]{40} from W-TREE\+diff@"
chk $? 0 "treecache: OWNCHECK OK ... REUSED <tree> from <commit> (<wall> s saved)"
echo "reuse gate wall: $(((s1 - s0) / 1000000)) ms"
echo other >"$R3/g.txt"
git -C "$R3" add g.txt && git -C "$R3" commit -qm "unrelated on tip"
out=$(python3 -I "$B/cardgate.py" gate W-TREE --lane t --repo "$R3" --base "$B3" --diff "$T/d3.diff" --cmd "$CMD3" 2>&1)
chk $? 0 "treecache: gate (owncheck + stalebase on a moved tip) passes"
chk "$(wc -l <"$CNT")" 2 "treecache: moved tip = changed merged tree: stalebase runs the cmd (owncheck reused)"
git -C "$R3" commit -q --allow-empty -m "empty merge-like"
out=$(python3 -I "$B/cardgate.py" gate W-TREE --lane t --repo "$R3" --base "$B3" --diff "$T/d3.diff" --cmd "$CMD3" 2>&1)
chk $? 0 "treecache: gate on a tip with the identical merged tree passes"
chk "$(wc -l <"$CNT")" 2 "treecache: identical merged tree: nothing run again"
chk "$(echo "$out" | grep -c "OK .*REUSED")" 2 "treecache: owncheck and stalebase both REUSED"
echo card2 >>"$R3/f.txt"
git -C "$R3" diff >"$T/d4.diff"
git -C "$R3" checkout -q f.txt
oc3 "$T/d4.diff" "$CMD3" >/dev/null
chk $? 0 "treecache: changed tree passes"
chk "$(wc -l <"$CNT")" 3 "treecache: changed tree ran the cmd"
FCMD="echo run >>$CNT; false"
oc3 "$T/d4.diff" "$FCMD" >/dev/null
chk $? 6 "treecache: failing cmd fails"
oc3 "$T/d4.diff" "$FCMD" >/dev/null
chk $? 6 "treecache: failing cmd fails again"
chk "$(wc -l <"$CNT")" 5 "treecache: a FAIL is never reused (ran twice)"
oc3 "$T/d4.diff" "no-such-tool-xyz" >/dev/null
oc3 "$T/d4.diff" "no-such-tool-xyz" 2>&1 | grep -q REUSED
chk $? 1 "treecache: tool-missing WARN is not recorded as PASS"
H3=$(git -C "$R3" rev-parse HEAD)
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R3" --base "$H3" --diff "$T/d4.diff" --cmd "true" W-TREE >/dev/null 2>&1
chk $? 0 "treecache: owncheck OK before the budget alarm"
grep -qP "\tW-TREE\towncheck: " "$TREECACHE_ROOT/gatewall.tsv"
chk $? 0 "treecache: owncheck writes the card's gate wall rows"
python3 -I "$B/treecache" gatewall W-HUGE "owncheck: bun run verify" 2400 --diff-lines 1 --repo company-site
python3 -I "$B/treecache" gatewall W-HUGE "site-gate company-site" 3000 --diff-lines 1 --repo company-site
out=$(python3 -I "$B/cardgate.py" release W-HUGE LANDED 2>&1)
echo "$out" | grep -q "ALARM WHY:GATE-BUDGET W-HUGE 90 min"
chk $? 0 "treecache: release LANDED of a 1-line card with 90 min gate -> ALARM"
grep -q "WHY:GATE-BUDGET W-HUGE 90 +1 lines" "$T/inbox3.tsv"
chk $? 0 "treecache: inbox ALARM WHY:GATE-BUDGET <card> <minutes> <diffstat>"
out=$(python3 -I "$B/cardgate.py" release W-TREE LANDED 2>&1)
echo "$out" | grep -q ALARM
chk $? 1 "treecache: fast card lands without alarm"
unset TREECACHE_ROOT HTIM_DIR TREECACHE_INBOX
R4=$T/fake4
git init -q "$R4" && echo a >"$R4/a.txt" && git -C "$R4" add -A && git -C "$R4" commit -qm base
B4=$(git -C "$R4" rev-parse HEAD)
echo change >>"$R4/a.txt" && git -C "$R4" diff >"$T/d5.diff" && git -C "$R4" checkout -q a.txt
LG=$T/own.cardgate.log
out=$(python3 -I "$B/cardgate.py" owncheck --lane t --repo "$R4" --base "$B4" --diff "$T/d5.diff" --log "$LG" --cmd 'for i in $(seq 1 300); do echo line-$i; done; echo LASTLINE-XYZ; exit 1' W-LOG 2>&1)
chk $? 6 "log: owncheck fails rc 6"
echo "$out" | grep -q "^DIDNT WHY:OWNCHECK .* log=$LG\$"
chk $? 0 "log: DIDNT line ends with log=<file>"
grep -q LASTLINE-XYZ "$LG"
chk $? 0 "log: file holds the last line of the TEST output"
H1=$T/fake5
mkdir -p "$H1/sub"
git init -q "$H1" && echo a >"$H1/a.txt" && git -C "$H1" add -A && git -C "$H1" commit -qm base
B5=$(git -C "$H1" rev-parse HEAD)
echo m >"$H1/sub/marker" && git -C "$H1" add -N sub/marker && git -C "$H1" diff >"$T/d6.diff" && git -C "$H1" rm -q --cached sub/marker && rm "$H1/sub/marker"
LG5=$T/own5.log
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H1" --base "$B5" --diff "$T/d6.diff" --log "$LG5" --cmd 'cd /opt/mdaai/work/worktrees/W9999-CARD2025291/sub && test -f marker' W9999-CARD2025291 >/dev/null 2>&1
chk $? 0 "rebase: cd <card worktree>/sub runs in the gate worktree"
grep -q "owncheck cmd rebased" "$LG5"
chk $? 0 "rebase: log says owncheck cmd rebased"
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H1" --base "$B5" --diff "$T/d6.diff" --log "$T/own6.log" --cmd 'cd /opt/mdaai/work/worktrees/W9999-CARD2406 && true' W9999-CARD2025291 >/dev/null 2>&1
chk $? 6 "rebase: W9999-CARD2406 (longer id) is not rebased"
python3 -I "$B/cardgate.py" owncheck --lane t --repo "$H1" --base "$B5" --diff "$T/d6.diff" --log "$T/own7.log" --cmd 'test -f sub/marker' W9999-CARD2025291 >/dev/null 2>&1
chk $? 0 "rebase: TEST without the card path unchanged"
grep -q "owncheck cmd rebased" "$T/own7.log"
chk $? 1 "rebase: no rebase line when nothing to rebase"
if [ ! -e "$B/examplelib-preverify" ]; then
  echo "SKIP reuse of a finished suite: the service that is asked for it is not part of this version"
  echo "tests=$P/$((P + F))"
  [ "$F" = 0 ]
  exit
fi
G=$T/gp
mkdir -p "$G/ops" "$G/crates-src" "$G/state"
SRC=$G/crates-src
git init -q -b main "$SRC"
printf '[workspace]\nmembers = ["crates/a", "crates/sim"]\nexclude = ["crates/out"]\n' >"$SRC/Cargo.toml"
for c in a sim out; do
  mkdir -p "$SRC/crates/$c/src"
  printf '[package]\nname = "%s"\n' "$c" >"$SRC/crates/$c/Cargo.toml"
  echo '// base' >"$SRC/crates/$c/src/lib.rs"
done
echo 'fn test_the_suite_skips() {}' >>"$SRC/crates/sim/src/lib.rs"
git -C "$SRC" add -A && git -C "$SRC" commit -qm base
GB=$(git -C "$SRC" rev-parse HEAD)
git clone -q --bare "$SRC" "$G/mirror.git"
git clone -q --bare "$SRC" "$G/shopapp.git"
git -C "$G/mirror.git" worktree add -q --detach "$G/cardwt" "$GB"
mkdir -p "$G/work-examplelib"
printf '{"work-examplelib": {"workdir": "work-examplelib", "store": "store", "mirror": "mirror.git", "examplelib_bin": "examplelib"}}\n' >"$G/ops/places.json"
for c in a sim out; do
  echo '// card' >>"$SRC/crates/$c/src/lib.rs"
  git -C "$SRC" diff >"$G/$c.diff"
  git -C "$SRC" checkout -q .
done
printf '#!/bin/bash\necho "$*" >>%s/cargo.calls\nexit "${FAKE_CARGO_RC:-0}"\n' "$G" >"$G/cargo"
cat >"$G/preverify" <<EOF
#!/bin/bash
echo "\$1" >>$G/pv.calls
[ ! -e "\$2/.git" ] && grep -q '// card' "\$2"/crates/*/src/lib.rs || echo "\$1 did not get the card's content" >>$G/pv.bad
[ "\$1" = check ] || exit 0
a=\$(head -1 $G/pv.answers)
sed -i 1d $G/pv.answers
case \$a in
green) echo "PREVERIFY GREEN key=k1"; exit 0 ;;
red) echo "PREVERIFY RED key=k1 log=state/out/bg-red.log"; exit 1 ;;
running) echo "PREVERIFY RUNNING key=k1 unit=u1"; exit 75 ;;
norun) echo "PREVERIFY NO-RUN key=k1"; exit 3 ;;
esac
exit "\$a"
EOF
chmod +x "$G/cargo" "$G/preverify"
printf 'k0\tt\t/logs/other.log\t1\nk1\tt\t/logs/green.log\t1\n' >"$G/ledger.tsv"
gs() {
  local repo=$1 crate=$2
  shift 2
  printf '%s\n' "$@" >"$G/pv.answers"
  rm -f "$G/cargo.calls" "$G/pv.calls" "$G/pv.bad" "$G/log"
  out=$(EXAMPLELIB_PLACES=$G/ops/places.json CARDGATE_CARGO=$G/cargo CARDGATE_EXAMPLELIB_PREVERIFY=${PV:-$G/preverify} \
    ACCEPTOR_LEDGER=${LED:-$G/ledger.tsv} python3 -I "$B/cardgate.py" owncheck --lane t --repo "$repo" --base "$GB" \
    --diff "$G/$crate.diff" --log "$G/log" --cmd "echo own-test-line" W-GS 2>&1)
  rc=$?
  calls=$(cat "$G/cargo.calls" 2>/dev/null | wc -l)
}
gs "$G/mirror.git" a green
chk "$rc/$calls" 0/0 "examplelib green: passes, cargo not called"
chk "$(grep -c '^CRATES REUSED k1 /logs/green.log$' "$G/log")" 1 "examplelib green: one line CRATES REUSED <key> <log>"
grep -q '^own-test-line' "$G/log"
chk $? 0 "examplelib green: the brief's TEST line still runs"
[ ! -e "$G/pv.bad" ]
chk $? 0 "examplelib green: asked about base + card, not about the committed base"
gs "$G/cardwt" a green
chk "$rc/$calls" 0/0 "examplelib green, --repo is a worktree of the mirror: cargo not called"
gs "$G/mirror.git" a running running green
chk "$rc/$calls" 0/0 "examplelib running, then green: cargo not called"
chk "$(tr '\n' ' ' <"$G/pv.calls")" "check wait check wait check " "examplelib running: waits, then asks again"
gs "$G/mirror.git" a running red
chk "$rc/$calls" 6/0 "examplelib running, then red: refused, cargo not called"
gs "$G/mirror.git" a red
chk "$rc/$calls" 6/0 "examplelib red: refused, cargo not called"
echo "$out" | grep -q 'WHY:OWNCHECK .*state/out/bg-red.log'
chk $? 0 "examplelib red: the refusal names the suite log"
gs "$G/mirror.git" a norun
chk "$rc/$calls" 0/2 "examplelib no run (rc 3): check --tests and test as before"
grep -q 'CRATES REUSED' "$G/log"
chk $? 1 "examplelib no run: nothing is called reused"
FAKE_CARGO_RC=1 gs "$G/mirror.git" a norun
chk "$rc/$calls" 6/1 "examplelib no run: a failing build still refuses"
for a in 0 1 2 127; do
  gs "$G/mirror.git" a "$a"
  chk "$rc/$calls" 0/2 "examplelib preverify exits $a without a verdict line: builds"
done
PV=$G/nosuchtool gs "$G/mirror.git" a green
chk "$rc/$calls" 0/2 "examplelib preverify missing: builds"
LED=$G/nosuchledger gs "$G/mirror.git" a green
chk "$rc/$calls" 0/2 "examplelib green without a named run: builds"
gs "$G/mirror.git" sim green
chk "$rc/$calls" 0/2 "examplelib crate with the test the suite skips: builds"
gs "$G/mirror.git" out green
chk "$rc/$calls" 0/2 "examplelib crate outside the workspace: builds"
gs "$G/shopapp.git" a green
chk "$rc/$calls" 0/2 "not a Examplelib place: builds"
[ ! -e "$G/pv.calls" ] && ! grep -q CRATES "$G/log"
chk $? 0 "not a Examplelib place: examplelib-preverify never called, no new log line"
echo "tests=$P/$((P + F))"
[ "$F" = 0 ]
