#!/bin/bash
# test-cutgate.sh: tests cutgate.py, the gate for cards that split a big task into smaller ones.
# Run by hand, and by enforce-doctor. It prints PASS or FAIL for each case.
# Without it, a change could quietly let the gate accept what it should refuse.
set -uo pipefail
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/../.." && pwd)
CG=$(dirname "$(readlink -f "$0")")/cutgate.py
T=${TMPDIR:-/tmp}/test-cutgate.$$
mkdir -p "$T"
trap 'rm -rf "$T"' EXIT
fail=0
ok() { echo "PASS $1"; }
no() {
  echo "FAIL $1"
  fail=1
}

[ "$(python3 -I $CG model)" = opus ] && ok model-default || no model-default
[ "$(CUTTER_MODEL=sonnet python3 -I $CG model 2>/dev/null)" = opus ] && ok model-never-lower || no model-never-lower
mkdir -p "$T/fg/orders"
echo order >"$T/fg/orders/o.md"
printf 'W-FC %s cli 31.12 23:59\n' "$T/fg/orders/o.md" >"$T/fg/GRANT"
[ "$(FABLE_GRANT_FILE=$T/fg/GRANT FABLE_GRANT_ORDERS=$T/fg/orders FABLE_CARD=W-FC CUTTER_MODEL=fable python3 -I $CG model)" = fable ] && ok model-raise-fable-granted || no model-raise-fable-granted
[ "$(FABLE_GRANT_FILE=$T/fg/GRANT FABLE_GRANT_ORDERS=$T/fg/orders FABLE_CARD=W-NO CUTTER_MODEL=fable python3 -I $CG model 2>/dev/null)" = opus ] && ok model-fable-nogrant-opus || no model-fable-nogrant-opus

export CUT_TRIGGER_FILE=$T/CUT-TRIGGER CUT_TRIGGER_ORDERS=$T/orders
mkdir -p "$T/orders"
echo order >"$T/orders/20260101-order-0001.md"
python3 -I $CG trigger-check >/dev/null
[ $? = 5 ] && ok trigger-none-refused || no trigger-none-refused
printf '# X9999-CARD7290CUT (opus) cut\nDID X\n' >"$T/c0.md"
out=$(python3 -I $CG modelcheck X9999-CARD7290CUT opus "$T/c0.md")
[ $? = 5 ] && grep -q WHY:NOTRIGGER <<<"$out" && ok trigger-none-cutter-refused || no "trigger-none-cutter-refused $out"
python3 -I $CG modelcheck X9999-CARD79869 sonnet "$T/c0.md" >/dev/null && ok cutfix-is-not-a-cutter || no cutfix-is-not-a-cutter
out=$(python3 -I $CG modelcheck X9999-CARD9181-ORCH claude-fable-5-2 "$T/c0.md")
[ $? = 5 ] && grep -q WHY:NOTRIGGER <<<"$out" && ok orch-none-trigger-refused || no "orch-none-trigger-refused $out"
out=$(python3 -I $CG modelcheck X9999-CARD9181-ORCH opus "$T/c0.md")
[ $? = 8 ] && grep -q WHY:MODEL <<<"$out" && ok orch-below-fable-refused || no "orch-below-fable-refused $out"
printf '# X9999-CARD14382 (fable) plan\nROLE: orchestrator\nDID X\n' >"$T/orole.md"
python3 -I $CG modelcheck X9999-CARD14382 claude-fable-5-2 "$T/orole.md" >/dev/null
[ $? = 5 ] && ok orch-role-line-refused || no orch-role-line-refused
$ROOT/bin/main-ops/cut-trigger "$T/notes.md" 2 examplelib >/dev/null
[ $? != 0 ] && [ ! -e "$T/CUT-TRIGGER" ] && ok trigger-set-needs-existing-order || no trigger-set-needs-existing-order
echo x >"$T/elsewhere.md"
$ROOT/bin/main-ops/cut-trigger "$T/elsewhere.md" 2 examplelib >/dev/null
[ $? != 0 ] && ok trigger-set-order-outside-orders-refused || no trigger-set-order-outside-orders-refused
printf 'order=%s\nexpires=%d\n' "$T/orders/20260101-order-0001.md" $(($(date +%s) - 5)) >"$T/CUT-TRIGGER"
out=$(python3 -I $CG trigger-check)
[ $? = 5 ] && grep -q expired <<<"$out" && ok trigger-expired-refused || no "trigger-expired-refused $out"
$ROOT/bin/main-ops/cut-trigger "$T/orders/20260101-order-0001.md" 2 shopapp,examplelib >/dev/null && python3 -I $CG trigger-check >/dev/null &&
  python3 -I $CG modelcheck X9999-CARD7290CUT opus "$T/c0.md" >/dev/null && ok trigger-valid-allowed || no trigger-valid-allowed
python3 -I $CG modelcheck X9999-CARD9181-ORCH claude-fable-5-2 "$T/c0.md" >/dev/null && ok orch-trigger-valid-allowed || no orch-trigger-valid-allowed
$ROOT/bin/main-ops/cut-trigger --clear >/dev/null
$ROOT/bin/main-ops/cut-trigger "$T/orders/20260101-order-0001.md" 2 >/dev/null
[ $? = 2 ] && ok trigger-set-needs-projects || no trigger-set-needs-projects
$ROOT/bin/main-ops/cut-trigger "$T/orders/20260101-order-0001.md" 2 Examplelib,exampledb >/dev/null
grep -q '^projects=exampledb,examplelib$' "$T/CUT-TRIGGER" && grep -q '^expires=' "$T/CUT-TRIGGER" && ok trigger-file-projects-expiry || no trigger-file-projects-expiry
python3 -I $CG trigger-check --project exampledb >/dev/null && ok trigger-named-project-ok || no trigger-named-project-ok
out=$(python3 -I $CG trigger-check --project shopapp)
[ $? = 5 ] && grep -q 'not shopapp' <<<"$out" && ok trigger-other-project-refused || no "trigger-other-project-refused $out"
printf '# X9999-CARD7290CUT (opus) cut\nPROJECTS: examplelib, shopapp\nDID X\n' >"$T/c6.md"
out=$(python3 -I $CG modelcheck X9999-CARD7290CUT opus "$T/c6.md")
[ $? = 5 ] && grep -q 'WHY:NOTRIGGER.*shopapp' <<<"$out" && ok trigger-cutter-brief-project-refused || no "trigger-cutter-brief-project-refused $out"
printf 'order=%s\nexpires=%d\n' "$T/orders/20260101-order-0001.md" $(($(date +%s) + 600)) >"$T/CUT-TRIGGER"
python3 -I $CG trigger-check --project shopapp | grep -q legacy && ok trigger-legacy-trigger-noted || no trigger-legacy-trigger-noted
$ROOT/bin/main-ops/cut-trigger --clear >/dev/null
mkdir -p "$T/rounds/R1" "$T/w"
mk() { printf '# %s (sonnet) t\nREPO exampledb\nDEPENDS: %s\nFILES: %s\n' "$1" "$2" "$3" >"$T/w/$1.brief.md"; }
mk X9999-CARD62831 - "src/a.zig src/b.zig"
mk X9999-CARD81761 - "src/b.zig"
mk X9999-CARD20381 X9999-CARD62831 "src/a.zig"
mk X9999-CARD14021 - "src/x/*.zig"
mk X9999-CARD78761 - "f1/a f2/a f3/a f4/a f5/a f6/a f7/a f8/a f9/a"
printf 'order\tid\tdepends\tparallel-lane\n1\tX9999-CARD62831\t-\tL1\n2\tX9999-CARD81761\t-\tL2\n3\tX9999-CARD20381\tX9999-CARD62831\tL3\n4\tX9999-CARD14021\t-\tL4\n' >"$T/rounds/R1/LAUNCH.tsv"
out=$(CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/rounds/R1/LAUNCH.tsv")
[ $? = 5 ] && grep -q 'OVERLAP X9999-CARD62831 .* X9999-CARD81761 .*src/b.zig' <<<"$out" && ! grep -q X9999-CARD20381 <<<"$out" && ok overlap-parallel-overlap-refused-depends-ok || no "overlap-parallel-overlap-refused-depends-ok $out"
printf '# X9999-CARD35321 t\nREPO exampledb\nFILES: src/x/k.zig\n' >"$T/w/X9999-CARD35321.brief.md"
printf '4\tX9999-CARD35321\t-\tL5\n' >>"$T/rounds/R1/LAUNCH.tsv"
out=$(CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/rounds/R1/LAUNCH.tsv")
grep -q 'X9999-CARD14021 .*X9999-CARD35321' <<<"$out" && ok overlap-glob-overlap || no overlap-glob-overlap
out=$(CUTGATE_WORKERS=$T/w CUTGATE_OUT=$T/rounds python3 -I $CG launchcheck X9999-CARD81761)
[ $? = 5 ] && grep -q 'REFUSED X9999-CARD81761 WHY:OVERLAP' <<<"$out" && ok overlap-launchcheck-refuses || no "overlap-launchcheck-refuses $out"
CUTGATE_WORKERS=$T/w CUTGATE_OUT=$T/rounds python3 -I $CG launchcheck X9999-CARD20381 >/dev/null && ok overlap-launchcheck-clean-card-ok || no overlap-launchcheck-clean-card-ok
out=$(CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/w/X9999-CARD78761.brief.md")
[ $? = 6 ] && grep -q 'WHY:SIZE X9999-CARD78761 names 9 FILES' <<<"$out" && ok size-oversize-refused || no "size-oversize-refused $out"
printf 'SIZE: one migration\n' >>"$T/w/X9999-CARD78761.brief.md"
CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/w/X9999-CARD78761.brief.md" >/dev/null && ok size-size-line-allows || no size-size-line-allows
printf '# X9999-CARD74931 (sonnet) store compaction rewrite\nREPO exampledb\nFILES: src/storage/compact.zig\n' >"$T/w/X9999-CARD74931.brief.md"
out=$(CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/w/X9999-CARD74931.brief.md")
[ $? = 7 ] && grep -q 'REFUSED WHY:DATASAFE X9999-CARD74931' <<<"$out" && ok datasafe-datasafe-card-refused || no "datasafe-datasafe-card-refused $out"
printf 'DATASAFE: P1 test_compact_keeps_old_until_verified | P2 test_compact_error_fails | P3 n/a: no retention input | P4 test_compact_output_nonempty\n' >>"$T/w/X9999-CARD74931.brief.md"
CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/w/X9999-CARD74931.brief.md" >/dev/null && ok datasafe-datasafe-line-allows || no datasafe-datasafe-line-allows
printf '# X9999-CARD74932 (sonnet) backup retention cleanup\nREPO mdaai\nFILES: bin/main-ops/site-backup\nDATASAFE: P1 t1 | P2 t2\n' >"$T/w/X9999-CARD74932.brief.md"
out=$(CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/w/X9999-CARD74932.brief.md")
[ $? = 7 ] && grep -q 'missing P3 P4' <<<"$out" && ok datasafe-datasafe-incomplete-refused || no "datasafe-datasafe-incomplete-refused $out"
printf '# X9999-CARD74933 (sonnet) button colour\nREPO shopapp\nFILES: apps/web/button.tsx\n' >"$T/w/X9999-CARD74933.brief.md"
CUTGATE_WORKERS=$T/w python3 -I $CG roundcheck "$T/w/X9999-CARD74933.brief.md" >/dev/null && ok datasafe-plain-card-ok || no datasafe-plain-card-ok
printf 'order\tid\tdepends\tparallel-lane\n1\tX9999-CARD74932\t-\tL1\n' >"$T/rounds/R2/LAUNCH.tsv" 2>/dev/null || {
  mkdir -p "$T/rounds/R2"
  printf 'order\tid\tdepends\tparallel-lane\n1\tX9999-CARD74932\t-\tL1\n' >"$T/rounds/R2/LAUNCH.tsv"
}
out=$(CUTGATE_WORKERS=$T/w CUTGATE_OUT=$T/rounds python3 -I $CG launchcheck X9999-CARD74932)
[ $? = 7 ] && grep -q 'REFUSED X9999-CARD74932 WHY:DATASAFE' <<<"$out" && ok datasafe-launchcheck-refuses || no "datasafe-launchcheck-refuses $out"
out=$(python3 -I $CG datasafe "$T/w/X9999-CARD74932.brief.md")
[ $? = 7 ] && grep -q 'REFUSED X9999-CARD74932 WHY:DATASAFE' <<<"$out" && python3 -I $CG datasafe "$T/w/X9999-CARD74931.brief.md" >/dev/null && python3 -I $CG datasafe "$T/w/X9999-CARD74933.brief.md" >/dev/null && ok datasafe-datasafe-subcommand || no "datasafe-datasafe-subcommand $out"
$ROOT/bin/main-ops/cut-trigger "$T/orders/20260101-order-0001.md" 1 shopapp,examplelib,exampledb,exampletool >/dev/null

printf '# X9999-CARD7290CUT (sonnet) cut cards\nDID X9999-CARD7290CUT\n' >"$T/cut.md"
printf '# X9999-CARD1438 (sonnet) plan\nROLE: cutter\nDID X9999-CARD1438\n' >"$T/role.md"
printf '# X9999-CARD7333 (sonnet) work\nDID X9999-CARD7333\n' >"$T/work.md"
out=$(python3 -I $CG modelcheck X9999-CARD7290CUT sonnet "$T/cut.md")
rc=$?
[ $rc = 8 ] && grep -q 'WHY:MODEL' <<<"$out" && ok modelcheck-sonnet-cutter-refused || no "modelcheck-sonnet-cutter-refused rc=$rc"
python3 -I $CG modelcheck X9999-CARD1438 claude-haiku-4 "$T/role.md" >/dev/null
[ $? = 8 ] && ok modelcheck-role-line || no modelcheck-role-line
python3 -I $CG modelcheck X9999-CARD7290CUT opus "$T/cut.md" >/dev/null && ok modelcheck-opus-cutter || no modelcheck-opus-cutter
python3 -I $CG modelcheck X9999-CARD7290CUT fable "$T/cut.md" >/dev/null && ok modelcheck-fable-cutter || no modelcheck-fable-cutter
python3 -I $CG modelcheck X9999-CARD7333 sonnet "$T/work.md" >/dev/null && ok modelcheck-noncutter || no modelcheck-noncutter

ID=X9999-CARD1478CUT$$
printf '# %s (sonnet) test cutter\nTIER low\nDID %s ok\n' "$ID" "$ID" >"$T/$ID.brief.md"
out=$(HTIM_STEP=1 CLAUDE_DRY=1 MDAAI_STATE_DIR="$T/state" $ROOT/bin/main-ops/claude-worker.sh "$ID" sonnet "$T/$ID.brief.md" "$T" 2>&1)
rc=$?
[ $rc != 0 ] && grep -q "REFUSED $ID WHY:MODEL" <<<"$out" && ok launcher-refuses-sonnet-cutter || no "launcher-refuses-sonnet-cutter rc=$rc ${out:0:300}"

WS=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/claude-worker.sh
GCASE=$T/gcase
mkdir -p "$GCASE/w" "$GCASE/state"
printf 'import sys\nprint("boom-traceback")\nsys.exit(1)\n' >"$GCASE/crash.py"
printf 'import sys\nsys.exit(0)\n' >"$GCASE/okgate.py"
launch_case() {
  local id=$1; shift
  (cd /tmp && env "$@" HTIM_STEP=1 CLAUDE_DRY=1 NO_WORKTREE_OK=1 SELFLAND_OK=fx DUP_OK=1 TESTFILES_OK=1 CUTGATE_WORKERS="$GCASE/w" MDAAI_STATE_DIR="$GCASE/state" bash "$WS" "$id" sonnet "$GCASE/w/$id.brief.md" "$GCASE" 2>&1)
}
for id in X9999-CARD4974 X9999-CARD6572; do
  printf '# %s (sonnet) plain\nTIER low\nFILES: apps/web/button.tsx\nDID %s ok\n' "$id" "$id" >"$GCASE/w/$id.brief.md"
done
printf '# X9999-CARD7049 (sonnet) bad files\nTIER low\nFILES: **\nDID X9999-CARD7049 ok\n' >"$GCASE/w/X9999-CARD7049.brief.md"
out=$(launch_case X9999-CARD7049 DATASAFE_OK=1)
rc=$?
[ $rc != 0 ] && grep -q 'REFUSED' <<<"$out" && grep -q 'WHY:CUTGATE launchcheck rc=8\|WHY:FILES' <<<"$out" && ok case-launchcheck-rc8-refused || no "case-launchcheck-rc8-refused rc=$rc ${out:0:300}"
out=$(launch_case X9999-CARD4974 DATASAFE_OK=1 CUTGATE_PY="$GCASE/crash.py")
rc=$?
[ $rc != 0 ] && grep -q 'REFUSED X9999-CARD4974 WHY:CUTGATE launchcheck rc=1' <<<"$out" && ok case-launchcheck-crash-refused || no "case-launchcheck-crash-refused rc=$rc ${out:0:300}"
out=$(launch_case X9999-CARD4974 ROUND_OK=1 CUTGATE_PY="$GCASE/crash.py")
rc=$?
[ $rc != 0 ] && grep -q 'REFUSED X9999-CARD4974 WHY:CUTGATE datasafe rc=1' <<<"$out" && ok case-datasafe-crash-refused || no "case-datasafe-crash-refused rc=$rc ${out:0:300}"
out=$(launch_case X9999-CARD4974 ROUND_OK=1 DATASAFE_OK=1 CUTGATE_PY="$GCASE/crash.py")
rc=$?
! grep -q 'WHY:CUTGATE' <<<"$out" && ok case-overrides-skip-gates || no "case-overrides-skip-gates rc=$rc ${out:0:300}"
out=$(launch_case X9999-CARD6572 CUTGATE_PY="$GCASE/okgate.py")
rc=$?
! grep -q 'WHY:CUTGATE' <<<"$out" && ok case-rc0-continues || no "case-rc0-continues rc=$rc ${out:0:300}"

R=$T/repo W=$T/workers S=$T/src
mkdir -p "$W" "$S"
git init -q -b develop "$R"
git -C "$R" config user.email t@t
git -C "$R" config user.name t
mkdir -p "$R/apps/web/src" "$R/apps/api/src" "$R/apps/ios/src"
echo a >"$R/apps/web/src/queue.ts"
echo b >"$R/apps/api/src/export.rs"
echo c >"$R/apps/ios/src/grid.swift"
git -C "$R" add -A
git -C "$R" commit -qm "init"
echo a2 >>"$R/apps/web/src/queue.ts"
git -C "$R" commit -qam "fix(web): keep form queue across 409 errors (#11)"
echo b2 >>"$R/apps/api/src/export.rs"
git -C "$R" commit -qam "X9999-CARD1029: security: size caps, escaping, token checks"
echo 'fn refuse_network_lock() {}' >>"$R/apps/api/src/export.rs"
git -C "$R" commit -qam "lock probe"
cat >"$T/gh" <<'EOF'
#!/bin/bash
n=$3
case $n in
  20) echo '{"number":20,"title":"t","state":"CLOSED","closedAt":"2026-01-01T00:00:00Z","comments":[]}' ;;
  21) echo '{"number":21,"title":"t","state":"OPEN","closedAt":null,"comments":[{"createdAt":"2026-01-01T00:00:00Z","body":"Verified on develop: fixed by abcdef123"}]}' ;;
  22) echo '{"number":22,"title":"t","state":"OPEN","closedAt":null,"comments":[{"createdAt":"2026-01-01T00:00:00Z","body":"Fixed in abcdef123 for ios"},{"createdAt":"2026-01-02T00:00:00Z","body":"still reproduces on develop"}]}' ;;
  23) echo '{"number":23,"title":"t","state":"OPEN","closedAt":null,"comments":[{"createdAt":"2026-01-01T00:00:00Z","body":"Fixed in abcdef123 for auth"},{"createdAt":"2026-01-02T00:00:00Z","body":"Not done in card X: other modules remain"}]}' ;;
  *) echo "{\"number\":$n,\"title\":\"t\",\"state\":\"OPEN\",\"closedAt\":null,\"comments\":[]}" ;;
