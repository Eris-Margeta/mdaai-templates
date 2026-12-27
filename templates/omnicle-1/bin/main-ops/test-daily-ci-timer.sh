#!/usr/bin/env bash
# test-daily-ci-timer.sh: tests the unit files of the daily full check.
# Run by hand after a change.
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
SVC="$ROOT/ops/systemd/mdaai-daily-ci.service"
TMR="$ROOT/ops/systemd/mdaai-daily-ci.timer"
BASE="${TMPDIR:-/tmp}"
mkdir -p "$BASE" || exit 1
T=$(mktemp -d "$BASE/daily-ci-timer.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT
PASS=0
FAIL=0
ok() {
  PASS=$((PASS + 1))
  echo "ok   $1"
}
bad() {
  FAIL=$((FAIL + 1))
  echo "FAIL $1"
}
check() { if eval "$2"; then ok "$1"; else bad "$1"; fi; }

check "service file exists" "[ -f '$SVC' ]"
check "timer file exists" "[ -f '$TMR' ]"
for k in 'Type=oneshot' 'UnsetEnvironment=MDAAI_WORKER_ID' 'TimeoutStartSec=infinity'; do
  check "service has $k" "grep -qx '$k' '$SVC'"
done
check "timer has Persistent=false" "grep -qx 'Persistent=false' '$TMR'"
check "timer WantedBy=timers.target" "grep -qx 'WantedBy=timers.target' '$TMR'"
check "timer Unit= names the service" "grep -qx 'Unit=mdaai-daily-ci.service' '$TMR'"

mkdir -p "$T/units" && cp "$SVC" "$TMR" "$T/units/" 2>/dev/null
[ -n "${XDG_RUNTIME_DIR:-}" ] || { mkdir -p "$T/run" && export XDG_RUNTIME_DIR=$T/run; }
if command -v systemd-analyze >/dev/null 2>&1 && systemd-analyze --user verify "$T/units/mdaai-daily-ci.timer" "$T/units/mdaai-daily-ci.service" >"$T/verify.out" 2>&1; then
  ok "systemd-analyze --user verify passes"
else
  bad "systemd-analyze --user verify: $(head -c 300 "$T/verify.out" 2>/dev/null)"
fi

CAL=$(grep -m1 '^OnCalendar=' "$TMR" | cut -d= -f2-)
check "OnCalendar is 18:00" "[ '$CAL' = '*-*-* 18:00' ]"
if command -v systemd-analyze >/dev/null 2>&1; then
  systemd-analyze calendar "$CAL" >"$T/cal.out" 2>&1
  check "systemd-analyze calendar resolves 18:00:00" "grep -q '18:00:00' '$T/cal.out'"
fi

EXEC=$(grep -m1 '^ExecStart=' "$SVC" | cut -d= -f2-)
check "ExecStart is /bin/sh -c" "case \"\$EXEC\" in '/bin/sh -c '*) true ;; *) false ;; esac"
check "ExecStart has no worktree path" "! printf '%s' \"\$EXEC\" | grep -q worktrees"
eval "set -- ${EXEC}" 2>/dev/null
SCRIPT=${3:-}
SCRIPT=${SCRIPT//\$\$/\$}
check "ExecStart script parsed" "[ -n '$SCRIPT' ]"
mkdir -p "$T/bin"
cat >"$T/bin/fake-ship" <<'EOF'
#!/bin/sh
printf '%s\n' "$*" >>"$FAKE_CALLS"
[ "$2" = "red-repo" ] && exit 1
exit 0
EOF
chmod +x "$T/bin/fake-ship"
printf '%s\n' '# comment line' 'red-repo	/x	main	-	-	-	-	-' '' 'green-repo	/y	main	-	-	-	-	-' >"$T/repos.tsv"
FAKE_CALLS="$T/calls" SHIP_BIN="$T/bin/fake-ship" SHIP_REPOS="$T/repos.tsv" sh -c "$SCRIPT" >/dev/null 2>&1
RC=$?
check "red repo makes the run rc!=0" "[ $RC -ne 0 ]"
check "red repo: ship --daily called for red-repo" "grep -qx -- '--daily red-repo' '$T/calls'"
check "red repo: next repo still runs (green-repo)" "grep -qx -- '--daily green-repo' '$T/calls'"
check "comment lines are not repos" "! grep -q 'comment' '$T/calls'"
check "exactly two ship calls" "[ \$(wc -l <'$T/calls') -eq 2 ]"
printf '%s\n' 'green-a	/x' 'green-b	/y' >"$T/green.tsv"
rm -f "$T/calls"
FAKE_CALLS="$T/calls" SHIP_BIN="$T/bin/fake-ship" SHIP_REPOS="$T/green.tsv" sh -c "$SCRIPT" >/dev/null 2>&1
check "all green -> rc 0" "[ \$? -eq 0 ]"
check "default ship path is the MAIN checkout" "printf '%s' \"\$EXEC\" | grep -q '/opt/mdaai/hq/bin/main-ops/ship'"
check "default ship-repos path is the MAIN checkout" "printf '%s' \"\$EXEC\" | grep -q '/opt/mdaai/hq/ops/bundle/ship-repos.tsv'"


echo "daily-ci-timer: pass=$PASS fail=$FAIL"
[ "$FAIL" -eq 0 ]
