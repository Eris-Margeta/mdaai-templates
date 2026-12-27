#!/usr/bin/env bash
# test-cutgate-dotpath.sh
ROOT=$(cd "$(dirname "$0")/../../.." && pwd)
CG="$ROOT/bin/main-ops/cutgate.py"
T=$(mktemp -d "${TMPDIR:-/tmp}/test-cutgate-dotpath.XXXXXX")
trap 'rm -rf "$T"' EXIT
export PYTHONDONTWRITEBYTECODE=1
fail=0
ok() { echo "PASS $1"; }
no() {
  echo "FAIL $1"
  fail=1
}

cat >"$T/tok.py" <<'PY'
import sys
sys.path.insert(0, sys.argv[1])
import cutgate as c
t = "# X\nFILES: .github/workflows/x.yml ./bin/y.sh bin/z.sh. :bin/w.sh\n"
f = c.files_of(t)
cf = c.card_files(t)
print("files_of=" + repr(f))
print("card_files=" + repr(cf))
PY
out=$(python3 -I "$T/tok.py" "$ROOT/bin/main-ops" 2>&1)
grep -q "'.github/workflows/x.yml'" <<<"$out" && grep -q "files_of=.*'bin/y.sh'" <<<"$out" &&
  grep -q "files_of=.*'bin/z.sh'" <<<"$out" && grep -q "files_of=.*'bin/w.sh'" <<<"$out" &&
  ok tokens-files_of || no "tokens-files_of $out"
grep -q "card_files=.*'.github/workflows/x.yml'" <<<"$out" && grep -q "card_files=.*'bin/y.sh'" <<<"$out" &&
  grep -q "card_files=.*'bin/z.sh'" <<<"$out" && grep -q "card_files=.*'bin/w.sh'" <<<"$out" &&
  ok tokens-card_files || no "tokens-card_files $out"

R="$T/repo"
git init -q "$R" && mkdir -p "$R/.github/workflows" "$R/.github/scripts" "$R/bin" && echo a >"$R/.github/workflows/exists.yml" && echo c >"$R/.github/scripts/keep.sh" &&
  echo b >"$R/bin/a.sh" && git -C "$R" add -A &&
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
DEPENDS: -
LAND-GROUP: g
CI-GROUP: g
CI: group
FILES: $2
$3
EVIDENCE-ABSENT: x
ACCEPT: y
TEST: true
EOF
}

mkbrief DP1 ".github/workflows/x.yml" "NEW: .github/workflows/x.yml"
python3 -I $CG filescheck "$T/DP1.brief.md" >/dev/null && ok filescheck-new-dotpath-accepted || no filescheck-new-dotpath-accepted

mkbrief DP2 ".github/workflows/m.yml" "MADE-BY: .github/workflows/m.yml=DP0 (made earlier)"
python3 -I $CG filescheck "$T/DP2.brief.md" >/dev/null && ok filescheck-madeby-dotpath-accepted || no filescheck-madeby-dotpath-accepted

mkbrief DP3 ".github/workflows/exists.yml" "NEW: -"
python3 -I $CG filescheck "$T/DP3.brief.md" >/dev/null && ok filescheck-existing-dotpath-accepted || no filescheck-existing-dotpath-accepted

mkbrief DP4 ".github/workflows/missing.yml" "NEW: -"
out=$(python3 -I $CG filescheck "$T/DP4.brief.md")
[ $? = 5 ] && grep -q "WHY:FILES.*\.github/workflows/missing\.yml" <<<"$out" && ok filescheck-missing-dotpath-refused || no "filescheck-missing-dotpath-refused $out"

mkbrief DP5 "./bin/a.sh" "NEW: -"
python3 -I $CG filescheck "$T/DP5.brief.md" >/dev/null && ok filescheck-dot-slash-accepted || no filescheck-dot-slash-accepted

mkbrief DP6 ".github/scripts/t.sh" "NEW: .github/scripts/t.sh"
python3 -I $CG filescheck "$T/DP6.brief.md" >/dev/null && ok filescheck-new-script-dotpath-accepted || no filescheck-new-script-dotpath-accepted

if [ "$fail" = 0 ]; then echo "ALL PASS test-cutgate-dotpath"; else echo "FAILED test-cutgate-dotpath"; fi
exit "$fail"
