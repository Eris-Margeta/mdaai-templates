#!/bin/bash
# test-cardgate-lane.sh: tests that one worker lane obeys the card gates: file claims, duplicates, own checks.
# Run by hand with a lane name, and by land-card.sh when the gate programs change.
# Without it, a changed gate or launcher could let bad work through without anyone noticing.
set -uo pipefail
if [ $# = 0 ]; then
  rc=0
  for l in $(grep -v '^#' "$(dirname "${BASH_SOURCE[0]}")/../../state/rules/CARD-LANES.tsv" | cut -f1); do
    bash "${BASH_SOURCE[0]}" "$l" || rc=1
  done
  exit $rc
fi
LANE=$1
SELF_D=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)
D=${CARDGATE_TEST_D:-$SELF_D}
B=$D/bin/main-ops
LANES=${CARD_LANES:-$D/state/rules/CARD-LANES.tsv}
REAL_ROOT=${CARDGATE_STAMP_ROOT:-$D/state/cards}
[ -z "${CARDGATE_STAMP_ROOT:-}" ] && [ -z "${CARDGATE_TEST_D:-}" ] && [ "$SELF_D" != /opt/mdaai/hq ] && TEST_NO_STAMP=1
T=$(mktemp -d "${TMPDIR:-/tmp}/cgtest.XXXX")
INBOX=${LANE_CHECK_INBOX:-}
RUNNING="" RUNDIR=$REAL_ROOT/../out/lanecheck
if [ "${TEST_NO_STAMP:-0}" != 1 ]; then
  INBOX=${INBOX:-$REAL_ROOT/../inbox/inbox.tsv}
  mkdir -p "$RUNDIR" && RUNNING=$RUNDIR/$LANE.running && printf '%s %s\n' "$$" "$(date -Iseconds)" >"$RUNNING"
fi
P=0 F=0 FAILED=() DONE=0
red_line() {
  [ -n "$INBOX" ] || return 0
  local what="${FAILED[0]:-the check died before its RESULT line}" key
  [ "${#FAILED[@]}" -le 1 ] || what="$what (+$((${#FAILED[@]} - 1)) more)"
  key=$RUNDIR/red.$(printf '%s\n' "${FAILED[@]:-died}" | sha1sum | cut -c1-16)
  mkdir -p "$RUNDIR" "$(dirname "$INBOX")" || return 0
  (
    flock 7
    [ -n "$(find "$key" -mmin -10 2>/dev/null)" ] && exit 0
    : >"$key"
    printf '%s\tlane-check\t%s\tALARM\t-\tlane check red (test-cardgate-lane.sh %s): %s\tbin/main-ops/test-cardgate-lane.sh\n' \
      "$(TZ=${TZ:-UTC} date '+%F %T')" "$LANE" "$LANE" "$(tr '\t\n' '  ' <<<"$what")" >>"$INBOX"
  ) 7>>"$RUNDIR/red.lock"
}
finish() {
  [ "$DONE" = 1 ] && [ "$F" = 0 ] || red_line
  [ -z "$RUNNING" ] || ! grep -q "^$$ " "$RUNNING" 2>/dev/null || rm -f "$RUNNING"
  rm -rf "$T"
}
trap finish EXIT
export CARDGATE_ROOT=$T/state CARDGATE_NL_REJECTED=$T/rejected.tsv CARDGATE_WORKERS=$T/workers CARGO_TARGET_DIR=$T/target TMPDIR=$T/tmp
export CARDGATE_VITEST_CMD=true
TSC_BIN=${TSC_BIN:-$(command -v tsc)}
export CARDGATE_TSC_CMD=${TSC_BIN:-true}
node -e 'process.exit(process.features.typescript ? 0 : 1)' 2>/dev/null && TSNODE=1 || TSNODE=
lacking() {
  case $1 in
  "owncheck fails tsc error" | "owncheck names tsc" | "stalebase: clean apply but tsc on tip fails" | "post own-check fails tsc" | \
    "post fails own-check" | "result rewritten DIDNT WHY:OWNCHECK" | "claim free after DIDNT release" | "post passes good card" | \
    "good DID kept" | "fix round: own-check still runs (as the card)" | "parallel same-cid post: bad card fails own-check" | \
    "parallel same-cid post: bad rewritten DIDNT")
    [ -n "$TSC_BIN" ] || echo "the TypeScript compiler (npm install -g typescript)" ;;
  "owncheck htim: green"*) [ -n "$TSNODE" ] || echo "a node that runs TypeScript files (22.18 or newer)" ;;
  esac
}
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
mkdir -p "$T/workers" "$T/tmp"
bad() {
  F=$((F + 1))
  FAILED+=("$1")
}
ok() { if [ -n "$(lacking "$3")" ]; then
  echo "SKIP $3: needs $(lacking "$3")"
elif [ "$1" = "$2" ]; then
  P=$((P + 1))
  echo "ok   $3"
else
  bad "$3"
  echo "FAIL $3 (rc=$1 want $2) ${4:-}"
fi; }
wires() {
  local f=$1 verb=$2 lane=$3 v
  if grep -q -- "cardgate_lane.py $verb $lane" "$f" 2>/dev/null; then
    P=$((P + 1))
    echo "ok   $4"; return
  fi
  for v in $(grep -oE "^[[:space:]]*[A-Za-z_][A-Za-z0-9_]*=$lane([[:space:]]|$)" "$f" 2>/dev/null | sed -E 's/^[[:space:]]*//; s/=.*//' | sort -u); do
    if grep -qE "cardgate_lane\\.py $verb \"?\\$\\{?$v\\}?\"?([[:space:]]|\$)" "$f"; then
      P=$((P + 1))
      echo "ok   $4 (via \$$v)"; return
    fi
  done
  bad "$4"
  echo "FAIL $4 (no 'cardgate_lane.py $verb $lane' nor VAR=$lane wired as \"\$VAR\" in $f)"
}
has() { if [ -n "$(lacking "$3")" ]; then
  echo "SKIP $3: needs $(lacking "$3")"
elif grep -q -- "$2" "$1" 2>/dev/null; then
  P=$((P + 1))
  echo "ok   $3"
else
  bad "$3"
  echo "FAIL $3 (no '$2' in $1)"
fi; }
cg() { python3 -I "$B/cardgate.py" "$@"; }
g() { git -C "$@" >/dev/null 2>&1; }

W=$T/web
mkdir -p "$W/src"
echo '{"name":"w","private":true,"scripts":{"typecheck":"tsc -b --noEmit"}}' >"$W/package.json"
echo '{"compilerOptions":{"strict":true,"noEmit":true,"skipLibCheck":true,"types":[]},"include":["src"]}' >"$W/tsconfig.json"
printf 'export function add(a: number, b: number): number {\n  return a + b;\n}\n' >"$W/src/a.ts"
printf 'import { add } from "./a";\nexport const t1 = ["adds two numbers", add(1, 2)]; // addPair\n' >"$W/src/a.test.ts"
g "$W" init -q -b main && g "$W" add -A && g "$W" commit -qm base
BASE=$(git -C "$W" rev-parse HEAD)
mkdiff() {
  g "$W" checkout -q --detach "$BASE"
  printf '%b' "$3" >"$W/$2"
  git -C "$W" add -A -N . && git -C "$W" diff "$BASE" >"$T/$1.diff"
  git -C "$W" reset -q --hard && git -C "$W" clean -qfd
  g "$W" checkout -q main
}
R=$T/rs
mkdir -p "$R/src"
printf '[package]\nname = "cgt"\nversion = "0.1.0"\nedition = "2021"\n' >"$R/Cargo.toml"
printf 'pub fn f() -> u8 {\n    1\n}\n' >"$R/src/lib.rs"
g "$R" init -q -b main && g "$R" add -A && g "$R" commit -qm base
RB=$(git -C "$R" rev-parse HEAD)

