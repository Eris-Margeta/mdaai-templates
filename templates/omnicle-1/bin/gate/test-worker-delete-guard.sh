#!/bin/bash
# test-worker-delete-guard.sh: tests worker-delete-guard.py with many allowed and forbidden delete commands.
# Run it by hand after changing the guard.
# It catches a gap that would let a worker delete files it was never allowed to touch.
set -u
G=$(dirname "$(readlink -f "$0")")/worker-delete-guard.py
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
printf 'DELETE-OK: /opt/mdaai/work/cache/okdir/* approved cache wipe\n' >"$T/brief"
fails=0
run() {
  local id=$1 cmd=$2 cwd=${3:-/opt/mdaai/hq} j
  j=$(python3 -c 'import json,sys;print(json.dumps({"tool_name":"Bash","cwd":sys.argv[2],"tool_input":{"command":sys.argv[1]}}))' "$cmd" "$cwd")
  if [ "$id" = - ]; then
    printf '%s' "$j" | env -u MDAAI_WORKER_ID python3 "$G" 2>/dev/null
  else printf '%s' "$j" | MDAAI_WORKER_ID=$id MDAAI_BRIEF=$T/brief MDAAI_WORKER_CWD=/opt/mdaai/work/worktrees/$id python3 "$G" 2>/dev/null; fi
  echo $?
}
chk() {
  local got
  got=$(run "$2" "$3" "${4:-}")
  if [ "$got" = "$5" ]; then echo "ok   $1"; else
    echo "FAIL $1 -> $got want $5"
    fails=1
  fi
}
I=W9999-T
printf '%s\n' 'DELETE-OK: /opt/mdaai/work/cache/okdir/* approved cache wipe' 'DELETE-OK: ~/Library/Caches/* mac cache' 'DELETE-OK: /Users/*/Library/Logs/* mac logs' 'DELETE-OK: ~/build/* mac build' 'DELETE-OK: ~/* too broad' >"$T/brief"
M="bin/main-ops/mac-run.sh lbl --wall 60 --"
chk "mac allowed ~/ glob" $I "$M 'rm -rf ~/Library/Caches/x'" "" 0
chk "mac allowed /Users/ form target" $I "$M 'rm -rf /Users/user/Library/Caches/x'" "" 0
chk "mac allowed /Users/* glob" $I "$M 'rm -rf ~/Library/Logs/y'" "" 0
chk "mac allowed words payload" $I "$M rm -rf '~/Library/Caches/x'" "" 0
chk "mac allowed cd then relative" $I "$M 'cd ~/build && rm -rf sample-*'" "" 0
chk "mac refused unknown cd" $I "$M 'cd \"\$X\" && rm -rf y'" "" 2
chk "mac refused substitution" $I "$M 'rm -rf \$(ls)'" "" 2
chk "mac refused xargs" $I "$M 'ls | xargs rm -rf'" "" 2
chk "mac refused Desktop despite ~/*" $I "$M 'rm -rf ~/Desktop/foo'" "" 2
chk "mac refused ~ itself" $I "$M 'rm -rf ~'" "" 2
chk "mac refused ~/*" $I "$M 'rm -rf ~/*'" "" 2
chk "mac refused dotdot escape" $I "$M 'rm -rf ~/build/../Documents/x'" "" 2
chk "mac refused .ssh" $I "$M 'rm -rf /Users/user/.ssh/x'" "" 2
chk "mac refused lowercase desktop despite ~/*" $I "$M 'rm -rf ~/desktop/foo'" "" 2
chk "mac refused uppercase DESKTOP despite ~/*" $I "$M 'rm -rf ~/DESKTOP/x'" "" 2
chk "mac refused lowercase archive despite ~/*" $I "$M 'rm -rf ~/archive/y'" "" 2
chk "mac refused lowercase documents despite ~/*" $I "$M 'rm -rf ~/documents/z'" "" 2
chk "mac refused lowercase .ssh despite ~/*" $I "$M 'rm -rf /Users/user/.SSH/x'" "" 2
chk "mac local scratch is no mac scope" $I "$M 'rm -rf /opt/mdaai/work/tmp/$I/x'" "" 2
chk "mac non-delete allowed" $I "$M 'ls ~/Desktop'" "" 0
printf '%s\n' 'DELETE-OK: /opt/mdaai/work/cache/okdir/* approved cache wipe' >"$T/brief"
chk "mac refused without DELETE-OK" $I "$M 'rm -rf ~/Library/Caches/x'" "" 2
chk "refused rm -rf outside" $I "rm -rf /opt/mdaai/work/cache/foo" "" 2
chk "refused rm -r relative escape" $I "rm -r ../../x" /opt/mdaai/work/worktrees/$I 2
chk "refused find -delete" $I "find /opt/mdaai/work/other -name x -delete" "" 2
chk "refused find -exec rm" $I "find /opt/mdaai/data -exec rm -f {} +" "" 2
chk "refused git clean -fdx in main" $I "git -C /opt/mdaai/hq clean -fdx" "" 2
chk "refused rsync --delete" $I "rsync -a --delete /a/ /opt/mdaai/work/b/" "" 2
chk "refused in chain" $I "echo hi && rm -rf /opt/mdaai/work/cache/x" "" 2
chk "refused in bash -c" $I "bash -c 'rm -rf /opt/mdaai/work/cache/x'" "" 2
chk "refused unresolved var" $I 'rm -rf $UNKNOWNDIR/x' "" 2
chk "refused cd-chain" $I "cd /opt/mdaai/work/cache && rm -rf x" /opt/mdaai/work/worktrees/$I 2
chk "refused cd-chain relative escape" $I "cd .. && rm -rf x" /opt/mdaai/work/worktrees/$I 2
chk "refused git clean after cd" $I "cd /opt/mdaai/hq && git clean -fdx" /opt/mdaai/work/worktrees/$I 2
chk "refused after unknown cd" $I 'cd "$SOMEDIR" && rm -rf b' /opt/mdaai/work/worktrees/$I 2
chk "refused after cd -" $I "cd - && rm -rf b" /opt/mdaai/work/worktrees/$I 2
chk "refused subshell cd restored" $I "(cd /opt/mdaai/work/tmp/$I) && rm -rf b" /opt/mdaai/hq 2
chk "refused xargs rm -rf" $I "echo /srv/x | xargs rm -rf" "" 2
chk "refused find | xargs rm -r" $I "find /opt/mdaai/work/tmp/$I -name x | xargs -0 rm -r" "" 2
chk "refused rm -rf without targets" $I "rm -rf" "" 2
chk "allowed cd-chain in scratch" $I "cd /opt/mdaai/work/tmp/$I && rm -rf b" /opt/mdaai/hq 0
chk "allowed cd into worktree then git clean" $I "cd /opt/mdaai/work/worktrees/$I && git clean -fdx" /opt/mdaai/hq 0
chk "allowed scratch" $I "rm -rf /opt/mdaai/work/tmp/$I/build" "" 0
TMPDIR=/dev/shm/mdaai-scratch/$I chk "allowed own memory TMPDIR subdir" $I "rm -rf /dev/shm/mdaai-scratch/$I/sub" "" 0
TMPDIR=/dev/shm/mdaai-scratch/$I chk "allowed own memory TMPDIR root" $I "rm -rf /dev/shm/mdaai-scratch/$I" "" 0
TMPDIR=/dev/shm/mdaai-scratch/$I chk "allowed own memory \$TMPDIR var" $I 'rm -rf "$TMPDIR/sub"' "" 0
TMPDIR=/dev/shm/mdaai-scratch/$I chk "allowed disk scratch kept with memory TMPDIR" $I "rm -rf /opt/mdaai/work/tmp/$I/build" "" 0
TMPDIR=/dev/shm/mdaai-scratch/$I chk "refused another ID memory folder" $I "rm -rf /dev/shm/mdaai-scratch/W9999-OTHER/sub" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I chk "refused mdaai-scratch root" $I "rm -rf /dev/shm/mdaai-scratch" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I chk "refused mdaai-scratch wildcard" $I "rm -rf /dev/shm/mdaai-scratch/*" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I chk "refused mdaai-scratch dotdot escape" $I "rm -rf /dev/shm/mdaai-scratch/$I/.." "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I chk "refused sibling prefix in mdaai-scratch" $I "rm -rf /dev/shm/mdaai-scratch/$I-other/x" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I chk "refused other hex suffix not active TMPDIR" $I "rm -rf /dev/shm/mdaai-scratch/$I.a1b2c3/x" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I.a1b2c3 chk "allowed own memory TMPDIR <wid>.<6hex>" $I "rm -rf /dev/shm/mdaai-scratch/$I.a1b2c3/sub" "" 0
TMPDIR=/dev/shm/mdaai-scratch/$I.a1b2c3 chk "refused bare <wid> when TMPDIR is <wid>.<6hex>" $I "rm -rf /dev/shm/mdaai-scratch/$I/sub" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I.a1b2c3 chk "refused mdaai-scratch root from <wid>.<6hex>" $I "rm -rf /dev/shm/mdaai-scratch" "" 2
TMPDIR=/dev/shm/mdaai-scratch/W9999-OTHER chk "refused spoofed TMPDIR of another ID" $I "rm -rf /dev/shm/mdaai-scratch/W9999-OTHER/x" "" 2
TMPDIR=/dev/shm/mdaai-scratch chk "refused spoofed TMPDIR at mdaai-scratch root" $I "rm -rf /dev/shm/mdaai-scratch/x" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I.a1b2c chk "refused non-6-hex TMPDIR suffix" $I "rm -rf /dev/shm/mdaai-scratch/$I.a1b2c/x" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I.zzzzzz chk "refused non-hex TMPDIR suffix" $I "rm -rf /dev/shm/mdaai-scratch/$I.zzzzzz/x" "" 2
TMPDIR=/dev/shm/mdaai-scratch/$I/sub chk "refused non-direct child TMPDIR" $I "rm -rf /dev/shm/mdaai-scratch/$I/sub/x" "" 2
TMPDIR=/opt/mdaai/work/tmp/$I chk "refused memory folder when TMPDIR is on disk" $I "rm -rf /dev/shm/mdaai-scratch/$I/x" "" 2
chk "allowed worktree" $I "rm -rf /opt/mdaai/work/worktrees/$I/target" "" 0
chk "allowed relative in worktree" $I "rm -rf target" /opt/mdaai/work/worktrees/$I 0
chk "allowed git clean in worktree" $I "git clean -fdx" /opt/mdaai/work/worktrees/$I 0
chk "allowed non-recursive rm" $I "rm /opt/mdaai/work/cache/one-file" "" 0
chk "allowed DELETE-OK glob" $I "rm -rf /opt/mdaai/work/cache/okdir/sub" "" 0
chk "allowed gc" $I "/opt/mdaai/hq/bin/main-ops/gc --apply" "" 0
chk "allowed offload" $I "bin/main-ops/offload /opt/mdaai/work/cache/big" "" 0
chk "MAIN session untouched" - "rm -rf /opt/mdaai/work/cache/foo" "" 0
echo '{bad json' | MDAAI_WORKER_ID=$I python3 "$G" 2>"$T/err"
rc=$?
if [ $rc = 0 ] && grep -q '^WARN' "$T/err"; then echo "ok   crash = allow + WARN"; else
  echo "FAIL crash rc=$rc"
  fails=1
fi
[ $fails = 0 ] && echo "ALL OK" || echo "FAILED"
exit $fails