esac
EOF
chmod +x "$T/gh"
export CUTGATE_WORKERS=$W CUTGATE_SRC=$S CUTGATE_GH_CACHE=$T/gh.json CUTGATE_GH_CMD=$T/gh
export CUTGATE_REPOS="{\"shopapp\": {\"path\": \"$R\", \"ref\": \"refs/heads/develop\", \"fetch\": null, \"slug\": \"o/r\", \"match\": [\"shopapp\"]}}"
card() {
  printf '# %s (sonnet) %s\nRepo /opt/mdaai/work/shopapp\nFILES: %s\n%s\nDID %s\n' "$1" "$2" "$3" "${4:-}" "$1" >"$W/$1.brief.md"
}
dup() {
  python3 -I $CG dupcheck "$W/$1.brief.md" --no-fetch >"$T/out" 2>&1
  echo $?
}
card X9999-CARD0106 "offline: state not lost (#11)" "apps/web/src/**"
[ "$(dup X9999-CARD0106)" = 3 ] && grep -q 'original=' "$T/out" && ok dup-commit-names-issue || no "dup-commit-names-issue $(cat $T/out)"
card X9999-CARD0116 "iOS grid (#11)" "apps/ios/src/**"
[ "$(dup X9999-CARD0116)" = 0 ] && ok ok-same-issue-other-area || no "ok-same-issue-other-area $(cat $T/out)"
card X9999-CARD0107 "security: size cap, escaping, token checks" "apps/api/src/**"
[ "$(dup X9999-CARD0107)" = 3 ] && grep -q TIP-COMMIT "$T/out" && ok dup-similar-commit || no "dup-similar-commit $(cat $T/out)"
card X9999-CARD0108 "list ids (#20 #21)" "apps/ios/src/**"
[ "$(dup X9999-CARD0108)" = 3 ] && grep -q ISSUE-FIXED "$T/out" && ok dup-issues-closed-or-fixed || no "dup-issues-closed-or-fixed $(cat $T/out)"
card X9999-CARD0022 "ios retest after fix (#22)" "apps/ios/src/**"
[ "$(dup X9999-CARD0022)" = 0 ] && ! grep -q ISSUE-FIXED "$T/out" && ok open-issue-still-reproduces-not-fixed || no "open-issue-still-reproduces-not-fixed $(cat $T/out)"
card X9999-CARD0111 "move strings in auth (#23)" "apps/ios/src/**"
[ "$(dup X9999-CARD0111)" = 0 ] && ok ok-umbrella-issue-not-done || no "ok-umbrella-issue-not-done $(cat $T/out)"
card X9999-CARD0120 "web cache card (#24)" "apps/web/src/cache/**"
sleep 1.1
card X9999-CARD0121 "web cache again (#24)" "apps/web/src/cache/**"
[ "$(dup X9999-CARD0121)" = 3 ] && grep -q 'LIVE-CARD X9999-CARD0120\|original=X9999-CARD0120' "$T/out" && ok dup-live-sibling || no "dup-live-sibling $(cat $T/out)"
printf 'OPEN something\nX9999-CARD0120 v1: DUP; abandoned\n' >"$T/abandoned.txt"
CUTGATE_ABANDONED=$T/abandoned.txt python3 -I $CG dupcheck "$W/X9999-CARD0121.brief.md" --no-fetch >"$T/out" 2>&1
[ $? = 0 ] && ! grep -q 'LIVE-CARD' "$T/out" && ok abandoned-card-not-live-dup || no "abandoned-card-not-live-dup $(cat $T/out)"
printf 'X9999-CARD0199 other\n' >"$T/abandoned2.txt"
CUTGATE_ABANDONED=$T/abandoned2.txt python3 -I $CG dupcheck "$W/X9999-CARD0121.brief.md" --no-fetch >"$T/out" 2>&1
[ $? = 3 ] && grep -q 'LIVE-CARD' "$T/out" && ok unlisted-card-still-live-dup || no "unlisted-card-still-live-dup $(cat $T/out)"
printf 'DID X9999-CARD0120 sha=abc1234 tests=3 fixed=#24\n' >"$W/X9999-CARD0120.result"
[ "$(dup X9999-CARD0121)" = 3 ] && ok case-real-did-still-original || no "case-real-did-still-original $(cat $T/out)"
printf 'DID X9999-CARD0120 nocommit verdict=misread no change needed\n' >"$W/X9999-CARD0120.result"
[ "$(dup X9999-CARD0121)" = 0 ] && ok case-nocommit-verdict-no-original || no "case-nocommit-verdict-no-original $(cat $T/out)"
rm -f "$W/X9999-CARD0120.result"
RF=$T/rfetch
git init -q "$RF"
git -C "$RF" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
git -C "$RF" remote add origin /nonexistent/unreachable
git -C "$RF" branch -M main
: >"$RF/.git/FETCH_HEAD"
cat >"$T/fetchprobe.py" <<PYEOF
import sys, os, time
sys.path.insert(0, os.path.dirname(os.environ["CG"]))
import cutgate
calls = []
orig = cutgate.git
def spy(path, *a, **k):
    if a and a[0] == "fetch":
        calls.append(a)
    return orig(path, *a, **k)
cutgate.git = spy
from datetime import datetime, timezone
now = datetime.now(timezone.utc)
cutgate.tip_commits("scr", now, True)
cutgate.tip_commits("scr", now, True)
print(len(calls))
PYEOF
fp() { CG=$CG CUTGATE_REPOS="{\"scr\":{\"path\":\"$RF\",\"ref\":\"refs/heads/main\",\"fetch\":[\"origin\",\"main\"],\"slug\":null,\"match\":[\"scr\"]}}" "$@" python3 $T/fetchprobe.py; }
[ "$(fp env CUTGATE_FETCH_MAX_AGE=300)" = 0 ] && ok fetch-skipped-fresh-fetchhead || no fetch-skipped-fresh-fetchhead
[ "$(fp env CUTGATE_FETCH_MAX_AGE=0)" = 1 ] && ok fetch-once-per-process || no fetch-once-per-process
card X9999-CARD0120-R2 "web cache card retry (#24)" "apps/web/src/cache/**"
python3 -I $CG dupcheck "$W/X9999-CARD0120-R2.brief.md" --no-fetch --asof "$(date -d '+1 sec' -Iseconds)" >"$T/out" 2>&1
grep -q 'X9999-CARD0120 ' "$T/out" && no "retry-is-not-dup $(cat $T/out)" || ok retry-is-not-dup
card X9999-CARD0130 "lock refusal" "apps/api/src/**" "EVIDENCE-ABSENT: fn refuse_network_lock"
[ "$(dup X9999-CARD0130)" = 3 ] && grep -q EVIDENCE "$T/out" && ok dup-evidence-on-tip || no "dup-evidence-on-tip $(cat $T/out)"
printf 'none\nNone\nn/a\n-\n' >"$R/placeholder-fixture.txt" && git -C "$R" add -A && git -C "$R" -c user.name=t -c user.email=t@t commit -qm "placeholder fixture"
card X9999-CARD1168 "placeholder none" "apps/api/src/aa/**" "EVIDENCE-ABSENT: none"
[ "$(dup X9999-CARD1168)" = 0 ] && ! grep -q EVIDENCE "$T/out" && ok placeholder-none-no-evidence || no "placeholder-none-no-evidence $(cat $T/out)"
card X9999-CARD8393 "placeholder paren" "apps/api/src/bb/**" "EVIDENCE-ABSENT: None (explained; long text)"
[ "$(dup X9999-CARD8393)" = 0 ] && ! grep -q EVIDENCE "$T/out" && ok placeholder-none-paren-no-evidence || no "placeholder-none-paren-no-evidence $(cat $T/out)"
card X9999-CARD6801 "placeholder na" "apps/api/src/cc/**" "EVIDENCE-ABSENT: n/a"
[ "$(dup X9999-CARD6801)" = 0 ] && ! grep -q EVIDENCE "$T/out" && ok placeholder-na-no-evidence || no "placeholder-na-no-evidence $(cat $T/out)"
card X9999-CARD5135 "placeholder dash" "apps/api/src/dd/**" "EVIDENCE-ABSENT: -"
[ "$(dup X9999-CARD5135)" = 0 ] && ! grep -q EVIDENCE "$T/out" && ok placeholder-dash-no-evidence || no "placeholder-dash-no-evidence $(cat $T/out)"
card X9999-CARD0131 "brand new pager widget (#25)" "apps/web/src/pager/**"
[ "$(dup X9999-CARD0131)" = 0 ] && ok ok-fresh-card || no "ok-fresh-card $(cat $T/out)"
git -C "$R" commit -q --allow-empty -m "re-vendor shared-stack layout checker into stack"
printf '# X9999-CARD0140-R4 (fable) Layout checker fix: land it UPSTREAM in shared-stack, then re-vendor into stack\nRepo /opt/mdaai/work/shopapp\nDID X\n' >"$W/X9999-CARD0140-R4.brief.md"
[ "$(dup X9999-CARD0140-R4)" = 0 ] && ok ok-rround-title-only || no "ok-rround-title-only $(cat $T/out)"
printf '# X9999-CARD0141 (opus) Layout checker fix: land it UPSTREAM in shared-stack, then re-vendor into stack\nRepo /opt/mdaai/work/shopapp\nDID X\n' >"$W/X9999-CARD0141.brief.md"
[ "$(dup X9999-CARD0141)" = 0 ] && ok ok-title-only-no-files || no "ok-title-only-no-files $(cat $T/out)"
echo a3 >>"$R/apps/web/src/queue.ts"
git -C "$R" commit -qam "X9999-CARD3845: web queue retry (#26)"
card X9999-CARD77241 "web queue parent (#26)" "apps/web/src/**"
card X9999-CARD77241-AF1 "web queue parent (#26)" "apps/web/src/**"
[ "$(dup X9999-CARD77241-AF1)" = 0 ] && ok case-af-round-sibling-issue-ok || no "case-af-round-sibling-issue-ok $(cat $T/out)"
card X9999-CARD49581 "web queue new card (#26)" "apps/web/src/**"
[ "$(dup X9999-CARD49581)" = 3 ] && grep -q ISSUE-FIXED "$T/out" && ok case-new-card-still-dup || no "case-new-card-still-dup $(cat $T/out)"
unset CUTGATE_WORKERS CUTGATE_SRC CUTGATE_GH_CACHE CUTGATE_GH_CMD CUTGATE_REPOS

