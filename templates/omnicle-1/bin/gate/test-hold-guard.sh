#!/usr/bin/env bash
# test-hold-guard.sh: tests hold-guard.py with planted commands in a temporary folder.
# Run it by hand after changing the guard.
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
export MDAAI_ROOT="$T"
mkdir -p "$T/state/autoland/archive" "$T/state/main"
printf 'W1 old hold\n' >"$T/state/autoland/OLD.hold"
printf 'W9999-CARD0312 old line\nW9999-CARD3933 old line\n' >"$T/state/main/AUTOLAND-HOLD-CARDS"

n=0 fail=0
run() {
  local rc
  python3 -c 'import json,sys
t,a,c,cwd=sys.argv[1:]
i={"command":a} if t=="Bash" else {"file_path":a,"content":c}
print(json.dumps({"tool_name":t,"tool_input":i,"cwd":cwd}))' "$2" "$3" "${4:-}" "$T" |
    python3 -I "$HERE/hold-guard.py" 2>"$T/err"
  rc=$?
  n=$((n + 1))
  if [ "$rc" != "$1" ] || grep -q WARN "$T/err"; then
    fail=$((fail + 1))
    echo "FAIL $n want $1 got $rc: $2 $3 $(head -c 200 "$T/err")"
  fi
}
no() { run 2 Bash "$1"; }
yes() { run 0 Bash "$1"; }
H=state/autoland/W1.hold
L=state/main/AUTOLAND-HOLD-CARDS

no "echo x > $H"
yes "echo 'x HOLD-UNTIL: 2026-01-28' > $H"
yes "echo 'HOLD-UNTIL: W9999-CARD0840, W9999-CARD2945' > $H"
yes "echo 'HOLD-UNTIL: file:state/x' >$T/$H"
yes "echo HOLD-UNTIL: nofile:state/x > $H"
no "echo 'HOLD-UNTIL: when MAIN says' > $H"
no "echo 'HOLD-UNTIL: 2026-01-28 and the owner' > $H"
no "echo 'HOLD-UNTIL: <date | card>' > $H"
no "echo 'HOLD-UNTIL: 2026-01-28'; echo x > $H"
no "printf 'x\n' | tee $H"
yes "printf 'x\nHOLD-UNTIL: 2026-01-28\n' | tee $H"
no "cat > $H <<'EOF'
wait for the owner
EOF"
yes "cat > $H <<'EOF'
wait
HOLD-UNTIL: 2026-01-28
EOF"
no "touch $H"
no ": > $H"
no "cd state/autoland && echo x > W1.hold"
no "d=$T/state/autoland; for i in W1 W2; do echo x > \"\$d/\$i.hold\"; done"
no "bash -c 'echo x > $H'"
no "mv state/autoland/archive/W1.1.hold $H"
yes "echo 'HOLD-UNTIL: 2026-01-28' > note && mv note $H"
yes "echo more >> state/autoland/OLD.hold"
yes "bin/main-ops/hold-check set W1 --until=2026-01-28 reason"
yes "cat $H; ls state/autoland/*.hold"
yes "grep -c . $L"
yes "mv $H state/autoland/archive/W1.1.hold"
yes "mv state/autoland/*.hold state/autoland/archive/"
yes "git commit -m 'echo x > $H'"
yes "echo x > /tmp/fixture/state/autoland/W1.hold"
no "echo 'W9999-CARD0141 stop' >> $L"
no "echo 'W9999-CARD0141 stop' | tee -a $L"
no "printf 'W1 HOLD-UNTIL: 2026-01-28\nW2 stop\n' >> $L"
yes "echo 'W9999-CARD0141 stop HOLD-UNTIL: 2026-01-28' >> $L"
no "sed -i '\$a W9999-CARD0141 stop' $L"
yes "sed -i '/^W9999-CARD0312 /d' $L"
yes "grep -v '^W9999-CARD0312 ' $L > new && mv new $L"
no "cp other $L"

run 2 Write "$T/$H" "stop"
run 0 Write "$T/$H" "stop HOLD-UNTIL: 2026-01-28"
run 2 Write "$T/$L" "W9999-CARD0312 old line
W9999-CARD0141 new line"
run 0 Write "$T/$L" "W9999-CARD3933 old line"
run 0 Write "$T/$L" "W9999-CARD0312 old line
W9999-CARD0141 new HOLD-UNTIL: W9999-CARD0312"
run 0 Write "$T/state/autoland/archive/W1.hold" "stop"
run 0 Write "$T/notes.md" "echo x > $H"

run 2 Bash "echo x > $H"
if ! grep -q 'hold-check set W1 --until=' "$T/err" || [ "$(wc -l <"$T/err")" != 1 ]; then
  fail=$((fail + 1))
  echo "FAIL refusal line: $(cat "$T/err")"
fi
grep -q 'bin/gate/hold-guard.py' "$HERE/../../.claude/settings.json" || {
  fail=$((fail + 1))
  echo "FAIL not wired in .claude/settings.json"
}

echo "test-hold-guard: $n cases, $fail failed"
[ "$fail" = 0 ]