echo "== GATE 1 claims"
cg claim C1 --lane t --repo "$W" --files src/a.ts >/dev/null
ok $? 0 "claim C1 src/a.ts"
cg claim C2 --lane t --repo "$W" --files src/a.ts >/dev/null
ok $? 5 "overlap refused (same file)"
cg claim C3 --lane t --repo "$W" --files src >/dev/null
ok $? 5 "overlap refused (dir claim)"
cg claim C4 --lane t --repo "$R" --files src/a.ts >/dev/null
ok $? 0 "other repo same path allowed"
cg release C1 LANDED >/dev/null
ok $? 0 "release LANDED"
cg claim C2 --lane t --repo "$W" --files src/a.ts >/dev/null
ok $? 0 "claim after release"
cg claim P1 --lane t --repo "$W" --files "and files ;" >/dev/null
ok $? 2 "prose FILES tokens refused"
cg claim P2 --lane t --repo "$W" --files "src/b.ts,src/**" >/dev/null
ok $? 0 "path + glob FILES accepted"
printf 'id\tstate\n#\n' >/dev/null
printf 'P2\tLANDED\t0m\n' >"$T/state/LEDGER.tsv"
cg sweep >/dev/null
ok $? 0 "sweep runs"
cg list --live | grep -q '^P2'
ok $? 1 "sweep released claim of ledger-LANDED card"
echo "DIDNT C2 WHY:OWN x" >"$T/workers/C2.result"
cg claim C5 --lane t --repo "$W" --files src/a.ts >/dev/null
ok $? 0 "reap releases DIDNT-ended card"
has "$CARDGATE_ROOT/REJECTED.tsv" OVERLAP "overlap logged in REJECTED.tsv"

echo "== GATE 3 dedupe"
cg dedupe D1 --lane nightlane --repo "$W" --tip main --test "adds two numbers" >/dev/null
ok $? 3 "test name already on tip rejected"
cg dedupe D2 --lane t --repo "$W" --tip main --covered "src/a.test.ts=add" >/dev/null
ok $? 3 "covered symbol on tip rejected"
cg dedupe D3 --lane t --repo "$W" --tip main --test "brand new case" --covered "src/a.test.ts=mul" >/dev/null
ok $? 0 "new test allowed"
cg claim D4 --lane t --repo "$W" --files src/x.ts --item B9 --target "mul@src/x.ts" >/dev/null
ok $? 0 "claim item B9"
cg claim D5 --lane t --repo "$W" --files src/y.ts --item B9 >/dev/null
ok $? 3 "same item rejected (consumed)"
cg claim D6 --lane t --repo "$W" --files src/z.ts --target "mul@src/x.ts" >/dev/null
ok $? 3 "same target rejected"
has "$CARDGATE_NL_REJECTED" ON-TIP "nightlane rejection in rejected.tsv"

