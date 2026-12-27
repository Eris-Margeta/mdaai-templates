#!/bin/bash
# test-worker-scan-guard.sh
set -u
H=$(dirname "$(readlink -f "$0")")
G=$H/worker-scan-guard.py
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
I=W9999-T
D=/opt/mdaai/hq
S=$D/state
W=/opt/mdaai/work/worktrees/$I
fails=0
hook() {
  python3 -c 'import json,sys;print(json.dumps({"tool_name":"Bash","cwd":sys.argv[2],"tool_input":{"command":sys.argv[1]}}))' "$1" "$2"
}
chk() {
  local got
  hook "$3" "${4:-$W}" | MDAAI_WORKER_ID=$I TMPDIR=/opt/mdaai/work/tmp/$I python3 -I "$G" 2>"$T/err"
  got=$?
  local good=0
  if [ "$1" = 0 ]; then [ ! -s "$T/err" ] && good=1; else grep -q 'WHY:SCAN' "$T/err" && good=1; fi
  if [ "$got" = "$1" ] && [ $good = 1 ]; then echo "ok   $2"; else
    echo "FAIL $2 -> $got want $1: $(head -c 200 "$T/err")"
    fails=1
  fi
}

chk 2 "grep -r state" "grep -r foo $S"
chk 2 "grep -rn workers, trailing slash" "grep -rn 'a b' $S/workers/"
chk 2 "egrep -R jobs" "egrep -R x $S/jobs"
chk 2 "fgrep --recursive out" "fgrep --recursive x $S/out"
chk 2 "rg MDAAI-HQ" "rg pattern $D"
chk 2 "rg --files state" "rg --files $S"
chk 2 "rg without path in MDAAI-HQ" "rg pattern" $D
chk 2 "ugrep -r /opt/mdaai/work" "ugrep -r x /opt/mdaai/work"
chk 2 "find without -maxdepth" "find $S -name '*.log'"
chk 2 "find worktrees" "find /opt/mdaai/work/worktrees -type f"
chk 2 "find . in MDAAI-HQ" "find . -name x" $D
chk 2 "du -sh tmp" "du -sh /opt/mdaai/work/tmp"
chk 2 "du state/*" "du -sh $S/*"
chk 2 "relative target" "grep -r x state/workers" $D
chk 2 "relative dotdot" "grep -r x .." $S/out
chk 2 "parent of the big folders" "grep -r x $(dirname "$(realpath /opt/mdaai/hq)")"
chk 2 "after cd" "cd $D && grep -rl x state"
chk 2 "newline, pipe" "ls
grep -r x $S | head -3"
chk 2 "variable set in the command" "O=$S; grep -r x \$O/workers"
chk 2 "bash -c" "bash -c 'grep -r x $S'"
chk 2 "wait-active wrapper" "htim wait-active --limit 5m --summary -- du -sh $S"
chk 2 "timeout wrapper" "timeout 60 grep -r x $S"
chk 2 "command substitution" "echo \"n=\$(grep -r x $S | wc -l)\""
chk 2 "bash here-document runs" "bash <<'E'
grep -r x $S
E"
chk 2 "after a here-document" "cat >f <<E
text
E
find $S"
chk 2 "xargs with the folder" "echo x | xargs -I{} grep -r {} $S"