R=$T/xr
git init -q "$R" && mkdir -p "$R/src" && echo a >"$R/src/a.zig" && echo b >"$R/b.md" && git -C "$R" add -A &&
  git -C "$R" -c user.name=t -c user.email=t@t commit -qm init && git -C "$R" branch -M main
export CUTGATE_REPOS="{\"scr\":{\"path\":\"$R\",\"ref\":\"refs/heads/main\",\"fetch\":null,\"slug\":null,\"match\":[\"scr\"]}}"
mkbrief() {
  cat >"$T/$1.brief.md" <<EOF
# $1
<!-- lane-prefix:start scr -->
REPO scr
<!-- lane-prefix:end -->
TIER sonnet
LANE: A
WORKTREE: none
DEPENDS: ${4:--}
LAND-GROUP: g
CI-GROUP: ${5:-g}
CI: ${6:-group}
FILES: $2
$3
EVIDENCE-ABSENT: x
ACCEPT: y
TEST: z
Last line exactly: \`DID $1 x\` or \`DIDNT $1 WHY:OWN y\`
EOF
}
mkbrief X1 "src/a.zig b.md" "NEW: -"
python3 -I $CG filescheck "$T/X1.brief.md" >/dev/null && ok filescheck-pass || no filescheck-pass
mkbrief X2 "src/a.zig src/nope.zig" "NEW: -"
out=$(python3 -I $CG filescheck "$T/X2.brief.md")
[ $? = 5 ] && grep -q "WHY:FILES.*src/nope.zig" <<<"$out" && ok filescheck-missing-refused || no "filescheck-missing-refused $out"
mkbrief X3 "src/a.zig src/new.zig src/made.zig" "NEW: src/new.zig
MADE-BY: src/made.zig=X1 (made earlier)"
python3 -I $CG filescheck "$T/X3.brief.md" >/dev/null && ok filescheck-new-and-madeby || no filescheck-new-and-madeby
mkbrief X9999-CARD6957 "state/out/X9999-CARD6957/**" "NEW: -"
python3 -I $CG filescheck "$T/X9999-CARD6957.brief.md" >/dev/null && ok filescheck-out-own-accepted || no filescheck-out-own-accepted
mkbrief X9999-CARD4275 "state/out/OTHER/**" "NEW: -"
out=$(python3 -I $CG filescheck "$T/X9999-CARD4275.brief.md")
[ $? = 5 ] && grep -q "WHY:FILES.*another card" <<<"$out" && ok filescheck-out-other-refused || no "filescheck-out-other-refused $out"
out=$(python3 -I $CG briefcheck "$T/X9999-CARD6957.brief.md" 2>&1)
grep -q "state/out/X9999-CARD6957.*not in" <<<"$out" && no "briefcheck-out-own-no-notin $out" || ok briefcheck-out-own-no-notin
sed 's/^REPO scr/REPO zzz/' "$T/X1.brief.md" >"$T/X4.brief.md"
python3 -I $CG filescheck "$T/X4.brief.md" >/dev/null
[ $? = 5 ] && ok filescheck-unknown-repo-refused || no filescheck-unknown-repo-refused
python3 -I -c "import sys;sys.path.insert(0,'$ROOT/bin/main-ops');import cutgate as c;g=c.REPOS['examplelib'];assert g['path']=='/opt/mdaai/work/mirrors/examplelib.git' and g['ref']=='refs/heads/main'" && ok repos-examplelib-mirror || no repos-examplelib-mirror
python3 -I $CG fieldcheck "$T/X1.brief.md" >/dev/null && ok fieldcheck-pass || no fieldcheck-pass
grep -v '^TEST:' "$T/X1.brief.md" >"$T/X5.brief.md"
out=$(python3 -I $CG fieldcheck "$T/X5.brief.md")
[ $? = 5 ] && grep -q "missing TEST" <<<"$out" && ok fieldcheck-missing-field-refused || no "fieldcheck-missing-field-refused $out"
sed '$d' "$T/X1.brief.md" >"$T/X6.brief.md"
python3 -I $CG fieldcheck "$T/X6.brief.md" >/dev/null
[ $? = 5 ] && ok fieldcheck-no-final-line-refused || no fieldcheck-no-final-line-refused
mkbrief Y1 a.md "" - g none
mkbrief Y2 b.md "" - g group
printf 'order\tid\n1\tY1\n2\tY2\n' >"$T/L1.tsv"
printf 'order\tid\n1\tY2\n2\tY1\n' >"$T/L2.tsv"
python3 -I $CG fieldcheck --launch "$T/L1.tsv" "$T/Y1.brief.md" "$T/Y2.brief.md" >/dev/null && ok fieldcheck-group-last-pass || no fieldcheck-group-last-pass
out=$(python3 -I $CG fieldcheck --launch "$T/L2.tsv" "$T/Y1.brief.md" "$T/Y2.brief.md")
[ $? = 5 ] && grep -q "not last" <<<"$out" && ok fieldcheck-group-not-last-refused || no "fieldcheck-group-not-last-refused $out"
mkbrief Y3 a.md "" - g none
out=$(python3 -I $CG fieldcheck "$T/Y1.brief.md" "$T/Y3.brief.md")
[ $? = 5 ] && grep -q "0 .CI: group" <<<"$out" && ok fieldcheck-no-group-card-refused || no "fieldcheck-no-group-card-refused $out"
mkbrief Y4 a.md "" - g group
out=$(python3 -I $CG fieldcheck "$T/Y2.brief.md" "$T/Y4.brief.md")
[ $? = 5 ] && grep -q "2 .CI: group" <<<"$out" && ok fieldcheck-two-group-cards-refused || no "fieldcheck-two-group-cards-refused $out"
python3 -I $CG prefixcheck "$T/Y1.brief.md" "$T/Y2.brief.md" >/dev/null && ok prefixcheck-pass || no prefixcheck-pass
sed 's/^REPO scr/REPO scr more/' "$T/Y2.brief.md" >"$T/Y5.brief.md"
out=$(python3 -I $CG prefixcheck "$T/Y1.brief.md" "$T/Y5.brief.md")
[ $? = 5 ] && grep -q differs <<<"$out" && ok prefixcheck-differs-refused || no "prefixcheck-differs-refused $out"
sed 's/^REPO scr/REPO scr 01.01 00:00/' "$T/Y1.brief.md" >"$T/Y6.brief.md"
out=$(python3 -I $CG prefixcheck "$T/Y6.brief.md")
[ $? = 5 ] && grep -q "date or time" <<<"$out" && ok prefixcheck-time-refused || no "prefixcheck-time-refused $out"
export CUTGATE_WORKERS=$T/w
mkdir -p "$CUTGATE_WORKERS"
mk() {
  printf '# %s\nREPO scr\nDEPENDS: %s\nFILES: %s\n' "$1" "${4:--}" "$3" >"$CUTGATE_WORKERS/$1.brief.md"
}
mk W9999-CARD101 A src/a.zig
mk W9999-CARD102 B src/a.zig
mk W9999-CARD103 B b.md
mk W9999-CARD104 C src/a.zig W9999-CARD101
printf 'order\tid\tdepends\tparallel-lane\n1\tW9999-CARD101\t-\tA\n2\tW9999-CARD103\t-\tB\n3\tW9999-CARD104\tW9999-CARD101\tC\n' >"$T/ov-ok.tsv"
python3 -I $CG overlapcheck "$T/ov-ok.tsv" >/dev/null && ok overlapcheck-dependent-and-disjoint-pass || no overlapcheck-dependent-and-disjoint-pass
printf 'order\tid\tdepends\tparallel-lane\n1\tW9999-CARD101\t-\tA\n2\tW9999-CARD102\t-\tB\n' >"$T/ov-bad.tsv"
out=$(python3 -I $CG overlapcheck "$T/ov-bad.tsv")
[ $? = 5 ] && grep -q "W9999-CARD101.*W9999-CARD102.*src/a.zig" <<<"$out" && ok overlapcheck-shared-file-refused || no "overlapcheck-shared-file-refused $out"
unset CUTGATE_WORKERS CUTGATE_REPOS

mkdir -p "$T/sv"
svb() { printf '# %s t\nREPO shopapp\nFILES: a.rs\n%sTEST: %s\n' "$1" "$3" "$2" >"$T/sv/$1.brief.md"; }
svb S1 'cd apps/core && cargo test -p app-image' ""
svb S2 'cd apps/core && cargo test -p app-image' $'SERVICES: postgres\n'
svb S3 'cd apps/android && ./gradlew test' ""
svb S4 'TEST_POSTGRES_URL=x bun test' ""
svl() { CUTGATE_WORKERS=$T/sv CUTGATE_OUT=$T/none python3 -I $CG launchcheck "$1"; }
out=$(svl S1)
[ $? = 9 ] && grep -q 'WHY:SERVICES' <<<"$out" && ok services-cargo-refused || no "services-cargo-refused $out"
svl S2 >/dev/null && ok services-postgres-ok || no services-postgres-ok
svl S3 >/dev/null && ok services-gradle-ok || no services-gradle-ok
out=$(svl S4)
[ $? = 9 ] && ok services-envvar-refused || no "services-envvar-refused $out"
SERVICES_OK=none svl S1 >/dev/null && ok services-override-ok || no services-override-ok
mkdir -p "$T/sv2"
for k in SV1 SV2; do
  printf '# W9-%s (sonnet) t\nREPO shopapp\nFILES: a.rs\nTEST: cd apps/server && cargo test -p app-image\nSERVICES: postgres\nDID W9-%s\n' "$k" "$k" >"$T/sv2/W9-$k.brief.md"
  CUTGATE_WORKERS=$T/sv2 CUTGATE_OUT=$T/none python3 -I $CG launchcheck W9-$k >/dev/null
  [ $? != 9 ] && ok services-$k-passes || no services-$k-passes
done

BC="python3 -I $CG briefcheck"
FX=$T/bc
mkdir -p "$FX/r" "$FX/o"
rp=0
for spec in A1:scripts/a.test.mjs:scripts/a.mjs A2:pkg/b/check.test.mjs:pkg/b/check.mjs A3:scripts/c.test.mjs:scripts/c.mjs; do
  [ -d /opt/mdaai/work/shopapp ] || {
    echo "SKIP briefcheck-replay and -parity: they read a project in /opt/mdaai/work/shopapp and there is none"
    break
  }
  k=${spec%%:*} tok=${spec#*:} impl=${tok#*:} tok=${tok%%:*}
  id=W9999-CARD03$k
  mkdir -p "$FX/ok" "$FX/bad" "$FX/state"
  printf '# %s (sonnet) frozen fixture\nROLE: worker\nREPO shopapp\nWORKTREE: /opt/mdaai/work/worktrees/%s (branch card/%s)\nFILES: %s %s\nTEST: bun test %s\nDATASAFE: P1 fixture only\nDID %s\n' "$id" "$id" "$id" "$impl" "$tok" "$tok" "$id" >"$FX/ok/$id.brief.md"
  sed "s#[[:space:]]$tok##g" "$FX/ok/$id.brief.md" >"$FX/bad/$id.brief.md"
  o1=$(DUP_OK=1 DATASAFE_OK=1 TESTNEIGHBOR_OK=1 $BC "$FX/ok/$id.brief.md" 2>&1)
  r1=$?
  o2=$(DUP_OK=1 DATASAFE_OK=1 TESTNEIGHBOR_OK=1 $BC "$FX/bad/$id.brief.md" 2>&1)
  r2=$?
  l1=$(cd /tmp && CLAUDE_DRY=1 LOAD_OK=fixture-not-live-load NO_WORKTREE_OK=1 SELFLAND_OK=fixture-reads-main-checkout-only DUP_OK=1 DATASAFE_OK=1 MDAAI_STATE_DIR="$FX/state" $ROOT/bin/main-ops/claude-worker.sh $id sonnet "$FX/ok/$id.brief.md" /opt/mdaai/work/shopapp 2>&1 | grep -c "WHY:TESTFILES")
  l2=$(cd /tmp && CLAUDE_DRY=1 LOAD_OK=fixture-not-live-load NO_WORKTREE_OK=1 SELFLAND_OK=fixture-reads-main-checkout-only DUP_OK=1 DATASAFE_OK=1 MDAAI_STATE_DIR="$FX/state" $ROOT/bin/main-ops/claude-worker.sh $id sonnet "$FX/bad/$id.brief.md" /opt/mdaai/work/shopapp 2>&1 | grep -c "WHY:TESTFILES")
  if [ $r1 = 0 ] && [ $r2 = 9 ] && grep -q "^REFUSED $id WHY:TESTFILES" <<<"$o2" && grep -q "^OK $id" <<<"$o1"; then
    ok "briefcheck-replay-$k"
    rp=$((rp + 1))
  else no "briefcheck-replay-$k r1=$r1 r2=$r2 $o1 $o2"; fi
  [ "$l1" = 0 ] && [ "$l2" -ge 1 ] && ok "briefcheck-parity-$k" || no "briefcheck-parity-$k launcher ok=$l1 bad=$l2"
done
echo "replay=$rp/3"

printf -- '- 01.01 | ZZ-DONE-KEY | zorgblat frobnicator | evidence\n' >"$FX/DONE.md"
printf '# W9-DN1 (sonnet) fix the zorgblat frobnicator\nROLE: cutter\nFILES: bin/main-ops/x.sh\nDID W9-DN1\n' >"$FX/o/W9-DN1.brief.md"
out=$(DONE_FILE=$FX/DONE.md DUP_OK=1 $BC "$FX/o/W9-DN1.brief.md")
r=$?
[ $r = 9 ] && grep -q "WHY:DONE" <<<"$out" && ok briefcheck-done-refused || no "briefcheck-done-refused $out"
printf 'REOPEN: private/orders/INDEX.md\n' >>"$FX/o/W9-DN1.brief.md"
out=$(DONE_FILE=$FX/DONE.md DUP_OK=1 $BC "$FX/o/W9-DN1.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-DN1" <<<"$out" && ok briefcheck-reopen-ok || no "briefcheck-reopen-ok $out"

printf '# W9-PF1 (sonnet) t\nROLE: cutter\nFILES: please fix the thing everywhere\n' >"$FX/o/W9-PF1.brief.md"
out=$(DUP_OK=1 $BC "$FX/o/W9-PF1.brief.md")
r=$?
[ $r = 9 ] && grep -q "WHY:FILES" <<<"$out" && ok briefcheck-files-prose || no "briefcheck-files-prose $out"

R2=$FX/repo W2=$FX/workers
mkdir -p "$W2" "$R2/apps/web/src"
git init -q -b develop "$R2"
git -C "$R2" config user.email t@t
git -C "$R2" config user.name t
echo a >"$R2/apps/web/src/o.ts"
git -C "$R2" add -A
git -C "$R2" commit -qm init
sib() { printf '# %s (sonnet) %s\nREPO shopapp\nIssue: #11\nFILES: apps/web/src/o.ts apps/web/src/o.test.ts\nTESTFILES: n/a fixture\nDID %s\n' "$1" "$2" "$1" >"$W2/$1.brief.md"; }
sib W9-SB1 "widget alpha handling"
sib W9-SB2 "gadget omega rendering"
dupenv() { CUTGATE_WORKERS=$W2 CUTGATE_SRC=$FX/nosrc CUTGATE_GH_CMD=/bin/false CUTGATE_GH_CACHE=$FX/ghc.json CUTGATE_REPOS="{\"shopapp\": {\"path\": \"$R2\", \"ref\": \"refs/heads/develop\", \"fetch\": null, \"slug\": null, \"match\": [\"shopapp\"]}}" "$@"; }
out=$(dupenv $BC "$W2/W9-SB1.brief.md" 2>&1)
grep -q "WHY:DUP" <<<"$out" || echo "NOTE (e) control: no DUP without --round: $out"
out=$(dupenv $BC "$W2/W9-SB1.brief.md" "$W2/W9-SB2.brief.md" --round W9-SB1,W9-SB2 2>&1)
! grep -q "WHY:DUP" <<<"$out" && ok briefcheck-round-siblings-no-dup || no "briefcheck-round-siblings-no-dup $out"

sib W9999-SD1 "refuse duplicate widget handling rendering pipeline"
sib W9999-SD2 "refuse duplicate widget handling rendering pipeline"
for x in W9999-SD1 W9999-SD2; do
  sed -i 's/#11/#12/' "$W2/$x.brief.md"
  printf 'WORKTREE: /opt/mdaai/work/worktrees/%s (branch card/%s)\n' $x $x >>"$W2/$x.brief.md"
done
out=$(ROUND_OK=1 dupenv $BC "$W2/W9999-SD1.brief.md" "$W2/W9999-SD2.brief.md" --round W9999-SD1,W9999-SD2 2>&1)
grep -q "^REFUSED W9999-SD2 WHY:DUP original=W9999-SD1 SIBLING" <<<"$out" && ! grep -q "^REFUSED W9999-SD1 WHY:DUP" <<<"$out" && ok briefcheck-round-dup || no "briefcheck-round-dup $out"

PW=$FX/pw
mkdir -p "$PW"
LANE=$ROOT/bin/main-ops/cardgate_lane.py
printf '# W9-PC-CUT (opus, ROLE: cutter) t\nROLE: cutter\n' >"$PW/W9-PC-CUT.brief.md"
printf '# W9-PA (sonnet) t\nWORKTREE: /opt/mdaai/work/worktrees/W9-PA (branch card/W9-PA)\nFILES: bin/main-ops/a.sh\nTESTFILES: n/a fixture\n' >"$PW/W9-PA.brief.md"
printf '# W9-PB (sonnet) t\nWORKTREE: /opt/mdaai/work/worktrees/W9-PB (branch card/W9-PB)\nFILES: please fix everything\n' >"$PW/W9-PB.brief.md"
pc() {
  echo "$1" >"$PW/W9-PC-CUT.result"
  CUTGATE_WORKERS=$PW CUTGATE_OUT=$FX/none DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE" post claude W9-PC-CUT "$ROOT" "$PW/W9-PC-CUT.result" >/dev/null 2>&1
  head -c 300 "$PW/W9-PC-CUT.result"
}
res=$(pc "DID W9-PC-CUT cards=W9-PA,W9-PB")
grep -q "^DIDNT W9-PC-CUT WHY:CUTCHECK REFUSED W9-PB WHY:FILES" <<<"$res" && ok briefcheck-post-rewrites || no "briefcheck-post-rewrites $res"
res=$(pc "DID W9-PC-CUT cards=W9-PA")
grep -q "^DID W9-PC-CUT" <<<"$res" && ok briefcheck-post-all-ok-keeps-did || no "briefcheck-post-all-ok $res"
res=$(pc "DID W9-PC-CUT cards=transferred:shopapp#5")
grep -q "^DID W9-PC-CUT" <<<"$res" && ok briefcheck-post-transferred-keeps-did || no "briefcheck-post-transferred $res"
res=$(pc "DID W9-PC-CUT cards=W9-PA,W9-GONE")
grep -q "^DIDNT W9-PC-CUT WHY:CUTCHECK no brief W9-GONE" <<<"$res" && ok briefcheck-post-missing-brief || no "briefcheck-post-missing $res"

LANE2=$(cd "$(dirname "$0")" && pwd)/cardgate_lane.py
pc2() {
  echo "$1" >"$PW/W9-PC-CUT.result"
  CUTGATE_WORKERS=$PW CUTGATE_OUT=$FX/none DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude W9-PC-CUT /opt/mdaai/hq "$PW/W9-PC-CUT.result" >/dev/null 2>&1
  head -c 300 "$PW/W9-PC-CUT.result"
}
res=$(pc2 "DID W9-PC-CUT")
grep -q "^DIDNT W9-PC-CUT WHY:CUTCHECK" <<<"$res" && ok cutcheck-no-cards || no "cutcheck-no-cards $res"
res=$(pc2 "DID W9-PC-CUT cards=")
grep -q "^DIDNT W9-PC-CUT WHY:CUTCHECK" <<<"$res" && ok cutcheck-empty-cards || no "cutcheck-empty-cards $res"
res=$(pc2 "DID W9-PC-CUT cards=none")
grep -q "^DID W9-PC-CUT" <<<"$res" && ok cutcheck-cards-none || no "cutcheck-cards-none $res"
res=$(pc2 "DID W9-PC-CUT cards=transferred:shopapp#3")
grep -q "^DID W9-PC-CUT" <<<"$res" && ok cutcheck-transferred || no "cutcheck-transferred $res"
printf '# W9-PN (sonnet) t\nROLE: worker\n' >"$PW/W9-PN.brief.md"
echo "DID W9-PN sha=abc" >"$PW/W9-PN.result"
CUTGATE_WORKERS=$PW CUTGATE_OUT=$FX/none DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude W9-PN /opt/mdaai/hq "$PW/W9-PN.result" >/dev/null 2>&1
grep -q "^DID W9-PN" "$PW/W9-PN.result" && ok noncutter-no-cards || no "noncutter-no-cards $(cat $PW/W9-PN.result)"

printf '# W9-SL1 (sonnet) t\nROLE: worker. cwd /opt/mdaai/hq\nFILES: bin/main-ops/x.sh\nDID W9-SL1\n' >"$FX/o/W9-SL1.brief.md"
out=$(DUP_OK=1 TESTFILES_OK=1 $BC "$FX/o/W9-SL1.brief.md")
grep -q "^REFUSED W9-SL1 WHY:SELFLAND" <<<"$out" && ok briefcheck-selfland-refused || no "briefcheck-selfland-refused $out"
printf '# W9-SL2 (sonnet) t\nROLE: worker\nWORKTREE: /opt/mdaai/work/worktrees/W9-SL2 (branch card/W9-SL2)\nFILES: bin/main-ops/x.sh\nDID W9-SL2\n' >"$FX/o/W9-SL2.brief.md"
out=$(DUP_OK=1 TESTFILES_OK=1 $BC "$FX/o/W9-SL2.brief.md")
! grep -q "WHY:SELFLAND" <<<"$out" && ok briefcheck-selfland-worktree-ok || no "briefcheck-selfland-worktree-ok $out"
printf '# W9-SL3-CUT (sonnet) t\nROLE: cutter\ncwd /opt/mdaai/hq\nFILES: bin/main-ops/x.sh\nDID W9-SL3-CUT\n' >"$FX/o/W9-SL3-CUT.brief.md"
out=$(DUP_OK=1 TESTFILES_OK=1 $BC "$FX/o/W9-SL3-CUT.brief.md")
! grep -q "WHY:SELFLAND" <<<"$out" && ok briefcheck-selfland-cutter-exempt || no "briefcheck-selfland-cutter-exempt $out"

TA() {
  printf '# %s (sonnet) t\nROLE: cutter\nFILES: bin/main-ops/x.sh\nTEST: %s\nDID %s\n' "$1" "$2" "$1" >"$FX/o/$1.brief.md"
  DUP_OK=1 DATASAFE_OK=1 $BC "$FX/o/$1.brief.md"
}
out=$(TA W9-TA1-CUT "bash bin/main-ops/test-cardgate-lane.sh")
r=$?
[ $r = 9 ] && grep -q "WHY:TESTARGS" <<<"$out" && ok briefcheck-testargs-refused || no "briefcheck-testargs-refused rc=$r $out"
out=$(TA W9-TA2-CUT "bash bin/main-ops/test-cutgate.sh && bash bin/main-ops/test-cardgate-lane.sh claude")
! grep -q "WHY:TESTARGS" <<<"$out" && ok briefcheck-testargs-with-args-ok || no "briefcheck-testargs-with-args-ok $out"
printf '#!/bin/bash\nX=${2:?usage: x.sh <a> <b>}\necho "$X"\n' >"$T/needs2.sh"
out=$(TA W9-TA3-CUT "bash $T/needs2.sh one")
grep -q "WHY:TESTARGS" <<<"$out" && ok briefcheck-testargs-autodetect-refused || no "briefcheck-testargs-autodetect-refused $out"
out=$(TA W9-TA4-CUT "bash $T/needs2.sh one two")
! grep -q "WHY:TESTARGS" <<<"$out" && ok briefcheck-testargs-autodetect-ok || no "briefcheck-testargs-autodetect-ok $out"
out=$(TESTARGS_OK=1 TA W9-TA5-CUT "bash bin/main-ops/test-cardgate-lane.sh")
! grep -q "WHY:TESTARGS" <<<"$out" && ok briefcheck-testargs-env-ok || no "briefcheck-testargs-env-ok $out"
out=$(TA W9-TC1-CUT 'bash bin/main-ops/test-cutgate.sh  (cargo through `htim wait-active --limit 20m --summary --`; x)')
! grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testcmd-hint-ok || no "briefcheck-testcmd-hint-ok $out"
out=$(TA W9-TC2-CUT 'bash bin/main-ops/test-cutgate.sh `bash bin/main-ops/test-cardgate-lane.sh claude`')
r=$?
[ $r = 9 ] && grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testcmd-differs-refused || no "briefcheck-testcmd-differs-refused rc=$r $out"
out=$(TA W9-TC3-CUT 'htim wait-active --limit 20m --summary --')
r=$?
[ $r = 9 ] && grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testcmd-bare-htim-refused || no "briefcheck-testcmd-bare-htim-refused rc=$r $out"
out=$(TA W9-TC4-CUT 'wait-active')
grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testcmd-bare-waitactive-refused || no "briefcheck-testcmd-bare-waitactive-refused $out"
out=$(TESTCMD_OK=1 TA W9-TC5-CUT 'htim wait-active --limit 20m --summary --')
! grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testcmd-env-ok || no "briefcheck-testcmd-env-ok $out"
out=$(TA W9-TC6-CUT 'bash bin/main-ops/test-cardgate-owncheck.sh && bash bin/main-ops/test-cutgate.sh')
! grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testcmd-normal-ok || no "briefcheck-testcmd-normal-ok $out"
out=$(TA W9-TL1-CUT 'git grep -q foo ; test $? -eq 1 && true')
r=$?
[ $r = 9 ] && grep -q "WHY:TESTCMD" <<<"$out" && grep -q "shell list" <<<"$out" && grep -q "sh -c" <<<"$out" && ok briefcheck-testlist-refused || no "briefcheck-testlist-refused rc=$r $out"
out=$(TA W9-TL2-CUT "\`sh -c 'git grep -q foo; test \$? -eq 1 && true'\`")
! grep -q "WHY:TEST" <<<"$out" && ok briefcheck-testlist-backticked-ok || no "briefcheck-testlist-backticked-ok $out"
out=$(TA W9-TL3-CUT 'bash bin/main-ops/test-cutgate.sh ; then check the log')
! grep -q "WHY:TESTCMD" <<<"$out" && ok briefcheck-testlist-prose-semi-ok || no "briefcheck-testlist-prose-semi-ok $out"

mkdir -p "$FX/g1/w"
printf '# W9-C1-CUT (sonnet) t\nROLE: cutter\nFILES: bin/main-ops/x.sh\nTEST: run `mountpoint` style prose\nTESTSPEC: more prose\nTEST: bash bin/main-ops/test-cutgate.sh\nDID x\n' >"$FX/g1/W9-C1-CUT.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 $BC "$FX/g1/W9-C1-CUT.brief.md")
r=$?
[ $r != 0 ] && grep -q "REFUSED W9-C1-CUT WHY:TEST" <<<"$out" && ok case-briefcheck-two-test-refused || no "case-briefcheck-two-test-refused rc=$r $out"
cp "$FX/g1/W9-C1-CUT.brief.md" "$FX/g1/w/W9-C1-CUT.brief.md"
out=$(CUTGATE_WORKERS=$FX/g1/w CUTGATE_OUT=$FX/g1/r python3 -I $CG launchcheck W9-C1-CUT)
r=$?
[ $r != 0 ] && grep -q "WHY:TEST" <<<"$out" && ok case-launchcheck-two-test-refused || no "case-launchcheck-two-test-refused rc=$r $out"
out=$(TESTCOUNT_OK=x CUTGATE_WORKERS=$FX/g1/w CUTGATE_OUT=$FX/g1/r python3 -I $CG launchcheck W9-C1-CUT)
! grep -q "WHY:TEST" <<<"$out" && ok case-launchcheck-override || no "case-launchcheck-override $out"
out=$(cd "$(dirname "$CG")" && python3 -I -c "import sys;sys.path.insert(0,'.');import cardgate;print(cardgate.brief_test_cmd('$FX/g1/W9-C1-CUT.brief.md'))")
[ "$out" = None ] && ok case-brief-test-cmd-none || no "case-brief-test-cmd-none $out"
printf '# W9-C1B-CUT (sonnet) t\nROLE: cutter\nFILES: bin/main-ops/x.sh\nTESTSPEC: prose\nTESTFILES: bin/main-ops/x.sh\nTEST: bash bin/main-ops/test-cutgate.sh\nDID x\n' >"$FX/g1/W9-C1B-CUT.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 $BC "$FX/g1/W9-C1B-CUT.brief.md")
! grep -q "WHY:TEST\b" <<<"$out" && ok case-briefcheck-one-test-ok || no "case-briefcheck-one-test-ok $out"
out=$(cd "$(dirname "$CG")" && python3 -I -c "import sys;sys.path.insert(0,'.');import cardgate;print(cardgate.brief_test_cmd('$FX/g1/W9-C1B-CUT.brief.md'))")
[ "$out" = "bash bin/main-ops/test-cutgate.sh" ] && ok case-brief-test-cmd-one || no "case-brief-test-cmd-one $out"

out=$(python3 -I "$(dirname "$CG")/../../tests/main-ops/test_cutgate_plus_sep.py" 2>&1)
[ $? = 0 ] && ok case-plus-sep-refused || no "case-plus-sep-refused $out"

mkdir -p "$FX/g2/w" "$FX/g2/r"
printf '# W9-C2-CUT (opus) cut\nROLE: cutter\nFILES: state/workers/W9-X*.brief.md\nLast line exactly: `DID W9-C2-CUT briefs=<n> ids=<list> sha=<commit>` or `DIDNT W9-C2-CUT WHY:<r>`\n' >"$FX/g2/w/W9-C2-CUT.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 $BC "$FX/g2/w/W9-C2-CUT.brief.md")
r=$?
[ $r != 0 ] && grep -q "REFUSED W9-C2-CUT WHY:CUTLINE" <<<"$out" && ok case-briefcheck-no-cards-refused || no "case-briefcheck-no-cards-refused rc=$r $out"
out=$(CUTGATE_WORKERS=$FX/g2/w CUTGATE_OUT=$FX/g2/r python3 -I $CG launchcheck W9-C2-CUT)
r=$?
[ $r = 11 ] && grep -q "REFUSED W9-C2-CUT WHY:CUTLINE" <<<"$out" && ok case-launchcheck-no-cards-refused || no "case-launchcheck-no-cards-refused rc=$r $out"
out=$(CUTLINE_OK=x CUTGATE_WORKERS=$FX/g2/w CUTGATE_OUT=$FX/g2/r python3 -I $CG launchcheck W9-C2-CUT)
r=$?
[ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok case-launchcheck-override || no "case-launchcheck-override rc=$r $out"
printf '# W9-C2B-CUT (opus) cut\nROLE: cutter\nFILES: state/workers/W9-X*.brief.md\nLast line exactly: `DID W9-C2B-CUT cards=<ids> sha=<commit>` or `DIDNT W9-C2B-CUT WHY:<r>`\n' >"$FX/g2/w/W9-C2B-CUT.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 $BC "$FX/g2/w/W9-C2B-CUT.brief.md")
! grep -q "WHY:CUTLINE" <<<"$out" && ok case-briefcheck-with-cards-ok || no "case-briefcheck-with-cards-ok $out"
out=$(CUTGATE_WORKERS=$FX/g2/w CUTGATE_OUT=$FX/g2/r python3 -I $CG launchcheck W9-C2B-CUT)
r=$?
[ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok case-launchcheck-with-cards-ok || no "case-launchcheck-with-cards-ok rc=$r $out"
printf '# W9-C2W (sonnet) worker\nROLE: worker\nWORKTREE: /opt/mdaai/work/worktrees/W9-C2W (branch card/W9-C2W)\nFILES: bin/main-ops/x.sh\nLast line exactly: `DID W9-C2W sha=<commit>` or `DIDNT W9-C2W WHY:<r>`\n' >"$FX/g2/w/W9-C2W.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 $BC "$FX/g2/w/W9-C2W.brief.md")
! grep -q "WHY:CUTLINE" <<<"$out" && ok case-noncutter-briefcheck-ok || no "case-noncutter-briefcheck-ok $out"
out=$(CUTGATE_WORKERS=$FX/g2/w CUTGATE_OUT=$FX/g2/r python3 -I $CG launchcheck W9-C2W)
! grep -q "WHY:CUTLINE" <<<"$out" && ok case-noncutter-launchcheck-ok || no "case-noncutter-launchcheck-ok $out"
printf '# W9-C2F (opus) files-only cutter\nFILES: state/workers/W9-Y*.brief.md\nFinal line exactly: `DID W9-C2F briefs=<n>` or `DIDNT W9-C2F WHY:<r>`\n' >"$FX/g2/w/W9-C2F.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 $BC "$FX/g2/w/W9-C2F.brief.md")
grep -q "REFUSED W9-C2F WHY:CUTLINE" <<<"$out" && ok case-files-only-cutter-refused || no "case-files-only-cutter-refused $out"

for spec in 'n:<n>' 'count:<count>' 'N:N' 'digits:3' 'regex:\d+'; do
  tag=${spec%%:*} val=${spec#*:}
  cid="W9-CL2C-${tag^^}-CUT"
  printf '# %s (opus) cut\nROLE: cutter\nFILES: state/workers/W9-X*.brief.md\nRESULT: last line exactly `DID %s cards=%s cutgate=PASS` or `DIDNT %s WHY:<r>`\n' "$cid" "$cid" "$val" "$cid" >"$FX/g2/w/$cid.brief.md"
  out=$(DUP_OK=1 DATASAFE_OK=1 $BC "$FX/g2/w/$cid.brief.md")
  r=$?
  [ $r != 0 ] && grep -q "REFUSED $cid WHY:CUTLINE" <<<"$out" && grep -q "cards=<ids>|none|transferred:<repo>#<n>" <<<"$out" && ok "cutline2-count-$tag-refused" || no "cutline2-count-$tag-refused rc=$r $out"
done
out=$(CUTGATE_WORKERS=$FX/g2/w CUTGATE_OUT=$FX/g2/r python3 -I $CG launchcheck W9-CL2C-N-CUT)
r=$?
[ $r = 11 ] && grep -q "REFUSED W9-CL2C-N-CUT WHY:CUTLINE" <<<"$out" && ok cutline2-launchcheck-count-refused || no "cutline2-launchcheck-count-refused rc=$r $out"
out=$(CUTLINE_OK=x CUTGATE_WORKERS=$FX/g2/w CUTGATE_OUT=$FX/g2/r python3 -I $CG launchcheck W9-CL2C-N-CUT)
r=$?
[ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok cutline2-launchcheck-override || no "cutline2-launchcheck-override rc=$r $out"
for spec in 'ids:<ids>' 'commalist:<comma list of ids>' 'idlist:<id,...>'; do
  tag=${spec%%:*} val=${spec#*:}
  cid="W9-CL2A-${tag^^}-CUT"
  printf '# %s (opus) cut\nROLE: cutter\nFILES: state/workers/W9-X*.brief.md\nRESULT: last line exactly `DID %s cards=%s cutgate=PASS` or `DIDNT %s WHY:<r>`\n' "$cid" "$cid" "$val" "$cid" >"$FX/g2/w/$cid.brief.md"
  out=$(DUP_OK=1 DATASAFE_OK=1 $BC "$FX/g2/w/$cid.brief.md")
  r=$?
  [ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok "cutline2-ids-$tag-ok" || no "cutline2-ids-$tag-ok rc=$r $out"
done
res=$(pc2 "DID W9-PC-CUT cards=3 cutgate=PASS")
grep -q "^DIDNT W9-PC-CUT WHY:CUTCHECK DID without cards=<ids>|none|transferred:<repo>#<n>" <<<"$res" && ok cutline2-post-count-rewrites || no "cutline2-post-count-rewrites $res"

printf '# W9-C3 (sonnet)\nTEST: bash bin/x.sh -> 3/3\n' >"$FX/g2/W9-C3.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 $BC "$FX/g2/W9-C3.brief.md" 2>&1)
grep -q "WARN W9-C3: TEST line has '->'" <<<"$out" && ! grep -q "REFUSED.*W9-C3.*WHY:TEST " <<<"$out" && ok case-arrow-warn || no "case-arrow-warn $out"

scratch_warn() {
  printf '# W9-%s (sonnet)\n%b' "$1" "$2" >"$FX/g2/W9-$1.brief.md"
  out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 $BC "$FX/g2/W9-$1.brief.md" 2>&1)
  r=$?
}
scratch_warn S1 'WORKTREE: /opt/mdaai/work/worktrees/W9-S1\nOUT: /opt/mdaai/work/tmp/WX/\n'
grep -q "WARN W9-S1: output in scratch /opt/mdaai/work/tmp/" <<<"$out" && ! grep -qi "REFUSED.*scratch" <<<"$out" && ok case-out-warn || no "case-out-warn $out"
scratch_warn S2 'WORKTREE: /opt/mdaai/work/worktrees/W9-S2\nACCEPT: release dir /opt/mdaai/work/tmp/WX/release/ exists\n'
grep -q "WARN W9-S2: output in scratch" <<<"$out" && ! grep -qi "REFUSED.*scratch" <<<"$out" && ok case-accept-warn || no "case-accept-warn $out"
scratch_warn S3 'READ: /opt/mdaai/work/tmp/WX/notes\nLESSONS: see /opt/mdaai/work/tmp/WX\nROLE: x /opt/mdaai/work/tmp/WX\nTEST: `bash t.sh /opt/mdaai/work/tmp/WX/tmp`\n'
! grep -q "output in scratch" <<<"$out" && ok case-prose-no-warn || no "case-prose-no-warn $out"
scratch_warn S4 'OUT: state/out/WX/\n'
! grep -q "output in scratch" <<<"$out" && ok case-out-ok-no-warn || no "case-out-ok-no-warn $out"

mkdir -p "$FX/g3/w" "$FX/g3/r"
printf '# J9999-CARD04CUT-AJ1 (opus) judge\nROLE: Opus judge for card W9999-CARD04CUT\nFILES: state/workers/W9999-CARD06*.brief.md\nLast line exactly: `DID J9999-CARD04CUT-AJ1 GOOD|BAD` or `DIDNT J9999-CARD04CUT-AJ1 WHY:<r>`\n' >"$FX/g3/w/J9999-CARD04CUT-AJ1.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 $BC "$FX/g3/w/J9999-CARD04CUT-AJ1.brief.md")
! grep -q "WHY:CUTLINE" <<<"$out" && ok case-judge-briefcheck-ok || no "case-judge-briefcheck-ok $out"
out=$(CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r python3 -I $CG launchcheck J9999-CARD04CUT-AJ1)
r=$?
[ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok case-judge-launchcheck-ok || no "case-judge-launchcheck-ok rc=$r $out"
cp "$FX/g3/w/J9999-CARD04CUT-AJ1.brief.md" "$FX/g3/w/J9999-CARD04CUT-AJ2.brief.md"
echo "DID J9999-CARD04CUT-AJ2 GOOD" >"$FX/g3/w/J9999-CARD04CUT-AJ2.result"
CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude J9999-CARD04CUT-AJ2 /opt/mdaai/hq "$FX/g3/w/J9999-CARD04CUT-AJ2.result" >/dev/null 2>&1
res=$(cat "$FX/g3/w/J9999-CARD04CUT-AJ2.result")
grep -q "^DID J9999-CARD04CUT-AJ2 GOOD$" <<<"$res" && ok case-judge-cutcheck-keeps-did || no "case-judge-cutcheck-keeps-did $res"
for suf in AF1 AC1 ACI1; do
  hid="W9999-CARD04CUT-$suf"
  printf '# %s (opus) fix\nFILES: state/workers/W9999-CARD06*.brief.md\nLast line exactly: `DID %s ok` or `DIDNT %s WHY:<r>`\n' "$hid" "$hid" "$hid" >"$FX/g3/w/$hid.brief.md"
  out=$(CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r python3 -I $CG launchcheck "$hid")
  r=$?
  [ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok "case-helper-$suf-launchcheck-ok" || no "case-helper-$suf-launchcheck-ok rc=$r $out"
  echo "DID $hid ok" >"$FX/g3/w/$hid.result"
  CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude "$hid" /opt/mdaai/hq "$FX/g3/w/$hid.result" >/dev/null 2>&1
  res=$(cat "$FX/g3/w/$hid.result")
  grep -q "^DID $hid ok$" <<<"$res" && ok "case-helper-$suf-cutcheck-ok" || no "case-helper-$suf-cutcheck-ok $res"
done
for role in judge reviewer; do
  rid="W9-CUT3-${role^^}"
  printf '# %s (opus) %s\nROLE: %s\nFILES: state/workers/W9-X*.brief.md\nLast line exactly: `DID %s GOOD` or `DIDNT %s WHY:<r>`\n' "$rid" "$role" "$role" "$rid" "$rid" >"$FX/g3/w/$rid.brief.md"
  out=$(CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r python3 -I $CG launchcheck "$rid")
  r=$?
  [ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok "case-role-$role-launchcheck-ok" || no "case-role-$role-launchcheck-ok rc=$r $out"
  echo "DID $rid GOOD" >"$FX/g3/w/$rid.result"
  CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude "$rid" /opt/mdaai/hq "$FX/g3/w/$rid.result" >/dev/null 2>&1
  res=$(cat "$FX/g3/w/$rid.result")
  grep -q "^DID $rid GOOD$" <<<"$res" && ok "case-role-$role-cutcheck-ok" || no "case-role-$role-cutcheck-ok $res"
done
printf '# W9999-CARD05CUT (sonnet) fix cutgate\nROLE: worker. REPO /opt/mdaai/hq\nWORKTREE: /opt/mdaai/work/worktrees/W9999-CARD05CUT (branch card/W9999-CARD05CUT)\nFILES: bin/main-ops/cutgate.py\nLast line exactly: `DID W9999-CARD05CUT <sha>` or `DIDNT W9999-CARD05CUT WHY:<r>`\n' >"$FX/g3/w/W9999-CARD05CUT.brief.md"
out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 $BC "$FX/g3/w/W9999-CARD05CUT.brief.md")
! grep -q "WHY:CUTLINE" <<<"$out" && ok case-worker-cutid-briefcheck-ok || no "case-worker-cutid-briefcheck-ok $out"
out=$(CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r python3 -I $CG launchcheck W9999-CARD05CUT)
r=$?
[ $r = 0 ] && ! grep -q "WHY:CUTLINE" <<<"$out" && ok case-worker-cutid-launchcheck-ok || no "case-worker-cutid-launchcheck-ok rc=$r $out"
echo "DID W9999-CARD05CUT abc1234" >"$FX/g3/w/W9999-CARD05CUT.result"
CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude W9999-CARD05CUT /opt/mdaai/hq "$FX/g3/w/W9999-CARD05CUT.result" >/dev/null 2>&1
res=$(cat "$FX/g3/w/W9999-CARD05CUT.result")
grep -q "^DID W9999-CARD05CUT abc1234$" <<<"$res" && ok case-worker-cutid-cutcheck-ok || no "case-worker-cutid-cutcheck-ok $res"
printf '# W9999-CARD04CUT (opus) cut\nROLE: cutter\nFILES: state/workers/W9999-CARD06*.brief.md\nLast line exactly: `DID W9999-CARD04CUT ok` or `DIDNT W9999-CARD04CUT WHY:<r>`\n' >"$FX/g3/w/W9999-CARD04CUT.brief.md"
out=$(CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r python3 -I $CG launchcheck W9999-CARD04CUT)
r=$?
[ $r = 11 ] && grep -q "REFUSED W9999-CARD04CUT WHY:CUTLINE" <<<"$out" && ok case-cutter-still-refused-launch || no "case-cutter-still-refused-launch rc=$r $out"
echo "DID W9999-CARD04CUT ok" >"$FX/g3/w/W9999-CARD04CUT.result"
CUTGATE_WORKERS=$FX/g3/w CUTGATE_OUT=$FX/g3/r DUP_OK=1 DATASAFE_OK=1 python3 -I "$LANE2" post claude W9999-CARD04CUT /opt/mdaai/hq "$FX/g3/w/W9999-CARD04CUT.result" >/dev/null 2>&1
res=$(cat "$FX/g3/w/W9999-CARD04CUT.result")
grep -q "^DIDNT W9999-CARD04CUT WHY:CUTCHECK" <<<"$res" && ok case-cutter-still-refused-cutcheck || no "case-cutter-still-refused-cutcheck $res"

DA=$T/case-a
mkdir -p "$DA/w" "$DA/src" "$DA/out/W9999-CARD02CUT4" "$DA/repo/apps/ios/src" "$DA/repo/apps/android/src" "$DA/repo/spec/tla"
git init -q -b develop "$DA/repo"
git -C "$DA/repo" config user.email t@t
git -C "$DA/repo" config user.name t
echo a >"$DA/repo/apps/ios/src/report.swift"
echo b >"$DA/repo/apps/android/src/report.kt"
echo c >"$DA/repo/spec/tla/form.tla"
git -C "$DA/repo" add -A
git -C "$DA/repo" commit -qm init
da_dup() {
  CUTGATE_WORKERS=$DA/w CUTGATE_SRC=$DA/src CUTGATE_OUT=$DA/out \
    CUTGATE_GH_CACHE=$DA/gh.json CUTGATE_GH_CMD=/bin/false \
    CUTGATE_REPOS="{\"shopapp\": {\"path\": \"$DA/repo\", \"ref\": \"refs/heads/develop\", \"fetch\": null, \"slug\": null, \"match\": [\"shopapp\"]}}" \
    python3 -I $CG dupcheck "$DA/w/$1.brief.md" --id "$1" --repo shopapp --no-fetch >"$DA/res" 2>&1
  echo $?
}
cat >"$DA/w/W9999-CARD0011.brief.md" <<'EOF'
# W9999-CARD0011 (sonnet-medium) Shopapp proof walk on develop build: #1 #2 #3, evidence only
ROLE: verifier
REPO: /opt/mdaai/work/shopapp
OUT: /opt/mdaai/hq/state/out/W9999-CARD0011/
DID W9999-CARD0011
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD0010.brief.md" <<'EOF'
# W9999-CARD0010 (sonnet-high) Shopapp #3: list view rendering fix
ROLE: worker
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
DID W9999-CARD0010
EOF
[ "$(da_dup W9999-CARD0010)" = 0 ] && ok case-evidence-vs-files-ok || no "case-evidence-vs-files-ok $(cat $DA/res)"

cat >"$DA/w/W9999-CARD111.brief.md" <<'EOF'
# W9999-CARD111 (other-model) stack gate #10 rows QA01 + QA02: draft model refs (no repo change)
ROLE: draft
REPO: /opt/mdaai/work/shopapp
OUT: /opt/mdaai/hq/state/out/W9999-CARD111/
DID W9999-CARD111
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD112.brief.md" <<'EOF'
# W9999-CARD112 (sonnet-medium) stack gate #10 row QA03: OrderModel model + offline check test
ROLE: worker
REPO: /opt/mdaai/work/shopapp
FILES: spec/tla/form.tla
DID W9999-CARD112
EOF
cat >"$DA/w/W9999-CARD121.brief.md" <<'EOF'
# W9999-CARD121 (sonnet-medium) stack gate #10 rows QA01 QA02 Android: bind feature tests
ROLE: worker
REPO: /opt/mdaai/work/shopapp
FILES: apps/android/src/report.kt
DID W9999-CARD121
EOF
printf 'id\tmodel\trepo\tdepends\twave\tparallel-lane\torder\nW9999-CARD111\tgemini\tshopapp\tnone\t0\tW9999-CARD111\t1\nW9999-CARD112\tsonnet\tshopapp\tnone\t0\tW9999-CARD112\t2\nW9999-CARD121\tsonnet\tshopapp\tW9999-CARD111\t0\tshopapp-emu\t3\n' >"$DA/out/W9999-CARD02CUT4/LAUNCH.tsv"
[ "$(da_dup W9999-CARD112)" = 0 ] && ok case-launch-tsv-sibling-ok || no "case-launch-tsv-sibling-ok $(cat $DA/res)"
[ "$(da_dup W9999-CARD121)" = 0 ] && ok case-launch-tsv-same-row-sibling-ok || no "case-launch-tsv-same-row-sibling-ok $(cat $DA/res)"

cat >"$DA/w/W9999-CARD131.brief.md" <<'EOF'
# W9999-CARD131 (sonnet) stack gate #11 row QA01: draft bindings
REPO: /opt/mdaai/work/shopapp
CONTEXT: Cut by W9999-CARD02CUT9 from plan.
DID W9999-CARD131
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD132.brief.md" <<'EOF'
# W9999-CARD132 (sonnet) stack gate #11 row QA01: Android bindings
REPO: /opt/mdaai/work/shopapp
FILES: apps/android/src/report.kt
CONTEXT: Cut by W9999-CARD02CUT9 from plan.
DID W9999-CARD132
EOF
[ "$(da_dup W9999-CARD132)" = 0 ] && ok case-cut-by-sibling-ok || no "case-cut-by-sibling-ok $(cat $DA/res)"
cat >"$DA/w/W9999-CARD141.brief.md" <<'EOF'
# W9999-CARD141 (sonnet) table view issue (#12)
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
CONTEXT: cut by MAIN
DID W9999-CARD141
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD142.brief.md" <<'EOF'
# W9999-CARD142 (sonnet) table view issue fix (#12)
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
CONTEXT: cut by MAIN
DID W9999-CARD142
EOF
[ "$(da_dup W9999-CARD142)" = 3 ] && grep -q 'LIVE-CARD' "$DA/res" && ok case-cut-by-main-not-excluded || no "case-cut-by-main-not-excluded $(cat $DA/res)"

cat >"$DA/w/W9999-CARD151.brief.md" <<'EOF'
# W9999-CARD151 (sonnet) table view update (#13)
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
DID W9999-CARD151
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD152.brief.md" <<'EOF'
# W9999-CARD152 (sonnet) table view update (#13)
REPO: /opt/mdaai/work/shopapp
FILES: apps/android/src/report.kt
DID W9999-CARD152
EOF
[ "$(da_dup W9999-CARD152)" = 0 ] && ok case-disjoint-files-ok || no "case-disjoint-files-ok $(cat $DA/res)"

cat >"$DA/w/W9999-CARD161.brief.md" <<'EOF'
# W9999-CARD161 (sonnet) list layout issue (#14)
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
DID W9999-CARD161
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD162.brief.md" <<'EOF'
# W9999-CARD162 (sonnet) another list layout change (#14)
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
DID W9999-CARD162
EOF
[ "$(da_dup W9999-CARD162)" = 3 ] && grep -q 'original=W9999-CARD161 LIVE-CARD' "$DA/res" && ok case-overlap-files-dup || no "case-overlap-files-dup $(cat $DA/res)"

cat >"$DA/w/W9999-CARD171.brief.md" <<'EOF'
# W9999-CARD171 (sonnet) stack gate #15 row QA03: draft order lifecycle bindings
REPO: /opt/mdaai/work/shopapp
OUT: /opt/mdaai/hq/state/out/W9999-CARD171/
DID W9999-CARD171
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD172.brief.md" <<'EOF'
# W9999-CARD172 (sonnet) stack gate #15 row QA03: implement OrderModel model
REPO: /opt/mdaai/work/shopapp
FILES: spec/tla/form.tla
DID W9999-CARD172
EOF
[ "$(da_dup W9999-CARD172)" = 3 ] && grep -q 'same row QA03' "$DA/res" && ok case-nofiles-same-row-dup || no "case-nofiles-same-row-dup $(cat $DA/res)"

cat >"$DA/w/W9999-CARD181.brief.md" <<'EOF'
# W9999-CARD181 (sonnet) form export reload error investigation (#16)
REPO: /opt/mdaai/work/shopapp
OUT: /opt/mdaai/hq/state/out/W9999-CARD181/
DID W9999-CARD181
EOF
sleep 1.1
cat >"$DA/w/W9999-CARD182.brief.md" <<'EOF'
# W9999-CARD182 (sonnet) form export reload error investigation (#16)
REPO: /opt/mdaai/work/shopapp
FILES: apps/ios/src/report.swift
DID W9999-CARD182
EOF
[ "$(da_dup W9999-CARD182)" = 3 ] && grep -q 'LIVE-CARD' "$DA/res" && ok case-nofiles-strict-title-dup || no "case-nofiles-strict-title-dup $(cat $DA/res)"

DB=$T/case-b
mkdir -p "$DB/w" "$DB/repo/apps/site/src/widget" "$DB/repo/apps/phone/android/app" "$DB/other/src"
git init -q -b develop "$DB/repo"
git -C "$DB/repo" config user.email t@t
git -C "$DB/repo" config user.name t
echo a >"$DB/repo/apps/site/src/widget/index.tsx"
echo b >"$DB/repo/apps/phone/android/app/Main.kt"
git -C "$DB/repo" add -A
git -C "$DB/repo" commit -qm init
git init -q -b main "$DB/other"
git -C "$DB/other" config user.email t@t
git -C "$DB/other" config user.name t
echo c >"$DB/other/src/main.py"
git -C "$DB/other" add -A
git -C "$DB/other" commit -qm init
fb_card() {
  printf '# %s (sonnet) test\nROLE: worker\nREPO: %s\nWORKTREE: /opt/mdaai/work/worktrees/%s (branch card/%s)\nFILES: %s\nTESTFILES: n/a fixture\n%s\nDID %s\n' "$1" "$2" "$1" "$1" "$3" "${4:-}" "$1" >"$DB/w/$1.brief.md"
}
run_fb() {
  DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 \
    CUTGATE_REPOS="{\"shopapp\": {\"path\": \"$DB/repo\", \"ref\": \"refs/heads/develop\", \"fetch\": null, \"slug\": null, \"match\": [\"shopapp\"]}}" \
    "$@"
}
fb_card W9-FB-MISS /opt/mdaai/work/shopapp "apps/site/src/qa/"
out=$(run_fb $BC "$DB/w/W9-FB-MISS.brief.md")
r=$?
[ $r = 9 ] && grep -q "REFUSED W9-FB-MISS WHY:FILES apps/site/src/qa/ not in shopapp refs/heads/develop and not on NEW:/MADE-BY:" <<<"$out" && ok case-missing-dir-refused-and-repo-mapped || no "case-missing-dir-refused-and-repo-mapped rc=$r $out"

fb_card W9-FB-EXIST /opt/mdaai/work/shopapp "apps/site/src/widget/ apps/phone/android/app/Main.kt apps/site/src/widget/*.tsx"
out=$(run_fb $BC "$DB/w/W9-FB-EXIST.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-EXIST" <<<"$out" && ok case-existing-dir-file-glob-ok || no "case-existing-dir-file-glob-ok rc=$r $out"

fb_card W9-FB-NEWOK /opt/mdaai/work/shopapp "apps/site/src/widget/new.ts" "NEW: apps/site/src/widget/new.ts"
out=$(run_fb $BC "$DB/w/W9-FB-NEWOK.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-NEWOK" <<<"$out" && ok case-new-existing-parent-ok || no "case-new-existing-parent-ok rc=$r $out"

fb_card W9-FB-NEWBAD /opt/mdaai/work/shopapp "apps/phone/android/extra/New.kt" "NEW: apps/phone/android/extra/New.kt"
out=$(run_fb $BC "$DB/w/W9-FB-NEWBAD.brief.md")
r=$?
[ $r = 9 ] && grep -q "REFUSED W9-FB-NEWBAD WHY:FILES.*apps/phone/android/extra/New.kt" <<<"$out" && ok case-new-missing-parent-refused || no "case-new-missing-parent-refused rc=$r $out"

fb_card W9-FB-NEWPAR /opt/mdaai/work/shopapp "apps/phone/android/extra/New.kt" "NEW: apps/phone/android/extra/ apps/phone/android/extra/New.kt"
out=$(run_fb $BC "$DB/w/W9-FB-NEWPAR.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-NEWPAR" <<<"$out" && ok case-new-listed-parent-ok || no "case-new-listed-parent-ok rc=$r $out"

out=$(FILESEXIST_OK=1 run_fb $BC "$DB/w/W9-FB-MISS.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-MISS" <<<"$out" && ok case-filesexist-ok-skips || no "case-filesexist-ok-skips rc=$r $out"

fb_card W9-FB-GITOK "$DB/other" "src/main.py"
out=$(run_fb $BC "$DB/w/W9-FB-GITOK.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-GITOK" <<<"$out" && ok case-unlisted-git-repo-ok || no "case-unlisted-git-repo-ok rc=$r $out"
fb_card W9-FB-GITBAD "$DB/other" "src/missing.py"
out=$(run_fb $BC "$DB/w/W9-FB-GITBAD.brief.md")
r=$?
[ $r = 9 ] && grep -q "REFUSED W9-FB-GITBAD WHY:FILES src/missing.py not in .* HEAD" <<<"$out" && ok case-unlisted-git-repo-refused || no "case-unlisted-git-repo-refused rc=$r $out"
fb_card W9-FB-NOGIT "$DB/not-a-repo" "src/missing.py"
out=$(run_fb $BC "$DB/w/W9-FB-NOGIT.brief.md")
r=$?
[ $r = 0 ] && grep -q "WARN W9-FB-NOGIT: unknown REPO" <<<"$out" && grep -q "^OK W9-FB-NOGIT" <<<"$out" && ok case-nongit-repo-warns-skips || no "case-nongit-repo-warns-skips rc=$r $out"

printf '# W9-FB-CUT (opus) cut\nROLE: cutter\nREPO: /opt/mdaai/work/shopapp\nFILES: apps/does/not/exist/\nDID W9-FB-CUT\n' >"$DB/w/W9-FB-CUT.brief.md"
out=$(run_fb $BC "$DB/w/W9-FB-CUT.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-CUT" <<<"$out" && ok case-cutter-skipped || no "case-cutter-skipped rc=$r $out"
printf '# W9-FB-ORCH (fable) orch\nROLE: orchestrator\nREPO: /opt/mdaai/work/shopapp\nFILES: apps/does/not/exist/\nDID W9-FB-ORCH\n' >"$DB/w/W9-FB-ORCH.brief.md"
out=$(run_fb $BC "$DB/w/W9-FB-ORCH.brief.md")
r=$?
[ $r = 0 ] && grep -q "^OK W9-FB-ORCH" <<<"$out" && ok case-orchestrator-skipped || no "case-orchestrator-skipped rc=$r $out"

RG4=$T/g4
mkdir -p "$RG4/w" "$RG4/bunrepo" "$RG4/noderepo"
touch "$RG4/bunrepo/bun.lock"
rg4() {
  printf '# %s (sonnet) t\nREPO: %s\nFILES: a.js\nTEST: %s\nDID x\n' "$1" "$2" "$3" >"$RG4/w/$1.brief.md"
  CUTGATE_WORKERS=$RG4/w CUTGATE_OUT=$RG4/r python3 -I $CG launchcheck "$1"
}
out=$(rg4 W9-C4-A "$RG4/bunrepo" 'node --test web/test/a.test.js')
grep -q "REFUSED WHY:RUNNER W9-C4-A: repo uses bun; use bun test / bunx" <<<"$out" && ok case-bun-node-test-refused || no "case-bun-node-test-refused $out"
out=$(rg4 W9-C4-B "$RG4/bunrepo" 'bun test web/test/a.test.js')
! grep -q "WHY:RUNNER" <<<"$out" && ok case-bun-bun-test-ok || no "case-bun-bun-test-ok $out"
out=$(rg4 W9-C4-C "$RG4/noderepo" 'node --test web/test/a.test.js')
! grep -q "WHY:RUNNER" <<<"$out" && ok case-nonbun-node-test-ok || no "case-nonbun-node-test-ok $out"
out=$(ROUND_OK=x rg4 W9-C4-D "$RG4/bunrepo" 'npx vitest')
! grep -q "WHY:RUNNER" <<<"$out" && ok case-override || no "case-override $out"
out=$(rg4 W9-C4-E "$RG4/bunrepo" 'bunx vitest')
! grep -q "WHY:RUNNER" <<<"$out" && ok case-bunx-ok || no "case-bunx-ok $out"
printf 'Runner: bun test\n' >"$RG4/noderepo/AGENTS.md"
out=$(rg4 W9-C4-F "$RG4/noderepo" 'pnpm test')
grep -q "WHY:RUNNER" <<<"$out" && ok case-agents-md-bun-refused || no "case-agents-md-bun-refused $out"

out=$(rg4 W9-C5-A "$RG4/bunrepo" 'node --test web/test/a.test.js')
grep -q 'WHY:RUNNER W9-C5-A: repo uses bun; use bun test / bunx, e.g. `bun test --timeout 600000 ./<file>.test.mjs`' <<<"$out" && ok case-runner-default-form || no "case-runner-default-form $out"
mkdir -p "$RG4/bunrepo/.github/workflows"
printf 'jobs:\n  t:\n    steps:\n      - run: bun test --timeout 123456 ./spec/a.test.mjs\n' >"$RG4/bunrepo/.github/workflows/stack.yml"
out=$(rg4 W9-C5-B "$RG4/bunrepo" 'npm test')
grep -q 'e.g. `bun test --timeout 123456 ./<file>.test.mjs`' <<<"$out" && ok case-runner-repo-flags || no "case-runner-repo-flags $out"
rm -rf "$RG4/bunrepo/.github"

BCALL=$T/case-all
mkdir -p "$BCALL/d"
for i in 1 2 3; do
  printf '# W9999-CARD07%s (sonnet) t%s\nROLE: worker\nREPO: %s\nFILES: a%s.js\nTEST: node --test a%s.test.js\nDID W9999-CARD07%s\n' "$i" "$i" "$RG4/bunrepo" "$i" "$i" "$i" >"$BCALL/d/W9999-CARD07$i.brief.md"
done
printf 'W9999-CARD071 TEST: node --test a1.test.js\n' >"$BCALL/d/notes.txt"
all=$(DUP_OK=1 DATASAFE_OK=1 TESTNEIGHBOR_OK=1 python3 -I $CG briefcheck --all "$BCALL/d" 2>&1)
rc_all=$?
per=""
rc_per=0
for i in 1 2 3; do
  o=$(DUP_OK=1 DATASAFE_OK=1 TESTNEIGHBOR_OK=1 python3 -I $CG briefcheck "$BCALL/d/W9999-CARD07$i.brief.md" 2>&1)
  r=$?
  [ $r != 0 ] && rc_per=$r
  per="$per$o"$'\n'
done
[ "$(grep -c '^REFUSED\|^OK' <<<"$all")" = "$(grep -c '^REFUSED\|^OK' <<<"$per")" ] && [ "$rc_all" = "$rc_per" ] && [ "$(grep -c 'W9999-CARD07[123] WHY:RUNNER' <<<"$all")" = 3 ] && ok case-briefcheck-all-same-verdicts || no "case-briefcheck-all-same-verdicts rc=$rc_all/$rc_per $all"
all2=$(DUP_OK=1 DATASAFE_OK=1 TESTNEIGHBOR_OK=1 python3 -I $CG briefcheck "$BCALL/d/W9999-CARD071.brief.md" --all "$BCALL/d" 2>&1)
[ "$(grep -c 'W9999-CARD071 ' <<<"$all2")" = "$(grep -c 'W9999-CARD071 ' <<<"$all")" ] && ok case-briefcheck-all-dedups-positional || no "case-briefcheck-all-dedups-positional $all2"
python3 -I $CG briefcheck >/dev/null 2>&1
[ $? = 2 ] && ok case-briefcheck-no-args-rc2 || no case-briefcheck-no-args-rc2
python3 -I $CG briefcheck --all "$BCALL/nodir" >/dev/null 2>&1
[ $? = 2 ] && ok case-briefcheck-all-nodir-rc2 || no case-briefcheck-all-nodir-rc2

mkdir -p "$BCALL/state/workers"
touch "$RG4/bunrepo/a1.test.mjs" "$RG4/bunrepo/a2.test.mjs"
printf '# W9999-CARD071 (sonnet) t1\nROLE: worker\nREPO: %s\nWORKTREE: /opt/mdaai/work/worktrees/W9999-CARD071\nFILES: a1.js\nTEST: bun test --timeout 600000 ./a1.test.mjs\nDID W9999-CARD071\n' "$RG4/bunrepo" >"$BCALL/state/workers/W9999-CARD071.brief.md"
printf '# W9999-CARD072 (sonnet) t2\nROLE: worker\nREPO: %s\nWORKTREE: /opt/mdaai/work/worktrees/W9999-CARD072\nFILES: a2.js\nTEST: bun test --timeout 600000 ./a2.test.mjs\nDID W9999-CARD072\n' "$RG4/bunrepo" >"$BCALL/state/workers/W9999-CARD072.md"
printf '# W9999-CARD081 (sonnet) old\nROLE: worker\nREPO: %s\nFILES: old.js\nTEST: node --test old.test.js\nDID W9999-CARD081\n' "$RG4/bunrepo" >"$BCALL/state/workers/W9999-CARD081.brief.md"
printf '# W9999-CARD082 (sonnet) old2\nROLE: worker\nREPO: %s\nFILES: old2.js\nTEST: node --test old2.test.js\nDID W9999-CARD082\n' "$RG4/bunrepo" >"$BCALL/state/workers/W9999-CARD082.md"
printf '# W9999-CARD09CUT (opus) cut\nROLE: cutter\nREPO: %s\nTEST: node --test bad.js\nDID W9999-CARD09CUT\n' "$RG4/bunrepo" >"$BCALL/state/workers/W9999-CARD09CUT.brief.md"
printf '# review\nREPO: %s\nTEST: node --test bad.js\n' "$RG4/bunrepo" >"$BCALL/state/workers/W9999-CARD071.review.md"
r_out=$(DUP_OK=1 DATASAFE_OK=1 TESTNEIGHBOR_OK=1 TESTFILES_OK=1 python3 -I $CG briefcheck --all "$BCALL/state/workers" --round W9999-CARD071,W9999-CARD072 2>&1)
r_rc=$?
[ "$r_rc" = 0 ] && grep -q '^OK W9999-CARD071$' <<<"$r_out" && grep -q '^OK W9999-CARD072$' <<<"$r_out" && ! grep -qE 'W9999-CARD081|W9999-CARD082|W9999-CARD09CUT|REFUSED' <<<"$r_out" && ok case-briefcheck-all-round-skips-old || no "case-briefcheck-all-round-skips-old rc=$r_rc $r_out"
python3 -I $CG briefcheck --all "$BCALL/state/workers" --round W9999-CARD0099 >/dev/null 2>&1
[ $? = 2 ] && ok case-briefcheck-all-round-nomatch-rc2 || no case-briefcheck-all-round-nomatch-rc2
nr_out=$(python3 -I $CG briefcheck --all "$BCALL/state/workers" 2>&1)
nr_rc=$?
[ "$nr_rc" = 2 ] && grep -q -- '--round' <<<"$nr_out" && ok case-briefcheck-all-state-workers-needs-round || no "case-briefcheck-all-state-workers-needs-round rc=$nr_rc $nr_out"

RPG=$T/opg
mkdir -p "$RPG/w"
rpg() {
  printf '# %s (sonnet) t\nREPO: %s\nFILES: a.rs\nTEST: %s\nDID x\n' "$1" "$2" "$3" >"$RPG/w/$1.brief.md"
  CUTGATE_WORKERS=$RPG/w CUTGATE_OUT=$RPG/r python3 -I $CG launchcheck "$1"
}
out=$(rpg W9-PG-A /opt/mdaai/data/shopapp 'cd apps/server && cargo test --locked -p app-core')
grep -q "WHY:PGTEST" <<<"$out" && grep -q "shopapp-pgtest --" <<<"$out" && ok pgtest-plain-refused || no "pgtest-plain-refused $out"
out=$(rpg W9-PG-B /opt/mdaai/data/shopapp 'cd apps/server && /opt/mdaai/hq/bin/main-ops/shopapp-pgtest -- cargo test --locked -p app-core -- --include-ignored')
! grep -q "WHY:PGTEST" <<<"$out" && ok pgtest-wrapped-ok || no "pgtest-wrapped-ok $out"
out=$(rpg W9-PG-C /opt/mdaai/hq 'cargo test --locked -p x')
! grep -q "WHY:PGTEST" <<<"$out" && ok pgtest-mdaai-ok || no "pgtest-mdaai-ok $out"
out=$(rpg W9-PG-D /opt/mdaai/data/shopapp 'cd apps/server && cargo clippy -p app-core')
! grep -q "WHY:PGTEST" <<<"$out" && ok pgtest-clippy-ok || no "pgtest-clippy-ok $out"

P=$T/pr PW=$T/pr/state/workers
mkdir -p "$P/state/rules" "$P/state/autoland" "$P/state/main" "$PW" "$P/auto/.git" "$P/other/.git" "$P/rounds"
printf '#!/bin/sh\ncat %s/units\n' "$P" >"$P/systemctl"
chmod +x "$P/systemctl"
: >"$P/units"
flow() { printf '# repo\troad\tQ\tbuilders\n' >"$P/state/rules/FLOW.tsv" && printf '%b' "$1" >>"$P/state/rules/FLOW.tsv"; }
flow "$P/auto\tfast\t2\t2\t\t\t\t\n$P/hand\tfast\t1\t9\t\t\t\t\n$P/gone\tfast\t1\t1\n"
printf '%s\tmain\n' "$P/auto" >"$P/state/main/live-repos.tsv"
pb() { printf '# %s (sonnet) t\nREPO: %s\nFILES: a.txt\n%b' "$1" "$2" "${3:-}" >"$PW/$1.brief.md"; }
rec() { printf '{"id":"%s","did":1,"repo":"%s","end":%s}' "$1" "$P/auto" "${2:-null}" >"$P/state/autoland/$1.json"; }
pl() {
  out=$(PIPE_ROOT=$P PIPE_SYSTEMCTL=$P/systemctl CUTGATE_WORKERS=$PW CUTGATE_OUT=$P/rounds python3 -I $CG launchcheck "$1" 2>&1)
  rc=$?
}
want() { [ "$rc" = "$2" ] && grep -qF -- "${3:-}" <<<"$out" && ok "$1" || no "$1 rc=$rc $out"; }
alarms() { cat "$P/state/inbox/inbox.tsv" 2>/dev/null | grep -c PIPE-GATE || true; }
pb W9-P3 "$P/auto"
rec W9-P1
pl W9-P3
want pipe-under-q-starts 0
rec W9-P2
pl W9-P3
want pipe-third-launch-refused 9 "WHY:LOAD pipe auto: 2 finished and not merged (limit 2)"
for id in W9-P1-AF1 W9-P1-R2 J9999-P1-AJ1; do
  pb $id "$P/auto"
  pl $id
  want "pipe-never-holds-$id" 0
done
pb W9-PF "$P/auto" 'PIPE: free the fix every other card waits for\n'
pl W9-PF
want pipe-free-line-starts 0
pb W9-PN "$P/other"
pl W9-PN
want pipe-repo-without-row-starts 0
rec W9-P1 '"LANDED"'
pl W9-P3
want pipe-starts-after-one-merged 0
printf 'mdaai-w-%s.service loaded active running x\n' W9-B1 W9-B2 J9999-B-AJ1 W9-B1-AF1 >"$P/units"
pb W9-B1 "$P/auto"
pb W9-B2 "$P/auto"
pl W9-P3
want pipe-builders-limit 9 "WHY:LOAD pipe auto: 2 builders (limit 2)"
printf 'mdaai-w-%s.service loaded active running x\n' W9-B1 J9999-B-AJ1 W9-B1-AF1 >"$P/units"
pl W9-P3
want pipe-judges-and-fix-rounds-not-counted 0
[ "$(alarms)" = 0 ] && ok pipe-no-alarm-so-far || no pipe-no-alarm-so-far
echo '{broken' >"$P/state/autoland/W9-BAD.json"
rec W9-P1
pl W9-P3
want pipe-broken-record-lets-start 0 "WARN pipe: broken autoland record W9-BAD"
pl W9-P3
[ "$(alarms)" = 1 ] && ok pipe-broken-record-one-line || no "pipe-broken-record-one-line $(alarms)"
rm "$P/state/autoland/W9-BAD.json"
pb W9-G1 "$P/gone"
pl W9-G1
want pipe-repo-gone-lets-start 0 "is gone"
flow "$P/auto\tfast\tmany\t2\n"
pl W9-P3
want pipe-broken-row-no-limit 0 "is broken, no limit"
a=$(alarms)
pl W9-P3
[ "$(alarms)" = "$a" ] && ok pipe-broken-row-one-line || no pipe-broken-row-one-line
flow "$P/hand\tfast\t1\t9\n"
g() { git -C "$P/hand" -c user.name=t -c user.email=t@t "$@"; }
git init -q -b main "$P/hand"
g commit -q --allow-empty -m base
g checkout -q -b card/W9-H1
g commit -q --allow-empty -m work
sha=$(g rev-parse HEAD)
g checkout -q main
printf 'DID W9-H1 sha=%s\n' "$sha" >"$PW/W9-H1.result"
pb W9-H2 "$P/hand/plan"
pl W9-H2
want pipe-hand-merged-counted 9 "WHY:LOAD pipe hand: 1 finished and not merged (limit 1)"
g merge -q --no-ff -m land card/W9-H1
pl W9-H2
want pipe-hand-merged-after-merge-starts 0
flow "$P/auto\tfast\t2\t9\n"
rec W9-P2
python3 -I -c 'import sys
for i in range(3000): open("%s/W8-%d.json" % (sys.argv[1], i), "w").write("{\"did\":1,\"end\":\"LANDED\"}")' "$P/state/autoland"
PIPE_DEADLINE=30 pl W9-P3
t0=$(date +%s%N)
pl W9-P3
ms=$((($(date +%s%N) - t0) / 1000000))
[ "$ms" -lt 2000 ] && want "pipe-count-under-2s (${ms} ms)" 9 "WHY:LOAD pipe" || no "pipe-count-under-2s ${ms} ms"

HR=$T/holdreason
mkdir -p "$HR"
hr_check() {
  printf '# %s (sonnet) hold test\n%s\nROLE: worker\nREPO: /tmp/not-a-repo\nWORKTREE: /opt/mdaai/work/worktrees/%s (branch card/%s)\nFILES: a.txt\nTESTFILES: n/a fixture\nDID %s\n' "$1" "$2" "$1" "$1" "$1" >"$HR/$1.brief.md"
  out=$(DUP_OK=1 DATASAFE_OK=1 TESTFILES_OK=1 FILESEXIST_OK=1 TESTNEIGHBOR_OK=1 $BC "$HR/$1.brief.md" 2>&1)
  rc=$?
}
for spec in \
  'vague|HOLD: waiting for review' \
  'rootver|HOLD: wait for owner signature on release-1.0' \
  'empty|HOLD:'; do
  tag=${spec%%|*} line=${spec#*|}
  hr_check "W9-HR-BAD-${tag^^}" "$line"
  [ "$rc" = 9 ] && grep -q "WHY:WAITREASON" <<<"$out" && ok "standstill-hold-bad-$tag-refused" || no "standstill-hold-bad-$tag-refused rc=$rc $out"
done
for spec in \
  'card|HOLD: waits for W9999-CARD0001 to land' \
  'shortcard|HOLD: waits for ABC-02 (part A) to merge' \
  'relfile|HOLD: waits for state/out/crunch-run/release-1.0.sig' \
  'absfile|HOLD: waits for /opt/mdaai/hq/state/main/SHIP-FREEZE' \
  'isodate|HOLD: wait until 2030-06-26 maintenance window' \
  'eudate|HOLD: owner Q, start no later than 26.06 at 05:30' \
  'qid|HOLD: waits for owner decision Q-ONE' \
  'unheld|UNHELD: released by MAIN'; do
  tag=${spec%%|*} line=${spec#*|}
  hr_check "W9-HR-OK-${tag^^}" "$line"
  [ "$rc" = 0 ] && ! grep -q "WHY:WAITREASON" <<<"$out" && ok "standstill-hold-ok-$tag" || no "standstill-hold-ok-$tag rc=$rc $out"
done

S=$T/suite && mkdir -p "$S/state/rules" "$S/w"
cat >"$S/state/rules/SUITE-PATTERNS.tsv" <<'PATTERNS'
/opt/mdaai/work/shopapp	\bcargo(\s+\+\S+)?\s+(test|nextest\s+run)(\s+(--(features|jobs|target|profile|exclude|color)(=|\s+)[^\s'"]+|-[jF]\s*[^\s'"]+|--(workspace|all|locked|offline|frozen|release|no-fail-fast|all-targets|all-features|no-default-features|quiet|verbose)|-[qv]+))*(\s+--(\s+(--?[\w-]+(=[^\s'"]+)?|\d+))*)?\s*($|['")>,#]|\d+>)
/opt/mdaai/work/shopapp	\bbun\s+(run\s+)?test(\s+(--?[\w-]+(=[^\s'"]+)?|\d+))*\s*($|['")>,#]|\d+>)
/opt/mdaai/work/shopapp	\bvitest(\s+run)?(\s+(--?[\w-]+(=[^\s'"]+)?|\d+))*\s*($|['")>,#]|\d+>)
/opt/mdaai/work/shopapp	^(?!.*(-only-testing:[^\s'"]+/|BUILD_ONLY=1|SDK_PROBE=)).*(?<![\w-])mac-ios-build\.sh(?![\w.-])
/opt/mdaai/work/sample-runtime	\bcargo(\s+\+\S+)?\s+(test|nextest\s+run)(\s+(--(features|jobs|target|profile|exclude|color)(=|\s+)[^\s'"]+|-[jF]\s*[^\s'"]+|--(workspace|all|locked|offline|frozen|release|no-fail-fast|all-targets|all-features|no-default-features|quiet|verbose)|-[qv]+))*(\s+--(\s+(--?[\w-]+(=[^\s'"]+)?|\d+))*)?\s*($|['")>,#]|\d+>)
/opt/mdaai/work/examplelib-examplelib	\bcargo(\s+\+\S+)?\s+(test|nextest\s+run)(\s+(--(features|jobs|target|profile|exclude|color)(=|\s+)[^\s'"]+|-[jF]\s*[^\s'"]+|--(workspace|all|locked|offline|frozen|release|no-fail-fast|all-targets|all-features|no-default-features|quiet|verbose)|-[qv]+))*(\s+--(\s+(--?[\w-]+(=[^\s'"]+)?|\d+))*)?\s*($|['")>,#]|\d+>)
/opt/mdaai/work/examplelib-examplelib	(?<![\w-])suite-examplelib\.sh(?![\w.-])
/opt/mdaai/hq/exampledb	(?<![\w-])examplelib_gate\.zsh(?![\w.-])
/opt/mdaai/hq/exampledb	\bzig(\.sh)?\s+build\s+test(?![\w-])(?!.*(-Dtest-filter|--test-filter))
/opt/mdaai/hq/exampledb	\bjust\s+(test|test-fast)\s*($|['")>,#]|\d+>)
/opt/mdaai/hq/exampledb	(?<![\w-])scripts/verify\.py(\s+--profile(=|\s+)full)?\s*($|['")>,#]|\d+>)
PATTERNS
for r in shopapp sample-runtime examplelib-examplelib; do printf '/opt/mdaai/work/%s\tfast\t9\t9\t\ttrain\n' "$r"; done >"$S/state/rules/FLOW.tsv"
printf '/opt/mdaai/hq/exampledb\tfast\t9\t9\t\ttrain\n/opt/mdaai/hq\tfast\t9\t9\t\t\n' >>"$S/state/rules/FLOW.tsv"
cat >"$S/lines" <<'LINES'
shopapp	R	cd $W && htim wait-active --limit 50m --summary -- shopapp-remote-test $W --host host-c -- cargo test --locked --workspace -- --include-ignored
shopapp	R	htim wait-active --limit 60m --summary -- env MAC_HOST=mac2 TEST_ARGS='-only-testing:ShopappTests' SCHEME=Shopapp bin/main-ops/mac-ios-build.sh $W W9999-CARD0003
shopapp	R	shopapp-remote-test $W --host host-c -- cargo test --locked --no-fail-fast
shopapp	R	cd apps/site && bun run test
shopapp	P	shopapp-remote-test $W --host host-c -- cargo test -p sa-area-one -p sa-area-two
shopapp	P	cd apps/server && shopapp-pgtest -- cargo test --locked -p sa-area-three -- --include-ignored
shopapp	P	cd $W && cd apps/site && bunx vitest run src/ui/button
shopapp	P	heavy-lock -- bun test --timeout 600000 ./tools/check-a
shopapp	P	bun test ./tools/seed-a
shopapp	P	env TEST_ARGS=-only-testing:ShopappUITests/MainViewTests KEEP=1 bin/main-ops/mac-ios-build.sh $W W9999-CARD0002
shopapp	P	BUILD_ONLY=1 mac-ios-build.sh $W
smpl	R	cargo test --workspace
smpl	R	remote-run $W --host host-c -- cargo test --workspace
smpl	R	remote-run $W --host host-c -- cargo test --locked --no-fail-fast --workspace
smpl	R	remote-run $W -- sh -c 'cargo test --locked --workspace --no-fail-fast'
smpl	P	cargo test -p smpl-a
smpl	P	cargo test -p smpl-b --test wizard
smpl	P	cargo build --workspace && cargo test -p smpl-c
smpl	P	cargo test -p smpl-d --test export
smpl	P	remote-run $W -- cargo test -p smpl-e --test session
smpl	P	remote-run $W --host host-c -- cargo test --locked -p smpl-f --test export
examplelib	R	bash "$R/suite-examplelib.sh"
examplelib	R	TMPDIR=$M cargo test --locked --workspace --exclude examplelib-cli --no-fail-fast > $L/w-rest.txt 2>&1
examplelib	R	remote-run $W --host host-b -- cargo test
examplelib	P	cargo test -p company-examplelib-view && cargo test -p company-examplelib-exampledb
examplelib	P	cd $W && cargo fmt --check -p examplelib-cli && python3 -I tools/status-check/check.py
examplelib	P	cd $W && cargo fmt --check -p company-examplelib-export && git diff --check HEAD~1
examplelib	P	bash bin/main-ops/examplelib-acceptor/test-suite-examplelib.sh > $TMPDIR/t.log 2>&1
examplelib	P	bash -n bin/main-ops/examplelib-acceptor/suite-examplelib.sh
exampledb	R	env EXAMPLEDB_ZIG=$S/bin/zig-summary $S/bin/just test
exampledb	R	zsh scripts/zig.sh build test -j1
exampledb	R	zsh scripts/examplelib_gate.zsh
exampledb	P	python3 scripts/test_verify.py
exampledb	P	cd $W && python3 scripts/check_inline_tests.py && git diff --check HEAD~1
exampledb	P	cd $W && test -s formal/WriterHistory.tla
exampledb	P	cd $W && bash scripts/release/test.sh && python3 scripts/test_release_archive.py
exampledb	P	cd $W && bash -n scripts/release-archive.sh && python3 -m unittest -q scripts.test_release_archive
exampledb	P	zsh scripts/zig.sh build test-examplelib-abi -j4 --summary all
exampledb	P	python3 scripts/test_skips.py
exampledb	R	python3 scripts/verify.py
exampledb	R	cd $W && python3 scripts/verify.py --profile full
exampledb	P	python3 scripts/verify.py --profile quick
exampledb	P	python3 scripts/verify.py --functional-preflight
LINES
sline() { case $1 in shopapp) echo /opt/mdaai/work/shopapp ;; smpl) echo /opt/mdaai/work/sample-runtime ;; examplelib) echo /opt/mdaai/work/examplelib-examplelib ;; exampledb) echo /opt/mdaai/hq/exampledb ;; *) echo "$1" ;; esac; }
sb() { printf '# %s (sonnet) t\nREPO: %s\nFILES: a.txt\n%bTEST: %s\n' "$1" "$(sline "$2")" "${4:-}" "$3" >"$S/w/$1.brief.md"; }
sc() {
  out=$(PIPE_ROOT=$S CUTGATE_WORKERS=$S/w CUTGATE_OUT=$S/none python3 -I "$CG" "${2:-launchcheck}" "$1" 2>&1)
  rc=$?
}
n=0 bad=
while IFS=$'\t' read -r repo want line; do
  n=$((n + 1))
  sb "W9-S$n" "$repo" "$line"
  sc "W9-S$n"
  got=P && grep -q "WHY:SUITE the train runs the suite: name one test file or one package" <<<"$out" && got=R
  [ "$got" = "$want" ] || bad+=" [$repo want=$want: $line]"
done <"$S/lines"
[ "$n" = 43 ] && [ -z "$bad" ] && ok "suite-real-lines n=$n" || no "suite-real-lines n=$n$bad"
sb W9-SR smpl "cargo test --workspace"
sc W9-SR
[ "$rc" = 10 ] && ok suite-launch-rc || no "suite-launch-rc rc=$rc $out"
sc "$S/w/W9-SR.brief.md" briefcheck
grep -q "SUITE.*the train runs the suite" <<<"$out" && ok suite-briefcheck || no "suite-briefcheck rc=$rc $out"
sb W9-SA smpl "cargo test --workspace" 'SUITE: the card is the suite itself\n'
sc W9-SA
grep -q WHY:SUITE <<<"$out" && no "suite-allowed-by-line $out" || ok suite-allowed-by-line
sb W9-SE smpl "cargo test --workspace" 'SUITE:\n'
sc W9-SE
grep -q WHY:SUITE <<<"$out" && ok suite-empty-reason-held || no "suite-empty-reason-held $out"
for spec in "W9-SF-AF1|" "J9-SJ-AJ1|" "W9-SG|ROLE: judge\n"; do
  sb "${spec%%|*}" smpl "cargo test --workspace" "${spec#*|}"
  sc "${spec%%|*}"
  grep -q WHY:SUITE <<<"$out" && no "suite-fix-judge-free-${spec%%|*} $out" || ok "suite-fix-judge-free-${spec%%|*}"
done
sb W9-SN /opt/mdaai/hq "cargo test --workspace"
sc W9-SN
grep -q WHY:SUITE <<<"$out" && no "suite-no-check-untouched $out" || ok suite-no-check-untouched
sb W9-SO /opt/mdaai/work/other "cargo test --workspace"
sc W9-SO
grep -q WHY:SUITE <<<"$out" && no "suite-no-row-untouched $out" || ok suite-no-row-untouched

[ $fail = 0 ] && echo "ALL PASS test-cutgate" || echo "SOME FAIL test-cutgate"
exit $fail