echo "== GATE 2 own-check / stale-base"
mkdiff good src/b.ts 'import { add } from "./a";\nexport const b: number = add(2, 3);\n'
mkdiff tserr src/b.ts 'export const b: number = "x";\n'
cg owncheck --repo "$W" --base "$BASE" --diff "$T/good.diff" >/dev/null
ok $? 0 "owncheck good diff passes"
out=$(cg owncheck --repo "$W" --base "$BASE" --diff "$T/tserr.diff")
ok $? 6 "owncheck fails tsc error" "$out"
grep -q "tsc" <<<"$out"
ok $? 0 "owncheck names tsc"
g "$R" checkout -q --detach "$RB"
printf 'mod check_x;\npub fn f() -> u8 {\n    1\n}\n' >"$R/src/lib.rs"
git -C "$R" diff >"$T/mod.diff"
g "$R" checkout -q -f main
out=$(cg owncheck --repo "$R" --base "$RB" --diff "$T/mod.diff")
ok $? 6 "owncheck fails missing mod file" "$out"
grep -q "missing mod" <<<"$out"
ok $? 0 "owncheck names missing mod"
g "$R" checkout -q --detach "$RB"
mkdir -p "$R/tests/common" "$R/src/bin"
printf 'mod common;\n#[test]\nfn t() {}\n' >"$R/tests/x.rs"
printf 'pub fn h() {}\n' >"$R/tests/common/mod.rs"
g "$R" add -N tests/x.rs tests/common/mod.rs
git -C "$R" diff >"$T/tests-root.diff"
g "$R" reset -q && rm -rf "$R/tests" && g "$R" checkout -q -f main
out=$(cg owncheck --repo "$R" --base "$RB" --diff "$T/tests-root.diff")
grep -q "tests/x.rs: mod common" <<<"$out"
ok $? 1 "tests/x.rs mod common with tests/common/mod.rs -> no finding" "$out"
g "$R" checkout -q --detach "$RB"
printf 'mod foo;\npub fn f() -> u8 {\n    1\n}\n' >"$R/src/lib.rs"
printf 'mod bar;\n' >"$R/src/foo.rs"
g "$R" add -N src/foo.rs
git -C "$R" diff >"$T/nested.diff"
g "$R" reset -q && rm -f "$R/src/foo.rs" && g "$R" checkout -q -f main
out=$(cg owncheck --repo "$R" --base "$RB" --diff "$T/nested.diff")
grep -q "missing mod.*src/foo.rs\|src/foo.rs: mod bar" <<<"$out"
ok $? 0 "src/foo.rs mod bar without src/foo/bar.rs -> missing mod" "$out"
g "$R" checkout -q --detach "$RB"
printf 'mod util;\nfn main() {}\n' >"$R/src/bin/tool.rs"
printf 'pub fn u() {}\n' >"$R/src/bin/util.rs"
g "$R" add -N src/bin/tool.rs src/bin/util.rs
git -C "$R" diff >"$T/bin-root.diff"
g "$R" reset -q && rm -rf "$R/src/bin" && g "$R" checkout -q -f main
out=$(cg owncheck --repo "$R" --base "$RB" --diff "$T/bin-root.diff")
grep -q "missing mod" <<<"$out"
ok $? 1 "src/bin/tool.rs mod util with src/bin/util.rs -> no finding" "$out"
DT=$T/deps1
mkdir -p "$DT/src/node_modules" "$DT/src/packages/backend/native-pin/node_modules" "$DT/wt/apps/server" "$DT/wt/packages/backend/native-pin" "$DT/bin"
printf 'lock-A' >"$DT/src/bun.lock"
printf 'lock-A' >"$DT/wt/bun.lock"
printf '{"name":"x"}' >"$DT/src/packages/backend/native-pin/package.json"
printf '{"dependencies":{"a":"1"}}' >"$DT/wt/packages/backend/native-pin/package.json"
printf '#!/bin/bash\npwd >> "%s/bun-ran"\nmkdir -p packages/backend/native-pin/node_modules\n' "$DT" >"$DT/bin/bun"
chmod +x "$DT/bin/bun"
cat >"$DT/t.py" <<PYEOF
import sys, importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("cardgate", "$B/cardgate.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
D = Path("$DT"); src, wt, log = D / "src", D / "wt", str(D / "log")
assert m.same_lock(src, wt)
# same lock, workspace already on src: read-only reuse, native-pin linked, no install
assert m.fix_deps(wt, src, [wt / "node_modules"], log) is None
assert (wt / "packages/backend/native-pin/node_modules").is_symlink(), "native-pin not linked"
assert not (D / "bun-ran").exists(), "install ran on same lock"
(wt / "packages/backend/native-pin/node_modules").unlink()
# bun.lock differs: bun install in the gate worktree
(wt / "bun.lock").write_text("lock-B")
assert not m.same_lock(src, wt)
assert m.fix_deps(wt, src, [], log) is None
assert (D / "bun-ran").read_text().strip() == str(wt), "bun install not run in gate wt"
print("OK1")
PYEOF
out=$(PATH="$DT/bin:$PATH" python3 -I "$DT/t.py" 2>&1)
ok $? 0 "lock differs -> bun install in gate wt; native-pin link" "$out"
D9=$T/deps2
mkdir -p "$D9/src/node_modules" "$D9/src/packages/backend/native-pin" "$D9/wt/apps/server" "$D9/wt/packages/backend/native-pin" "$D9/bin-ok" "$D9/bin-bad"
printf 'lock-A' >"$D9/src/bun.lock"
printf 'lock-A' >"$D9/wt/bun.lock"
printf '{"dependencies":{"sharp":"0.34.5"}}' >"$D9/src/packages/backend/native-pin/package.json"
printf '{"dependencies":{"sharp":"0.34.5"}}' >"$D9/wt/packages/backend/native-pin/package.json"
printf '#!/bin/bash\npwd >> "%s/bun-ran"\nmkdir -p packages/backend/native-pin/node_modules\n' "$D9" >"$D9/bin-ok/bun"
printf '#!/bin/bash\npwd >> "%s/bun-ran"\n' "$D9" >"$D9/bin-bad/bun"
chmod +x "$D9/bin-ok/bun" "$D9/bin-bad/bun"
(cd "$D9/src" && find . | sort) >"$D9/src.before"
cat >"$D9/t.py" <<PYEOF
import sys, importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("cardgate", "$B/cardgate.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
D = Path("$D9"); src, wt, log = D / "src", D / "wt", str(D / "log")
mode = sys.argv[1]
r = m.fix_deps(wt, src, [wt / "node_modules"], log)
L = Path(log).read_text() if Path(log).exists() else ""
if mode == "ok":
    assert r is None, r
    assert (D / "bun-ran").read_text().strip() == str(wt), "install not run in gate wt"
    assert "stale" in L, L
    assert (wt / "packages/backend/native-pin/node_modules").is_dir()
else:
    assert r and r.startswith("WHY:DEPS") and "native-pin/node_modules" in r, r
print("OK2")
PYEOF
out=$(PATH="$D9/bin-ok:$PATH" python3 -I "$D9/t.py" ok 2>&1)
ok $? 0 "same lock, src native-pin without node_modules -> stale, install in gate wt" "$out"
(cd "$D9/src" && find . | sort) >"$D9/src.after"
cmp -s "$D9/src.before" "$D9/src.after"
ok $? 0 "deps source untouched by the install"
rm -rf "$D9/wt/packages/backend/native-pin/node_modules" "$D9/bun-ran" "$D9/log"
out=$(PATH="$D9/bin-bad:$PATH" python3 -I "$D9/t.py" bad 2>&1)
ok $? 0 "install succeeds without creating the required dir -> WHY:DEPS" "$out"
D1=$T/deps3
mkdir -p "$D1/bin-ok" "$D1/bin-bad" "$D1/bin-none"
for t in pnpm npm; do
  printf '#!/bin/bash\necho "$0 $* @ $(pwd)" >> "%s/ran"\nmkdir -p node_modules\n' "$D1" >"$D1/bin-ok/$t"
  printf '#!/bin/bash\necho "$0 $* @ $(pwd)" >> "%s/ran"\nexit 3\n' "$D1" >"$D1/bin-bad/$t"
done
chmod +x "$D1"/bin-ok/* "$D1"/bin-bad/*
cat >"$D1/t.py" <<PYEOF
import sys, shutil, importlib.util
from pathlib import Path
spec = importlib.util.spec_from_file_location("cardgate", "$B/cardgate.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
D = Path("$D1"); mode, lockname, srclock, wtlock = sys.argv[1:5]
w = D / mode
shutil.rmtree(w, ignore_errors=True)
src, wt, log = w / "src", w / "wt", str(w / "log")
(src / "node_modules").mkdir(parents=True); wt.mkdir()
if lockname:
    (src / lockname).write_text(srclock); (wt / lockname).write_text(wtlock)
link = wt / "node_modules"; link.symlink_to(src / "node_modules")
r = m.fix_deps(wt, src, [link], log)
ran = (D / "ran").read_text() if (D / "ran").exists() else ""
assert (src / "node_modules").is_dir() and not list((src / "node_modules").iterdir()), "deps source touched"
if mode == "ok-pnpm":
    assert r is None, r
    assert "pnpm install --frozen-lockfile @ %s" % wt in ran, ran
    assert not link.is_symlink()
elif mode == "ok-npm":
    assert r is None, r
    assert "npm ci @ %s" % wt in ran, ran
    assert not link.is_symlink()
elif mode == "same":
    assert r is None, r
    assert link.is_symlink() and not ran, (r, ran)
else:  # fail modes
    assert r and r.startswith("WHY:DEPS"), r
    if mode == "fail-missing":  # which() refuses before any install runs
        assert "pnpm not on PATH" in r, r
        assert not (D / "ran").exists(), "an install ran: " + ran
    else:
        assert "failed rc=" in r and "pnpm install --frozen-lockfile @ %s" % wt in ran, (r, ran)
    assert not link.is_symlink(), "link to deps source remains"
print("OK3")
PYEOF
run_deps3() {
  rm -f "$D1/ran"
  PATH="$1:$PATH" python3 -I "$D1/t.py" "${@:2}" 2>&1
}
out=$(run_deps3 "$D1/bin-ok" ok-pnpm pnpm-lock.yaml A B)
ok $? 0 "pnpm lock differs -> links removed, pnpm install --frozen-lockfile in gate wt" "$out"
out=$(run_deps3 "$D1/bin-ok" ok-npm package-lock.json A B)
ok $? 0 "npm lock differs -> links removed, npm ci in gate wt" "$out"
out=$(run_deps3 "$D1/bin-bad" fail-rc pnpm-lock.yaml A B)
ok $? 0 "pnpm install rc!=0 -> WHY:DEPS, no link left" "$out"
rm -f "$D1/ran"
out=$(PATH="$D1/bin-none" "$(command -v python3)" -I "$D1/t.py" fail-missing pnpm-lock.yaml A B 2>&1)
ok $? 0 "pnpm missing -> WHY:DEPS, no link left" "$out"
out=$(run_deps3 "$D1/bin-ok" same pnpm-lock.yaml A A)
ok $? 0 "pnpm same lock -> links kept, no install" "$out"
printf 'TEST: node --test a.test.ts && (cd apps/x && cargo build -p y)\n' >"$DT/b.md"
out=$(python3 -I -c "
import importlib.util
s=importlib.util.spec_from_file_location('c','$B/cardgate.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
print(m.brief_test_cmd('$DT/b.md'))")
[ "$out" = "node --test a.test.ts && (cd apps/x && cargo build -p y)" ]
ok $? 0 "TEST subshell after && not cut at ' ('" "$out"
printf '%s\n' 'TEST: npm ci && bun run typecheck && bun run lint:check && bun scripts/check.mjs && (cd apps/server && cargo test --locked --no-run -p core -p server)' >"$DT/b.md"
out=$(python3 -I -c "
import importlib.util
s=importlib.util.spec_from_file_location('c','$B/cardgate.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
print(m.brief_test_cmd('$DT/b.md'))")
[ "$out" = "npm ci && bun run typecheck && bun run lint:check && bun scripts/check.mjs && (cd apps/server && cargo test --locked --no-run -p core -p server)" ]
ok $? 0 "brief A TEST line (&& (subshell)) returned whole" "$out"
printf '%s\n' 'TEST: node --test tools/x/check.test.mjs && bun run test:web -- src/a.test.ts src/b.test.ts' >"$DT/b.md"
out=$(python3 -I -c "
import importlib.util
s=importlib.util.spec_from_file_location('c','$B/cardgate.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
print(m.brief_test_cmd('$DT/b.md'))")
[ "$out" = "node --test tools/x/check.test.mjs && bun run test:web -- src/a.test.ts src/b.test.ts" ]
ok $? 0 "brief F TEST line keeps ' -- <files>' args" "$out"
printf '%s\n' 'TEST: htim wait-active --limit 5m --summary -- python3 a_test.py' >"$DT/b.md"
out=$(python3 -I -c "
import importlib.util
s=importlib.util.spec_from_file_location('c','$B/cardgate.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
print(m.brief_test_cmd('$DT/b.md'))")
[ "$out" = "htim wait-active --limit 5m --summary -- python3 a_test.py" ]
ok $? 0 "htim wait-active ... -- cmd keeps whole command" "$out"
out=$(env PATH=/usr/bin:/bin python3 -I -c "
import importlib.util
s=importlib.util.spec_from_file_location('c','$B/cardgate.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
print(m.brief_test_cmd('$DT/b.md'))")
[ "$out" = "htim wait-active --limit 5m --summary -- python3 a_test.py" ]
ok $? 0 "htim line kept under minimal PATH=/usr/bin:/bin" "$out"
printf '%s\n' 'TEST: bash bin/x.sh -- zzprose words here' >"$DT/b.md"
out=$(python3 -I -c "
import importlib.util
s=importlib.util.spec_from_file_location('c','$B/cardgate.py');m=importlib.util.module_from_spec(s);s.loader.exec_module(m)
print(m.brief_test_cmd('$DT/b.md'))")
[ "$out" = "bash bin/x.sh" ]
ok $? 0 "prose after ' -- ' (non-executable) still cut" "$out"
H=$T/ownpkg
mkdir -p "$H/packages/cli/test" "$H/packages/cli/node_modules/.bin"
echo node_modules/ >"$H/.gitignore"
printf '#!/bin/sh\nexit 0\n' >"$H/packages/cli/node_modules/.bin/vitest" && chmod +x "$H/packages/cli/node_modules/.bin/vitest"
echo '{"name":"ownpkg","private":true,"type":"module","scripts":{"test":"node --test test/*.test.ts"}}' >"$H/packages/cli/package.json"
printf 'import test from "node:test";\nimport assert from "node:assert";\ntest("base", () => assert.equal(1, 1));\n' >"$H/packages/cli/test/hooks.test.ts"
g "$H" init -q -b main && g "$H" add -A && g "$H" commit -qm base
HB=$(git -C "$H" rev-parse HEAD)
for probe in htok:2 htbad:3; do
  printf 'test("cardgate own-check probe", () => assert.equal(1 + 1, %s));\n' "${probe#*:}" >>"$H/packages/cli/test/hooks.test.ts"
  git -C "$H" diff >"$T/${probe%:*}.diff"
  git -C "$H" checkout -q -- .
done
htcheck() { env -u CARDGATE_VITEST_CMD -u CARDGATE_TSC_CMD python3 -I "$B/cardgate.py" owncheck --repo "$H" --base "$HB" --diff "$T/$1.diff" --deps "$H" 2>&1; }
out=$(htcheck htok)
ok $? 0 "owncheck htim: green node --test diff passes via npm test (no vitest guess)" "$out"
out=$(htcheck htbad)
ok $? 6 "owncheck htim: failing test fails" "$out"
grep -q "npm test" <<<"$out" && ! grep -qi vitest <<<"$out"
ok $? 0 "owncheck htim: names npm test, not vitest" "$out"
mkdiff edit src/a.ts 'export function add(a: number, b: number): number {\n  return a + b + 0;\n}\n'
printf 'export function sum(a: number, b: number): number {\n  return a - b;\n}\n' >"$W/src/a.ts"
printf 'import { sum } from "./a";\nexport const t1 = ["adds two numbers", sum(1, 2)];\n' >"$W/src/a.test.ts"
g "$W" commit -qam "tip moves"
cg stalebase --repo "$W" --base "$BASE" --tip main --diff "$T/edit.diff" >/dev/null
ok $? 7 "stalebase: conflicting diff fails"
cg stalebase --repo "$W" --base "$BASE" --tip main --diff "$T/good.diff" >/dev/null
ok $? 7 "stalebase: clean apply but tsc on tip fails"
cg gate --repo "$W" --base "$BASE" --tip "$BASE" --diff "$T/good.diff" >/dev/null
ok $? 0 "gate passes when tip==base"
g "$W" reset -q --hard "$BASE"

echo "== launch guard"
cg launchok "$LANE" >/dev/null
ok $? 4 "launchok refuses without stamp"
CARDGATE_STAMP_ALLOW_DIRTY=1 cg stamp "$LANE" >/dev/null && cg launchok "$LANE" >/dev/null
ok $? 0 "launchok after stamp"

echo "== lane $LANE adapter + wiring"
printf 'CGL=%s\npython3 cardgate_lane.py pre "$CGL" x\npython3 cardgate_lane.py post $CGL y\n' "$LANE" >"$T/w-ok.sh"
printf 'CGL=other\npython3 cardgate_lane.py pre "$CGL" x\n' >"$T/w-bad1.sh"
printf 'CGL=%s\necho nothing\n' "$LANE" >"$T/w-bad2.sh"
wo=$(
  wires "$T/w-ok.sh" pre "$LANE" a
  wires "$T/w-ok.sh" post "$LANE" b
)
[ "$(grep -c '^ok' <<<"$wo")" = 2 ]
ok $? 0 "wires accepts CGL=$LANE + pre/post \"\$CGL\"" "$wo"
wb=$(
  P=0 F=0
  wires "$T/w-bad1.sh" pre "$LANE" a
  wires "$T/w-bad2.sh" pre "$LANE" b
)
[ "$(grep -c '^FAIL' <<<"$wb")" = 2 ]
ok $? 0 "wires FAILs wrong-lane var and var without call" "$wb"
ROW=$(awk -F'\t' -v l="$LANE" '$1==l' "$LANES")
[ -n "$ROW" ]
ok $? 0 "lane registered in CARD-LANES.tsv"
KIND=$(cut -f2 <<<"$ROW")
for s in $(cut -f3 <<<"$ROW" | tr ',' ' '); do
  case $KIND in
  worktree)
    wires "$B/$s" pre "$LANE" "$s wires pre"
    wires "$B/$s" post "$LANE" "$s wires post"
    ;;
  nightlane)
    has "$B/$s" "cardgate_nightlane.py" "$s wires cardgate_nightlane"
    has "$B/$s" "launchok nightlane" "$s launch guard"
    ;;
  esac
done
case $KIND in
worktree)
  g "$W" worktree add -q -b "card/L1" "$T/wt1" main
  printf '# L1\nFILES: src/b.ts\nDID L1\n' >"$T/b1.md"
  printf '# L2\nFILES: src/b.ts\nDID L2\n' >"$T/b2.md"
  python3 -I "$B/cardgate_lane.py" pre "$LANE" L1 "$T/b1.md" "$T/wt1" >/dev/null
  ok $? 0 "pre claims FILES"
  python3 -I "$B/cardgate_lane.py" pre "$LANE" L2 "$T/b2.md" "$T/wt1" >/dev/null
  ok $? 5 "pre refuses overlapping FILES"
  printf 'export const b: number = "x";\n' >"$T/wt1/src/b.ts"
  g "$T/wt1" add -A
  g "$T/wt1" commit -qm bad
  echo "DID L1 done" >"$T/workers/L1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" L1 "$T/wt1" "$T/workers/L1.result" >/dev/null
  ok $? 6 "post fails own-check"
  has "$T/workers/L1.result" "^DIDNT L1 WHY:OWNCHECK" "result rewritten DIDNT WHY:OWNCHECK"
  python3 -I "$B/cardgate_lane.py" pre "$LANE" L2 "$T/b2.md" "$T/wt1" >/dev/null
  ok $? 0 "claim free after DIDNT release"
  printf 'export const b: number = 2;\n' >"$T/wt1/src/b.ts"
  g "$T/wt1" commit -qam good
  echo "DID L2 done" >"$T/workers/L2.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" L2 "$T/wt1" "$T/workers/L2.result" >/dev/null
  ok $? 0 "post passes good card"
  has "$T/workers/L2.result" "^DID L2" "good DID kept"
  python3 -I "$B/cardgate_lane.py" pre "$LANE" L3 "$T/b1.md" "$D" >/dev/null
  ok $? 0 "non-product cwd is a no-op"
  g "$W" worktree add -q -b "card/J1" "$T/wtj" main
  printf 'export const j = 1;\n' >"$T/wtj/src/j.ts" && g "$T/wtj" add -A && g "$T/wtj" commit -qm card
  printf 'ID J1-AJ1\nROLE: Opus judge for card J1 (autoland).\nREAD ONLY on the card.\n' >"$T/workers/J1-AJ1.brief.md"
  echo "DID J1-AJ1 BAD: example finding" >"$T/workers/J1-AJ1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" J1-AJ1 "$T/wtj" "$T/workers/J1-AJ1.result" >/dev/null
  ok $? 0 "judge post: no claim, rc 0"
  has "$T/workers/J1-AJ1.result" "^DID J1-AJ1 BAD: example" "judge BAD verdict kept (not WHY:CLAIM)"
  g "$W" worktree add -q -b "card/F1" "$T/wtf" main
  printf '# F1\nFILES: src/f.ts\n' >"$T/workers/F1.brief.md"
  python3 -I "$B/cardgate_lane.py" pre "$LANE" F1 "$T/workers/F1.brief.md" "$T/wtf" >/dev/null
  printf 'export const f = 1;\n' >"$T/wtf/src/f.ts" && g "$T/wtf" add -A && g "$T/wtf" commit -qm card
  echo "DID F1 done" >"$T/workers/F1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" F1 "$T/wtf" "$T/workers/F1.result" >/dev/null
  printf 'ID F1-AF1\nROLE: Opus fix round (bad) for card F1 (autoland; max ONE such round, then MAIN).\n' >"$T/workers/F1-AF1.brief.md"
  printf 'export const f: number = "x";\n' >"$T/wtf/src/f.ts" && g "$T/wtf" commit -qam badfix
  echo "DID F1-AF1 fixed" >"$T/workers/F1-AF1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" F1-AF1 "$T/wtf" "$T/workers/F1-AF1.result" >/dev/null
  ok $? 6 "fix round: own-check still runs (as the card)"
  cg claim Z1 --lane t --repo "$T/wtf" --files src/f.ts >/dev/null
  ok $? 5 "fix round failure keeps the card's claim"
  printf 'export const f: number = 2;\n' >"$T/wtf/src/f.ts" && g "$T/wtf" commit -qam goodfix
  echo "DID F1-AF1 fixed" >"$T/workers/F1-AF1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" F1-AF1 "$T/wtf" "$T/workers/F1-AF1.result" >/dev/null
  ok $? 0 "fix round: no WAIT overlap with its own card"
  has "$T/workers/F1-AF1.result" "^DID F1-AF1 fixed" "fix round DID kept"
  printf '# S1\nFILES: src/s.ts\n' >"$T/workers/S1.brief.md"
  g "$W" worktree add -q -b "card/S1" "$T/wts" main
  python3 -I "$B/cardgate_lane.py" pre "$LANE" S1 "$T/workers/S1.brief.md" "$T/wts" >/dev/null
  printf 'export const s = 1;\n' >"$T/wts/src/s.ts" && g "$T/wts" add -A && g "$T/wts" commit -qm card
  echo "DID S1 done" >"$T/workers/S1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" S1 "$T/wts" "$T/workers/S1.result" >/dev/null
  ok $? 0 "self-claim: card posts on its own claim -> pass"
  printf 'ID S1-AF2\nROLE: Opus fix round (spec) for card S1\nFILES: src/s.ts\n' >"$T/workers/S1-AF2.brief.md"
  python3 -I "$B/cardgate_lane.py" pre "$LANE" S1-AF2 "$T/workers/S1-AF2.brief.md" "$T/wts" >/dev/null
  ok $? 0 "fix round pre-claim as its card -> no WAIT on C"
  printf 'export const s = 2;\n' >"$T/wts/src/s.ts" && g "$T/wts" commit -qam fix
  echo "DID S1-AF2 fixed" >"$T/workers/S1-AF2.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" S1-AF2 "$T/wts" "$T/workers/S1-AF2.result" >/dev/null
  ok $? 0 "fix round of C on C's files -> pass"
  cg claim Z2 --lane t --repo "$T/wts" --files src/s.ts >/dev/null
  ok $? 5 "a different live card on the same file still WAITs"
  g "$W" worktree add -q -b "card/E1" "$T/wte" main
  printf 'x\n' >"$T/wte/src/e.txt" && g "$T/wte" add -A && g "$T/wte" commit -qm add
  g "$T/wte" rm -q src/e.txt && g "$T/wte" commit -qm revert
  echo "DID E1 done" >"$T/workers/E1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" E1 "$T/wte" "$T/workers/E1.result" >/dev/null
  ok $? 0 "empty diff post rc 0"
  has "$T/workers/E1.result" "^DID E1 done" "empty diff keeps DID"
  printf '#!/bin/sh\nshift\nfor f; do case $f in -*) continue ;; esac\n grep -q FAILME "$f" && { echo "Tests  1 failed (1)"; exit 1; }\n grep -q LOADERR "$f" && { echo "Error: Missing specifier"; exit 1; }\ndone\nexit 0\n' >"$T/fakevitest" && chmod +x "$T/fakevitest"
  g "$W" worktree add -q -b "card/X1" "$T/wtx" main
  printf 'import { add } from "./a";\nexport const p = add(1, 2); // FAILME proves a defect\n' >"$T/wtx/src/x1.test.ts"
  printf 'import { add } from "./a";\nexport const q = add(2, 2);\n' >"$T/wtx/src/x2.test.ts"
  printf 'import { add } from "./a";\nexport const r = add(3, 2); // LOADERR\n' >"$T/wtx/src/x4.test.ts"
  g "$T/wtx" add -A && g "$T/wtx" commit -qm tests
  git -C "$T/wtx" diff main HEAD >"$T/x.diff"
  xo() { CARDGATE_VITEST_CMD=$T/fakevitest python3 -I "$B/cardgate.py" owncheck --repo "$W" --base "$BASE" --diff "$T/x.diff" "$@" 2>&1; }
  out=$(xo --expect-fail src/x4.test.ts)
  ok $? 6 "owncheck: failing proof test without EXPECT-FAIL fails" "$out"
  out=$(xo --expect-fail src/x1.test.ts,src/x4.test.ts)
  ok $? 6 "owncheck: EXPECT-FAIL load error is no proof" "$out"
  grep -q "did not run.*src/x4.test.ts" <<<"$out"
  ok $? 0 "owncheck names the load-error EXPECT-FAIL test" "$out"
  out=$(xo --expect-fail 'src/x1.test.ts,src/x4.test.ts' --expect-fail '!src/x4*')
  ok $? 6 "owncheck: !glob makes x4 a normal test (fails)" "$out"
  rm "$T/wtx/src/x4.test.ts" && g "$T/wtx" commit -qam rm4 && git -C "$T/wtx" diff main HEAD >"$T/x.diff"
  out=$(xo)
  ok $? 6 "owncheck: failing proof test without EXPECT-FAIL fails (x1)" "$out"
  out=$(xo --expect-fail src/x1.test.ts)
  ok $? 0 "owncheck: EXPECT-FAIL test fails as declared -> pass" "$out"
  out=$(xo --expect-fail 'src/x*' --expect-fail '!src/x2*')
  ok $? 0 "owncheck: glob + !glob -> pass" "$out"
  mkdir -p "$T/pv/node_modules/.bin" && : >"$T/pv/node_modules/.bin/vitest"
  echo '{"scripts":{"test":"vitest --config __test__/vitest.config.ts"}}' >"$T/pv/package.json"
  out=$(env -u CARDGATE_VITEST_CMD python3 -I -c "import sys; sys.path.insert(0, '$B'); import cardgate; from pathlib import Path; print(cardgate.pkg_test_cmd(Path('$T/pv'), ['a.test.ts'])[0])")
  grep -q -- "vitest run --passWithNoTests --config __test__/vitest.config.ts a.test.ts$" <<<"$out"
  ok $? 0 "pkg_test_cmd keeps package vitest --config" "$out"
  out=$(xo --expect-fail 'src/x*.test.ts')
  ok $? 6 "owncheck: EXPECT-FAIL test that passes fails" "$out"
  grep -q "defect not proven): src/x2.test.ts" <<<"$out"
  ok $? 0 "owncheck names the passing EXPECT-FAIL test" "$out"
  out=$(xo --expect-fail src)
  ok $? 6 "owncheck: dir EXPECT-FAIL covers both, x2 passes -> fail" "$out"
  printf '# X1\nEXPECT-FAIL: src/x1.test.ts\n' >"$T/workers/X1.brief.md"
  echo "DID X1 confirmed=1 tests=2" >"$T/workers/X1.result"
  CARDGATE_VITEST_CMD=$T/fakevitest python3 -I "$B/cardgate_lane.py" post "$LANE" X1 "$T/wtx" "$T/workers/X1.result" >/dev/null
  ok $? 0 "post: brief EXPECT-FAIL -> DID kept"
  has "$T/workers/X1.result" "^DID X1" "EXPECT-FAIL card stays DID"
  echo "DID X2 tests=2" >"$T/workers/X2.result"
  g "$W" worktree add -q -b "card/X2" "$T/wtx2" main
  cp "$T/wtx/src/x1.test.ts" "$T/wtx2/src/x3.test.ts" && g "$T/wtx2" add -A && g "$T/wtx2" commit -qm t
  CARDGATE_VITEST_CMD=$T/fakevitest python3 -I "$B/cardgate_lane.py" post "$LANE" X2 "$T/wtx2" "$T/workers/X2.result" >/dev/null
  ok $? 6 "post: undeclared failing test -> DIDNT"
  echo "DID X3 tests=1
EXPECT-FAIL: src/x3.test.ts" >"$T/workers/X3.result"
  g "$W" worktree add -q -b "card/X3" "$T/wtx3" main
  cp "$T/wtx/src/x1.test.ts" "$T/wtx3/src/x3.test.ts" && g "$T/wtx3" add -A && g "$T/wtx3" commit -qm t
  CARDGATE_VITEST_CMD=$T/fakevitest python3 -I "$B/cardgate_lane.py" post "$LANE" X3 "$T/wtx3" "$T/workers/X3.result" >/dev/null
  ok $? 0 "post: result-line EXPECT-FAIL accepted"
  H=$T/hold
  mkdir -p "$H/src" && cp "$W/package.json" "$W/tsconfig.json" "$H/" && cp "$W/src/a.ts" "$H/src/a.ts"
  g "$H" init -q -b develop && g "$H" add -A && g "$H" commit -qm base
  g "$H" update-ref refs/remotes/origin/develop HEAD
  printf '#!/bin/sh\nshift\nfor f; do case $f in -*) continue ;; esac\n grep -q NEEDFIX "$f" && [ ! -f src/fixed.txt ] && { echo "Tests  1 failed (1)"; exit 1; }\ndone\nexit 0\n' >"$T/fakevitest_hold" && chmod +x "$T/fakevitest_hold"
  mk_hold() {
    g "$H" worktree add -q -b "card/$1" "$T/wt$1" refs/remotes/origin/develop
    printf 'import { add } from "./a";\nexport const n = add(1, 2); // NEEDFIX\n' >"$T/wt$1/src/t$1.test.ts"
    g "$T/wt$1" add -A && g "$T/wt$1" commit -qm card
    echo "DID $1 done" >"$T/workers/$1.result"
  }
  post_hold() { CARDGATE_VITEST_CMD=$T/fakevitest_hold python3 -I "$B/cardgate_lane.py" post "$LANE" "$1" "$T/wt$1" "$T/workers/$1.result" >"$T/post_hold.out" 2>&1; }
  mk_hold N0
  printf '# N0\nEXPECT-FAIL: src/tN0.test.ts\n' >"$T/workers/N0.brief.md"
  post_hold N0
  ok $? 0 "no hold: declared-failing test passes the post gate"
  ! grep -q "gate base=local" "$T/post_hold.out"
  ok $? 0 "no hold: no local-base line" "$(cat "$T/post_hold.out")"
  g "$H" checkout -q develop && echo fix >"$H/src/fixed.txt" && g "$H" add -A && g "$H" commit -qm localfix
  mk_hold N1
  printf '# N1\nFILES: src/tN1.test.ts\n' >"$T/workers/N1.brief.md"
  post_hold N1
  ok $? 0 "hold: list matching the LOCAL tree (no xfail) passes" "$(cat "$T/post_hold.out")"
  grep -q "CARDGATE N1: gate base=local" "$T/post_hold.out"
  ok $? 0 "hold: log names the local base" "$(cat "$T/post_hold.out")"
  mk_hold N2
  printf '# N2\nEXPECT-FAIL: src/tN2.test.ts\n' >"$T/workers/N2.brief.md"
  post_hold N2
  ok $? 6 "hold: list that only matches the origin tree is refused" "$(cat "$T/post_hold.out")"
  g "$H" worktree add -q -b "card/N3" "$T/wtN3" refs/remotes/origin/develop
  g "$T/wtN3" merge -q --no-edit develop
  printf 'import { add } from "./a";\nexport const n = add(1, 2); // NEEDFIX\n' >"$T/wtN3/src/tN3.test.ts"
  g "$T/wtN3" add -A && g "$T/wtN3" commit -qm card
  echo "DID N3 done" >"$T/workers/N3.result"
  printf '# N3\nFILES: src/tN3.test.ts\n' >"$T/workers/N3.brief.md"
  post_hold N3
  ok $? 0 "hold: card that merged local develop passes" "$(cat "$T/post_hold.out")"
  g "$W" worktree add -q -b "card/PHG" "$T/wtphg" main
  printf 'export const p: number = 2;\n' >"$T/wtphg/src/post_hold.ts" && g "$T/wtphg" add -A && g "$T/wtphg" commit -qm good
  git clone -q --local "$W" "$T/web_phb"
  g "$T/web_phb" worktree add -q -b "card/PHB" "$T/wtphb" main
  printf 'export const p: number = "x";\n' >"$T/wtphb/src/post_hold.ts" && g "$T/wtphb" add -A && g "$T/wtphb" commit -qm bad
  mkdir -p "$T/post_hold-shared-tmp" "$T/post_hold-st-g" "$T/post_hold-st-b"
  echo "DID PH-AF1 fixed" >"$T/workers/PH-good.result"
  echo "DID PH-AF1 fixed" >"$T/workers/PH-bad.result"
  TMPDIR=$T/post_hold-shared-tmp CARDGATE_ROOT=$T/post_hold-st-g python3 -I "$B/cardgate_lane.py" post "$LANE" PH-AF1 "$T/wtphg" "$T/workers/PH-good.result" >/dev/null 2>&1 &
  phg_pid=$!
  TMPDIR=$T/post_hold-shared-tmp CARDGATE_ROOT=$T/post_hold-st-b python3 -I "$B/cardgate_lane.py" post "$LANE" PH-AF1 "$T/wtphb" "$T/workers/PH-bad.result" >/dev/null 2>&1 &
  phb_pid=$!
  wait "$phg_pid"
  phg_rc=$?
  wait "$phb_pid"
  phb_rc=$?
  ok "$phg_rc" 0 "parallel same-cid post: good card passes"
  has "$T/workers/PH-good.result" "^DID PH-AF1 fixed" "parallel same-cid post: good DID kept"
  ok "$phb_rc" 6 "parallel same-cid post: bad card fails own-check"
  has "$T/workers/PH-bad.result" "^DIDNT PH-AF1 WHY:OWNCHECK" "parallel same-cid post: bad rewritten DIDNT"
  M=$T/mvdir
  mkdir -p "$M/apps/old"
  printf '{"name":"old","private":true}\n' >"$M/apps/old/package.json"
  printf 'export const x = 1;\n' >"$M/apps/old/index.ts"
  g "$M" init -q -b main && g "$M" add -A && g "$M" commit -qm base
  g "$M" worktree add -q -b "card/MV1" "$T/wtmv" main
  mkdir -p "$T/wtmv/archive"
  g "$T/wtmv" mv apps/old archive/old && g "$T/wtmv" commit -qm "move old dir to archive"
  printf '# MV1\nTEST: test ! -e apps/old/package.json && test -f archive/old/package.json\n' >"$T/workers/MV1.brief.md"
  echo "DID MV1 moved" >"$T/workers/MV1.result"
  python3 -I "$B/cardgate_lane.py" post "$LANE" MV1 "$T/wtmv" "$T/workers/MV1.result" >"$T/mvdir.out" 2>&1
  ok $? 0 "git mv dir: old package.json absent in gate worktree" "$(cat "$T/mvdir.out")"
  has "$T/workers/MV1.result" "^DID MV1 moved" "git mv dir: DID kept"
  ;;
nightlane)
  mkdir -p "$T/repos"
  ln -s "$W" "$T/repos/web"
  export CARDGATE_NL_REPOS=$T/repos
  L1="B1 | web | a | ts | t | i | src/a.ts; SEAMS addPair | cd . && npx vitest run src/a.test.ts"
  L2="B2 | web | a | ts | t | i | src/q.ts; SEAMS newThing | cd . && npx vitest run src/q.test.ts"
  python3 -I "$B/cardgate_nightlane.py" pick "$L1" >/dev/null
  ok $? 3 "pick rejects item already tested on tip"
  python3 -I "$B/cardgate_nightlane.py" pick "$L2" >/dev/null
  ok $? 0 "pick accepts new item"
  python3 -I "$B/cardgate_nightlane.py" claim NL-T1 "$L2" >/dev/null
  ok $? 0 "claim at cut"
  python3 -I "$B/cardgate_nightlane.py" pick "${L2/B2/B3}" >/dev/null
  ok $? 3 "pick rejects same target"
  printf 'REPO %s\nCHANGE src/q.ts src/b.ts\n' "$W" >"$T/NL-T1.md"
  python3 -I "$B/cardgate_nightlane.py" reclaim NL-T1 "$T/NL-T1.md" >/dev/null
  ok $? 0 "reclaim CHANGE files"
  echo "DID NL-T1 nightlane check=0" >"$T/workers/NL-T1.result"
  python3 -I "$B/cardgate_nightlane.py" post NL-T1 "$W" "$BASE" "$T/tserr.diff" "$T/workers/NL-T1.result" "$T/g.log" >/dev/null
  ok $? 6 "post own-check fails tsc"
  has "$T/workers/NL-T1.result" "^DIDNT NL-T1 WHY:OWNCHECK" "nightlane result DIDNT WHY:OWNCHECK"
  cg claim X9 --lane t --repo "$W" --files src/b.ts >/dev/null
  ok $? 0 "nightlane claim released at DIDNT"
  ;;
*)
  bad "unknown lane adapter $LANE"
  echo "FAIL unknown adapter kind '$KIND'"
  ;;
esac
FR=$T/form
mkdir -p "$FR/state/rules" "$FR/state/screens" "$FR/state/autoland" "$FR/state/main"
printf '*\t*.tsx\n*\t*.jsx\n*\t*.css\n' >"$FR/state/rules/UI-FILES.tsv"
mkform() {
  local r=$T/form-$1/$2
  mkdir -p "$r/$(dirname "$3")"
  printf '%b' "${6:-body { color: black }\\n}" >"$r/base.css"
  g "$r" init -q -b main && g "$r" add -A && g "$r" commit -qm base
  g "$r" checkout -q -b "card/$1"
  printf 'export const x = 1;\n' >"$r/$3"
  g "$r" add -A && g "$r" commit -qm "$1"
  printf '# %s\nRESULT: last line exactly `DID %s %s` or `DIDNT %s WHY:<reason>`\n' "$1" "$1" "$4" "$1" >"$T/workers/$1.brief.md"
  echo "DID $1 $5" >"$T/workers/$1.result"
  FW=$r
}
fpost() { CARDGATE_ROOT=$T/form-st-$1 MDAAI_ROOT=$FR python3 -I "$B/cardgate_lane.py" post "$LANE" "$1" "$FW" "$T/workers/$1.result" >"$T/form.out" 2>&1; }
bundle() {
  local d=$FR/state/screens/$1 vp th
  mkdir -p "$d/shots"
  printf 'route\tviewport\ttheme\tshot\tref\n' >"$d/MANIFEST.tsv"
  shift
  for vp in 390x844 390x664 820x1180 1440x900; do for th in "$@"; do
    echo png >"$d/shots/$vp-$th.png"
    printf '/\t%s\t%s\tshots/%s-%s.png\tnone: new\n' "$vp" "$th" "$vp" "$th" >>"$d/MANIFEST.tsv"
  done; done
}
mkform W9999-CARD0001 fork src/pages/View.jsx 'sha=<short> <evidence> holy=<tools>' 'sha=1111111 ok holy=htim'
fpost W9999-CARD0001
ok $? 10 "form: fork screen card without a bundle refused"
has "$T/workers/W9999-CARD0001.result" "^DIDNT W9999-CARD0001 WHY:SCREENS" "form: fork WHY:SCREENS"
has "$T/workers/W9999-CARD0001.result" "screens-bundle W9999-CARD0001 " "form: fork names the one command"
mkform W9999-CARD0002 shopapp apps/web/Page.tsx 'sha=<sha40>' 'sha=2222222'
fpost W9999-CARD0002
ok $? 10 "form: shopapp screen card without a bundle refused"
has "$T/workers/W9999-CARD0002.result" "^DIDNT W9999-CARD0002 WHY:SCREENS" "form: shopapp WHY:SCREENS"
mkform W9999-CARD0003 mdaai ui/card.css 'sha=<sha40>' 'sha=3333333'
fpost W9999-CARD0003
ok $? 10 "form: site screen card without a bundle refused"
mkform W9999-CARD0003 mdaai2 ui/card.css 'sha=<sha40>' 'sha=3333333'
bundle W9999-CARD0003 light
fpost W9999-CARD0003
ok $? 0 "form: site without dark mode is not asked for dark pictures" "$(cat "$T/form.out")"
has "$T/workers/W9999-CARD0003.result" "^DID W9999-CARD0003" "form: site DID kept"
mkform FDARK site src/a.tsx 'sha=<sha40>' 'sha=1' '@media (prefers-color-scheme: dark) { body { color: white } }\n'
bundle FDARK light
fpost FDARK
ok $? 10 "form: site with dark mode needs the dark pictures"
has "$T/workers/FDARK.result" "WHY:SCREENS.*theme=dark" "form: names the missing dark cell"
echo "DID FDARK sha=1" >"$T/workers/FDARK.result"
bundle FDARK light dark
fpost FDARK
ok $? 0 "form: complete bundle passes" "$(cat "$T/form.out")"
mkform FFIELD site src/a.tsx 'sha=<sha40> holy=<tools>' 'sha=abc done'
bundle FFIELD light
fpost FFIELD
ok $? 10 "form: result line without a required field refused"
has "$T/workers/FFIELD.result" "^DIDNT FFIELD WHY:FIELDS.*holy=" "form: WHY:FIELDS names the field"
mkform FNOUI site src/util.py 'sha=<sha40>' 'sha=abc'
fpost FNOUI
ok $? 0 "form: card without screens is not touched" "$(cat "$T/form.out")"
has "$T/workers/FNOUI.result" "^DID FNOUI sha=abc" "form: non-screen DID kept"
mkform FHOLD site src/a.tsx 'sha=<sha40> holy=<tools>' 'no-fields'
: >"$FR/state/autoland/FHOLD.hold"
fpost FHOLD
ok $? 0 "form: held card left alone (hold file)" "$(cat "$T/form.out")"
has "$T/workers/FHOLD.result" "^DID FHOLD no-fields" "form: held card DID kept"
mkform FHOLD2 site src/a.tsx 'sha=<sha40>' 'no-fields'
echo "FHOLD2 MAIN judges by hand" >"$FR/state/main/AUTOLAND-HOLD-CARDS"
fpost FHOLD2
ok $? 0 "form: held card left alone (hold list)" "$(cat "$T/form.out")"
if [ "$LANE" = claude ]; then
  printf '# FABT1 probe\nDID FABT1-FAB\n' >"$T/fab.md"
  fo=$(MDAAI_STATE_DIR=$T/fabstate CLAUDE_DRY=1 LANE=claude bash "$B/claude-worker.sh" FABT1-FAB claude-fable-5-2 "$T/fab.md" /opt/mdaai/hq 2>&1)
  grep -q "WHY:FABLE-NOGRANT" <<<"$fo" && ! grep -q "^DRY " <<<"$fo"
  ok $? 0 "ungranted fable card, cwd=MDAAI-HQ root: WHY:FABLE-NOGRANT" "$fo"
fi
g "$W" worktree prune
DONE=1
echo "RESULT lane=$LANE pass=$P fail=$F"
if [ "$F" = 0 ] && [ "${TEST_NO_STAMP:-0}" != 1 ]; then CARDGATE_ROOT=$REAL_ROOT cg stamp "$LANE"; fi
[ "$F" = 0 ]
