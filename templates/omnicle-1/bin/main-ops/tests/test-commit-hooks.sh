#!/bin/bash
# test-commit-hooks.sh
set -u
SRC=$(cd "$(dirname "$0")/../../.." && pwd -P) || exit 1
T=$(mktemp -d "${TMPDIR:-/tmp}/commit-hooks.XXXXXX") || exit 1
trap 'rm -rf -- "${T:?}"' EXIT
unset GIT_DIR GIT_WORK_TREE GIT_INDEX_FILE FMT_SKIP RMGUARD_SKIP GIT_AUTHOR_NAME GIT_AUTHOR_EMAIL GIT_COMMITTER_NAME GIT_COMMITTER_EMAIL
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1 LOG="$T/log"
fail=0
ok() { echo "ok   $1"; }
no() {
  echo "FAIL $1"
  fail=1
}
check() {
  local n=$1
  shift
  if "$@"; then ok "$n"; else no "$n"; fi
}

real=$(command -v shellcheck) || {
  echo "SKIP shellcheck is not installed (apt install shellcheck): the commit hook that this test checks runs it"
  exit 77
}
mkdir -p "$T/shim"
cat >"$T/shim/shellcheck" <<SH
#!/bin/sh
for a; do case \$a in bin/* | ops/*) echo "sc \$a" >>"\$LOG" ;; esac; done
exec "$real" "\$@"
SH
chmod +x "$T/shim/shellcheck"
export PATH="$T/shim:$PATH"

good='#!/bin/sh
echo hi'
RM=rm
bad="#!/bin/bash
cd x; $RM -rf y"
plant() {
  mkdir -p "$(dirname "$1")"
  printf '%s\n' "$2" >"$1"
}
mkrepo() {
  git init -q -b main "$1" && cd "$1" || exit 1
  git config user.name "Example Owner"
  git config user.email owner@example.com
  git config core.hooksPath "$SRC/ops/git-hooks"
  mkdir -p bin/main-ops ops/host-b scripts
  cp "$SRC/bin/main-ops/test-rm-guard.sh" bin/main-ops/
  plant ops/host-b/h2-cache-cap.sh '#!/bin/sh
echo functional >>"$LOG"'
  case $2 in
  real) cp "$SRC/scripts/format.sh" scripts/ ;;
  paths) plant scripts/format.sh '#!/bin/sh
# modes: --staged) --staged-paths)
echo "fmt $*" >>"$LOG"' ;;
  old) plant scripts/format.sh '#!/bin/sh
echo "fmt $*" >>"$LOG"' ;;
  esac
  chmod +x scripts/format.sh
  plant bin/main-ops/base.sh "$good"
  git add -A
  FMT_SKIP=1 git commit -qm base || exit 1
  : >"$LOG"
}
commit() { git commit -qm "${1:-change}" >"$T/out" 2>&1; }
seen() { grep '^sc ' "$LOG" | cut -d' ' -f2 | sort -u | tr '\n' ' '; }

mkrepo "$T/r1" paths
plant ops/planted-bad.sh "$bad"
git add ops/planted-bad.sh
FMT_SKIP=1 git commit -qm planted
: >"$LOG"
plant bin/main-ops/one.sh "$good"
git add bin/main-ops/one.sh
check "commit with a bad script that is not staged passes" commit
check "shellcheck saw exactly the staged script ($(seen))" test "$(seen)" = "bin/main-ops/one.sh "
check "run without argument fails on the planted bad script" bash -c '! bin/main-ops/test-rm-guard.sh >/dev/null 2>&1'

plant bin/main-ops/two.sh "$bad"
git add bin/main-ops/two.sh
check "staged bad script refused" bash -c '! git commit -qm x >/dev/null 2>&1'
plant bin/main-ops/two.sh '#!/bin/sh
# never: cd x; rm -rf y
echo hi'
git add bin/main-ops/two.sh
check "comment in the only staged script passes" commit
: >"$LOG"
echo '# touched' >>ops/host-b/h2-cache-cap.sh
git add ops/host-b/h2-cache-cap.sh
check "h2-cache-cap commit passes" commit

merge_repo() {
  local i
  mkrepo "$1" "$2"
  plant bin/main-ops/shared.sh "$good"
  git add -A
  FMT_SKIP=1 git commit -qm shared
  git checkout -qb card
  plant bin/main-ops/card.sh "$good"
  git add -A
  FMT_SKIP=1 git commit -qm card
  git checkout -q main
  for i in $(seq 1 49); do plant "bin/main-ops/m$i.sh" "$good"; done
  plant bin/main-ops/mbad.sh "$bad"
  git add -A
  FMT_SKIP=1 git commit -qm main50
  git checkout -q card
  git merge -q --no-ff --no-commit main >/dev/null 2>&1
  : >"$LOG"
}
merge_repo "$T/r3" paths
check "merge bringing 50 files from main passes" commit
check "merge: shellcheck checked none of them ($(seen))" test -z "$(seen)"
check "merge: formatter got none of them" bash -c '! grep -q ^fmt "$LOG"'

merge_repo "$T/r4" paths
plant bin/main-ops/shared.sh "$bad"
git add bin/main-ops/shared.sh
check "merge: bad script changed by the card refused" bash -c '! git commit -qm x >/dev/null 2>&1'
check "merge: only that script checked ($(seen))" test "$(seen)" = "bin/main-ops/shared.sh "
plant bin/main-ops/shared.sh "$good
echo more"
git add bin/main-ops/shared.sh
: >"$LOG"
check "merge: fixed script passes" commit
check "merge: formatter got only that file" test "$(grep ^fmt "$LOG")" = "fmt --staged-paths bin/main-ops/shared.sh"

merge_repo "$T/h1" old
plant bin/main-ops/shared.sh "$good
echo more"
git add bin/main-ops/shared.sh
check "merge, format.sh without --staged-paths: commit passes" commit
check "merge, format.sh without --staged-paths: --staged" test "$(grep ^fmt "$LOG")" = "fmt --staged"

partly() {
  printf '#!/bin/sh\nif true; then\n        echo staged\nfi\n' >bin/main-ops/part.sh
  git add bin/main-ops/part.sh
  echo 'echo    unstaged' >>bin/main-ops/part.sh
  cp bin/main-ops/part.sh "$T/want"
  local blob
  blob=$(git rev-parse :bin/main-ops/part.sh)
  check "$1: commit passes" commit
  check "$1: worktree of partly staged file unchanged" cmp -s bin/main-ops/part.sh "$T/want"
  check "$1: committed content is the staged one" test "$(git rev-parse HEAD:bin/main-ops/part.sh)" = "$blob"
}
mkrepo "$T/h2" real
partly "partly staged"
merge_repo "$T/h3" real
partly "partly staged in a merge"

mkrepo "$T/r8" paths
plant bin/main-ops/one.sh "$good"
git add -A
outside_in() { unshare -rm sh -c 'mount --bind "$1" /mnt && cd /mnt && shift && TMPDIR=/tmp exec "$@"' sh "$@" >"$T/out" 2>&1; }
outside() { outside_in "$T/r8" "$@"; }
refused() {
  local n=$1
  shift
  : >"$LOG"
  if outside "$@"; then no "$n: refused"; else check "$n: refused by pre-commit" grep -q '^pre-commit: author/committer' "$T/out"; fi
  check "$n: before the first check" test ! -s "$LOG"
}
refused "wrong author" git commit -qm x --author='Other <other@example.com>'
refused "wrong committer" env GIT_COMMITTER_EMAIL=other@example.com git commit -qm x
check "right author outside temp passes" outside git commit -qm x
echo '# c' >>bin/main-ops/one.sh
git add -A
check "temp-path repo stays exempt" env GIT_COMMITTER_EMAIL=other@example.com git commit -qm x

mkrepo "$T/r9" paths
plant bin/main-ops/one.sh "$good"
dc() { outside_in "$T/r9" env MDAAI_REPO=/mnt TIMEOUT_OK=test "$SRC/bin/main-ops/mdaai-commit" "$1" -- bin/main-ops/one.sh; }
if dc 'x
Co-Authored-By: y'; then no "mdaai-commit: trailer refused"; else ok "mdaai-commit: trailer refused"; fi
check "mdaai-commit: refused before formatting" test ! -s "$LOG"
check "mdaai-commit: nothing left staged" git diff --cached --quiet
check "mdaai-commit: good message commits" dc 'add one'
check "mdaai-commit: formatter ran" grep -q '^fmt --staged-paths' "$LOG"

[ $fail = 0 ] && echo "PASS test-commit-hooks"
exit $fail
