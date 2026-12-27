#!/bin/bash
# wt-clean.sh: removes card worktrees and their branches, only when the work is merged and not in use.
# Called by lander after a card lands, or run by hand with worktree folders.
# Without it, a manual cleanup can delete unmerged or uncommitted work.
set -uo pipefail
rc=0
integration_branch() {
  local root=$1 m
  for m in ${WT_CLEAN_BRANCH_MAP:-}; do [ "${m%%=*}" = "$root" ] && {
    echo "${m#*=}"; return
  }; done
  case "$root" in /opt/mdaai/work/shopapp) echo develop ;; *) echo main ;; esac
}
for w in "$@"; do
  w=$(realpath -m -- "$w")
  tr=${WT_CLEAN_TEST_ROOT:-}
  case "$w" in /opt/mdaai/work/worktrees/?* | /opt/mdaai/work/opus/?*) ;; "$tr"/?*) [ -n "$tr" ] || {
    echo "REFUSED (outside /opt/mdaai/work/worktrees|opus): $w"
    rc=1; continue
  } ;; *)
    echo "REFUSED (outside /opt/mdaai/work/worktrees|opus): $w"
    rc=1; continue
    ;;
  esac
  rel=${w#/opt/mdaai/work/*/}
  [ -n "$tr" ] && [ "${w#"$tr"/}" != "$w" ] && rel=${w#"$tr"/}
  case "$rel" in */* | _in | _out)
    echo "REFUSED (not a worktree root): $w"
    rc=1; continue
    ;;
  esac
  [ -e "$w/.git" ] || {
    echo "REFUSED (not a git worktree): $w"
    rc=1; continue
  }
  b=$(git -C "$w" branch --show-current)
  common=$(git -C "$w" rev-parse --path-format=absolute --git-common-dir)
  ib=$(integration_branch "${common%/.git}")
  if [ -n "$b" ]; then
    if ! git --git-dir="$common" rev-parse -q --verify "refs/heads/$ib" >/dev/null; then
      echo "REFUSED (integration branch $ib not found): $w"
      rc=1; continue
    fi
    if ! git --git-dir="$common" merge-base --is-ancestor "refs/heads/$b" "refs/heads/$ib" 2>/dev/null &&
      { ! git --git-dir="$common" rev-parse -q --verify "refs/remotes/origin/$ib" >/dev/null ||
        ! git --git-dir="$common" merge-base --is-ancestor "refs/heads/$b" "refs/remotes/origin/$ib" 2>/dev/null; }; then
      echo "REFUSED (branch $b not merged into $ib): $w"
      rc=1; continue
    fi
  fi
  if [ -n "$b" ] && ! why=$(python3 "$(dirname -- "${BASH_SOURCE[0]}")/wtcap_lib.py" guard "${common%/.git}" "$b"); then
    echo "REFUSED ($why): $w"
    rc=1; continue
  fi
  if [ -z "$b" ]; then
    hs=$(git -C "$w" rev-parse HEAD)
    if ! git --git-dir="$common" merge-base --is-ancestor "$hs" "refs/heads/$ib" 2>/dev/null &&
      { ! git --git-dir="$common" rev-parse -q --verify "refs/remotes/origin/$ib" >/dev/null ||
        ! git --git-dir="$common" merge-base --is-ancestor "$hs" "refs/remotes/origin/$ib" 2>/dev/null; }; then
      echo "REFUSED (detached HEAD not on $ib): $w"
      rc=1; continue
    fi
  fi
  if [ -n "$(git -C "$w" status --porcelain --untracked-files=no)" ]; then
    echo "REFUSED (uncommitted tracked changes): $w"
    rc=1; continue
  fi
  inuse_why=$(python3 -I "$(dirname -- "${BASH_SOURCE[0]}")/wtcap_lib.py" inuse "$w" 2>/dev/null)
  if [ $? -eq 3 ]; then
    echo "skip $w WHY:CWD-IN-USE $inuse_why"
    continue
  fi
  chmod -R u+w "$w" 2>/dev/null
  git --git-dir="$common" worktree remove --force "$w" && echo "removed $w"
  [ -n "$b" ] && git --git-dir="$common" branch -d "$b" >/dev/null 2>&1 && echo "deleted branch $b"
done
exit $rc