chk 0 "single file" "grep -n x $S/main/QUEUE.md"
chk 0 "single file with -r" "grep -rn x $D/bin/gate/ctx-preguard.py"
chk 0 "named card folder" "grep -r x $S/out/W9999-CARD3351"
chk 0 "narrow glob" "grep -r x $S/out/W9999-CARD7703*"
chk 0 "own worktree" "grep -rn x $W"
chk 0 "own worktree, no path" "rg x"
chk 0 "own state folder of the worktree" "grep -r x state"
chk 0 "own tmpdir" 'du -sh $TMPDIR; find "$TMPDIR" -name x'
chk 0 "git grep" "git grep -n x -- $S" $D
chk 0 "git -C grep" "git -C $D grep -rn x"
chk 0 "find -maxdepth" "find $S/workers -maxdepth 1 -name 'W9999*'"
chk 0 "non-recursive grep, piped" "ls $S/out/ | grep -iE 'PUBEXAMPLEDB|W9999-CARD7703' | head -40" $D
chk 0 "rg on stdin" "cat x | rg foo" $D
chk 0 "quoted text" "echo 'grep -r x $S'" $D
chk 0 "quoted commit message" "git commit -m \"refuse grep -r; du -sh $S\"" $D
chk 0 "here-document to a file" "cat > $T/one.sh <<'E'
grep -r x $S
du -sh /opt/mdaai/work
E"
chk 0 "commit message here-document" "git commit -m \"\$(cat <<'EOF'
don't (run) find $S
EOF
)\""
chk 0 "comment" "ls # ; grep -r x $S" $D
chk 0 "remote search over ssh" "ssh -n host-b 'du -sh /opt/mdaai/work'"
chk 0 "unknown cd" 'cd "$X" && grep -r x .' $D
chk 0 "log 1: ls piped to grep, ls -d" "cd $W; ls -la | head -40; ls $S/out/ | grep -iE \"PUBEXAMPLEDB|W9999-CARD7703\" | head -40; ls -d $S/jobs/W9999-*RU*"
chk 0 "log 2: grep one registry file" "cd $W; grep -niE \"host-c|host-b|zig\" $S/fleet/REGISTRY.md | cut -c1-300 | head -40; ls $D/bin/main-ops | tr '\n' ' '; wc -l build.zig"
chk 0 "log 3: du of the toolchain" 'readlink -f /usr/local/bin/zig; du -sh $(dirname $(readlink -f /usr/local/bin/zig)); echo $TMPDIR'
chk 0 "log 4: grep -r in worktree sources" "cd $W; F=src/store/log.zig; grep -nE 'WorkerNode|imported/' -r src --include=*.zig | cut -c1-230 | head -50"
chk 0 "log 5: card out dir and heredoc script" "cd $W; rmdir -p state/out/$I 2>/dev/null; O=$S/out/$I; mkdir -p \$O; T=/opt/mdaai/work/tmp/$I
cat > \$T/one.sh <<'E'
#!/bin/bash
grep -r x $S
E"

printf '%s' "$(hook "grep -r x $S" "$W")" | env -u MDAAI_WORKER_ID python3 -I "$G" && echo "ok   MAIN session untouched" || {
  echo "FAIL MAIN session"
  fails=1
}
echo '{bad json' | MDAAI_WORKER_ID=$I python3 -I "$G" 2>"$T/err"
rc=$?
if [ $rc = 0 ] && [ "$(grep -c '^WARN' "$T/err")" = 1 ]; then echo "ok   fault = allow + one WARN line"; else
  echo "FAIL fault rc=$rc"
  fails=1
fi
j=$(hook "cd $D && grep -r x state" "$W")
best=999999 base=999999
for _ in 1 2 3 4 5 6 7 8 9 10; do
  a=$(date +%s%N)
  printf '%s' "$j" | MDAAI_WORKER_ID=$I python3 -I "$G" 2>/dev/null
  b=$(date +%s%N)
  python3 -I -c pass
  c=$(date +%s%N)
  [ $((b - a)) -lt $((best)) ] || [ $best = 999999 ] && best=$((b - a))
  [ $((c - b)) -lt $((base)) ] || [ $base = 999999 ] && base=$((c - b))
done
ms=$(((best - base) / 1000000))
if [ $ms -lt 100 ]; then echo "ok   one call ${ms} ms"; else
  echo "FAIL one call ${ms} ms"
  fails=1
fi
sed -n "/^python3 -I - \"\\\\\$GS\"/,/^PYS\$/p" "$H/../main-ops/claude-worker.sh" | sed '1d;$d;s/\\\$/$/g' >"$T/writer.py"
python3 -I "$T/writer.py" "$T/settings.json" "$T" 2>"$T/err"
if grep -q 'exec python3 -I /opt/mdaai/hq/bin/gate/worker-scan-guard.py' "$T/settings.json" 2>/dev/null; then echo "ok   settings file has the hook"; else
  echo "FAIL settings file lacks the hook: $(tail -n1 "$T/err")"
  fails=1
fi
[ $fails = 0 ] && echo "ALL OK" || echo "FAILED"
exit $fails
