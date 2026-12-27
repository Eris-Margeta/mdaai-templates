#!/bin/bash
# test-cardtools-android-orphan.sh: tests that the emulator run of cardtools-serve leaves no process
# behind.
# Run by hand after a change.
set -u
H=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/andorphan.XXXXXX")
DECOY=
SRV=
cleanup() {
  [ -n "$DECOY" ] && kill "$DECOY" 2>/dev/null
  [ -n "$SRV" ] && kill "$SRV" 2>/dev/null
  for pf in /proc/[0-9]*/cmdline; do
    p=${pf#/proc/}
    p=${p%/cmdline}
    cat "$pf" 2>/dev/null | tr '\0' ' ' | grep -qF -e "STUB=$T" -e "DECOY=$T" && kill -KILL "$p" 2>/dev/null
  done
  rm -rf "$T"
}
trap cleanup EXIT
n=0
f=0
ok() {
  n=$((n + 1))
  echo "ok   $*"
}
bad() {
  n=$((n + 1))
  echo "FAIL $*"
  f=1
}

export HOME="$T/home"
AC=$HOME/.cache/android-test
S=$AC/sdk-1
C=$HOME/.cache/android-test
mkdir -p "$S/emulator" "$S/platform-tools" "$C/jdk-1/bin" "$C/avd/ui28.avd" "$T/tree/a" "$T/scratch"
printf 'hw.ramSize=1\n' >"$C/avd/ui28.avd/config.ini"
mkdir -p "$S/system-images/android-28/default/x86_64"
printf '#!/bin/bash\nexit 0\n' >"$C/jdk-1/bin/java"
LONG="import time; time.sleep(600)"
cat >"$S/emulator/emulator" <<EOS
#!/bin/bash
echo started >>"$T/emu.started"
exec python3 -c '$LONG' "\$@" "STUB=$T"
EOS
cat >"$S/platform-tools/adb" <<'EOS'
#!/bin/bash
echo "$*" >>"$ADBLOG"
case "$*" in *sys.boot_completed*) echo 1;; esac
exit 0
EOS
sed -i "2i ADBLOG=$T/adb.log" "$S/platform-tools/adb"
cat >"$T/tree/a/gradlew" <<EOS
#!/bin/bash
echo started >>"$T/gradle.started"
echo "\${ANDROID_SERIAL:-unset}" >>"$T/gradle.serial"
echo "\${ANDROID_ADB_SERVER_PORT:-unset}" >>"$T/gradle.adbport"
[ "\$(cat "$T/mode" 2>/dev/null)" = lost ] && { echo "adb: device 'emulator-5572' not found"; echo "BUILD SUCCESSFUL in 1s"; echo started >>"$T/gradle.lost"; exit 0; }
[ "\$(cat "$T/mode" 2>/dev/null)" = long ] && exec python3 -c '$LONG' "STUB=$T"
exit 0
EOS
chmod +x "$S/emulator/emulator" "$S/platform-tools/adb" "$C/jdk-1/bin/java" "$T/tree/a/gradlew"
tar -c -C "$T/tree" . >"$T/tree.tar"
SZ=$(stat -c %s "$T/tree.tar")
{
  printf '{"op":"android","id":"orph","dir":"a","args":["help"],"size":%s,"ui":true}\n' "$SZ"
  cat "$T/tree.tar"
} >"$T/in"

export CARDTOOLS_REMOTE_PREFIX="bash -c" CARDTOOLS_SCRATCH="$T/scratch" CARDTOOLS_KVM_DEV=/dev/null CARDTOOLS_AVD_WAIT=3 CARDTOOLS_SSH_LINGER=5
export ANDROID_HOME=$S
unset ANDROID_SERIAL
export ANDROID_ADB_SERVER_PORT=5099

procs() {
  local c=0 pf
  for pf in /proc/[0-9]*/cmdline; do
    [ "${pf#/proc/}" = "$$/cmdline" ] && continue
    cat "$pf" 2>/dev/null | tr '\0' ' ' | grep -qF -e "STUB=$T" -e "$T/scratch" && c=$((c + 1))
  done
  echo $c
}
waitfor() {
  local i
  for i in $(seq 1 150); do
    eval "$1" && return 0
    sleep 0.1
  done; return 1
}
reset() { rm -f "$T/emu.started" "$T/gradle.started" "$T/mode"; }

reset
echo long >"$T/mode"
"$H/cardtools-serve" <"$T/in" >"$T/o1" 2>&1 &
SRV=$!
if waitfor '[ -e "$T/gradle.started" ] && [ -e "$T/emu.started" ]'; then
  kill -TERM "$SRV"
  for i in $(seq 1 150); do
    [ "$(procs)" = 0 ] && break
    sleep 0.1
  done
  left=$(procs)
  [ "$left" = 0 ] && ok "(1) client killed mid-run: no stub emulator/gradle/prefix process left (within 15 s)" || bad "(1) $left process(es) left after client kill: $(grep -l -e "STUB=$T" /proc/[0-9]*/cmdline 2>/dev/null | tr '\n' ' ')"
else
  bad "(1) run never reached gradle (out: $(tail -n5 "$T/o1" | tr '\n' ' '))"
fi
wait "$SRV" 2>/dev/null
SRV=
for pf in /proc/[0-9]*/cmdline; do cat "$pf" 2>/dev/null | tr '\0' ' ' | grep -qF "STUB=$T" && kill -KILL "$(echo ${pf#/proc/} | cut -d/ -f1)" 2>/dev/null; done

reset
"$H/cardtools-serve" <"$T/in" >"$T/o2" 2>&1
grep -q '^ANDEMU-RESULT ' "$T/o2" && grep -q '^CARDTOOLS-RC ' "$T/o2" && ok "(2) normal run printed ANDEMU-RESULT and CARDTOOLS-RC" || bad "(2) no result line: $(tail -n6 "$T/o2" | tr '\n' ' ')"
[ -e "$T/emu.started" ] && [ "$(procs)" = 0 ] && ok "(2) emulator was started and none is left" || bad "(2) started=$([ -e "$T/emu.started" ] && echo y || echo n) left=$(procs)"
grep -qx "emulator-557[24]" "$T/gradle.serial" && ok "(2) gradle ran with ANDROID_SERIAL on a port in 5570..5575" || bad "(2) ANDROID_SERIAL: $(cat "$T/gradle.serial" 2>/dev/null)"

reset
python3 -c "$LONG" -avd ui28 "DECOY=$T" &
DECOY=$!
sleep 0.3
"$H/cardtools-serve" <"$T/in" >"$T/o3" 2>&1
grep -q '^ANDEMU-WAIT avd-busy ui28 pid='"$DECOY" "$T/o3" && ok "(3) ANDEMU-WAIT avd-busy ui28 pid=<decoy>" || bad "(3) no WAIT line: $(tail -n6 "$T/o3" | tr '\n' ' ')"
grep -q '^ANDEMU-RESULT FAIL avd-busy ui28' "$T/o3" && grep -q '^CARDTOOLS-RC 88' "$T/o3" && ok "(3) ANDEMU-RESULT FAIL avd-busy, rc 88" || bad "(3) no FAIL/rc: $(tail -n4 "$T/o3" | tr '\n' ' ')"
[ ! -e "$T/emu.started" ] && ok "(3) no second emulator started" || bad "(3) a second emulator was started"
kill -0 "$DECOY" 2>/dev/null && ok "(3) decoy still alive (never killed)" || bad "(3) decoy was killed"
kill "$DECOY" 2>/dev/null
wait "$DECOY" 2>/dev/null
DECOY=

reset
python3 -c "$LONG" -avd ui28x "DECOY=$T" &
DECOY=$!
sleep 0.3
"$H/cardtools-serve" <"$T/in" >"$T/o4" 2>&1
! grep -q 'avd-busy' "$T/o4" && [ -e "$T/emu.started" ] && ok "(4) decoy ui28x does not count as busy" || bad "(4) ui28x treated busy: $(tail -n4 "$T/o4" | tr '\n' ' ')"
kill "$DECOY" 2>/dev/null
wait "$DECOY" 2>/dev/null
DECOY=

python3 -I - "$H/cardtools-serve" "$T/remote.sh" "$T/funcs.sh" "$T/body_kgrp.sh" <<'PY'
import sys, importlib.machinery, importlib.util
l = importlib.machinery.SourceFileLoader("cts", sys.argv[1])
sp = importlib.util.spec_from_loader("cts", l)
m = importlib.util.module_from_spec(sp)
l.exec_module(m)
run = m.RUN_UI % dict(
    lc_clear="",
    lc_dump="",
    timeout=60,
    args="help",
    avd="ui28",
    avdwait=3,
    creds=(m.CREDS_BLOCK % dict(show=0)) + (m.MBT_BLOCK % dict(mbt=0)) + (m.QA_BLOCK % dict(qa=0)),
)
remote = m.REMOTE % dict(
    needkvm=1,
    kvmdev="/dev/null",
    scratch="/tmp/scratch",
    id="dry",
    dir="a",
    timeout=60,
    args="help",
    run=run,
)
open(sys.argv[2], "w").write(remote)
lines = run.splitlines(True)
fdef = []
in_fn = False
for ln in lines:
    if ln.startswith(("desc()", "kgrp()", "stop_emu()", "cleanup()")):
        in_fn = True
    if in_fn:
        fdef.append(ln)
        if ln.rstrip().endswith("}"):
            in_fn = False
open(sys.argv[3], "w").write("".join(fdef))
body_kgrp = next(ln for ln in lines if ln.startswith("kgrp ") and "PP" in ln)
open(sys.argv[4], "w").write(body_kgrp)
PY

python3 -c "$LONG" "DECOY=$T" &
DECOY=$!
mkdir -p "$T/d5" "$T/d5b"
bash -u -c '
  source "$1"
  ADB="$2"
  SER="emulator-5572"
  D="$3"
  EP=; GP=; PP=; EMU_DONE=0
  desc
  kgrp $GP
  kgrp $PP
  cleanup
  D="$4"
  unset EP GP PP SER EMU_DONE
  cleanup
' _ "$T/funcs.sh" "$S/platform-tools/adb" "$T/d5" "$T/d5b" >"$T/o5" 2>&1
rc5=$?
if [ "$rc5" = 0 ] && ! grep -q 'unbound variable' "$T/o5" && kill -0 "$DECOY" 2>/dev/null; then
  ok "(5) set -u kgrp/cleanup with empty/unset GP/PP/EP: rc 0, no unbound variable, nothing killed"
else
  bad "(5) set -u kgrp/cleanup failed (rc=$rc5, decoy=$(kill -0 "$DECOY" 2>/dev/null && echo alive || echo dead)): $(cat "$T/o5" | tr '\n' ' ')"
fi

bash -u -c '
  source "$1"
  PP=
  source "$2"
' _ "$T/funcs.sh" "$T/body_kgrp.sh" >"$T/o6" 2>&1
rc6=$?
if [ "$rc6" = 0 ] && ! grep -q 'unbound variable' "$T/o6" && kill -0 "$DECOY" 2>/dev/null; then
  ok "(6) set -u in-body kgrp PP with PP empty: rc 0, no unbound variable, nothing killed"
else
  bad "(6) set -u in-body kgrp PP failed (rc=$rc6, decoy=$(kill -0 "$DECOY" 2>/dev/null && echo alive || echo dead)): $(cat "$T/o6" | tr '\n' ' ')"
fi
kill "$DECOY" 2>/dev/null
wait "$DECOY" 2>/dev/null
DECOY=

bash -n "$T/remote.sh" >"$T/o7a" 2>&1 && bash -un "$T/remote.sh" >"$T/o7b" 2>&1 && ! grep -q 'unbound variable' "$T/o2" &&
  ok "(7) bash -n and bash -un dry parse of remote heredoc + no unbound variable in run (2)" ||
  bad "(7) dry parse or run (2) failed: $(cat "$T/o7a" "$T/o7b" | tr '\n' ' ') | o2=$(grep 'unbound variable' "$T/o2" | head -n1)"

reset
rm -f "$T/gradle.lost"
echo lost >"$T/mode"
"$H/cardtools-serve" <"$T/in" >"$T/o8" 2>&1
grep -q '^ANDEMU-RESULT FAIL WHY:DEVICE-LOST tests=0' "$T/o8" && grep -q '^ANDEMU-CAUSE device-lost' "$T/o8" && ! grep -q 'suites=1' "$T/o8" && ok "(8) device lost -> ANDEMU-RESULT FAIL WHY:DEVICE-LOST + ANDEMU-CAUSE evidence" || bad "(8) no DEVICE-LOST result: $(tail -n6 "$T/o8" | tr '\n' ' ')"
[ "$(wc -l <"$T/gradle.lost" 2>/dev/null)" = 2 ] && [ "$(wc -l <"$T/emu.started")" = 2 ] && ok "(8) re-booted the emulator and re-ran gradle exactly once" || bad "(8) gradle runs=$(wc -l <"$T/gradle.lost" 2>/dev/null) emulator starts=$(wc -l <"$T/emu.started" 2>/dev/null)"
[ "$(procs)" = 0 ] && ok "(8) no process left" || bad "(8) $(procs) process(es) left"

reset
rm -f "$T/gradle.serial" "$T/gradle.adbport" "$T/adb.log"
"$H/cardtools-serve" <"$T/in" >"$T/o9" 2>&1
grep -qx 'emulator-557[0-9]' "$T/gradle.serial" 2>/dev/null && ok "(9) gradle env has ANDROID_SERIAL=emulator-<slot port>" || bad "(9) gradle serial: $(cat "$T/gradle.serial" 2>/dev/null)"
[ "$(sort -u "$T/gradle.adbport" 2>/dev/null)" = unset ] && ok "(9) gradle env has no ANDROID_ADB_SERVER_PORT (default server 5037)" || bad "(9) gradle adb port: $(cat "$T/gradle.adbport" 2>/dev/null | tr '\n' ' ')"
! grep -q 'kill-server' "$T/adb.log" && ! grep -q 'kill-server' "$H/cardtools-serve" && ok "(9) no kill-server (calls nor source)" || bad "(9) kill-server present"
grep -q '^-s emulator-557[0-9] wait-for-device' "$T/adb.log" && ok "(9) wait-for-device on the slot serial before gradle" || bad "(9) no wait-for-device: $(head -n5 "$T/adb.log" | tr '\n' ' ')"
! grep -v '^start-server\|^devices' "$T/adb.log" | grep -qv '^-s emulator-' && ok "(9) every other adb call uses -s <serial>" || bad "(9) adb call without -s: $(grep -v '^-s emulator-\|^start-server\|^devices' "$T/adb.log" | head -n3 | tr '\n' ' ')"
[ "$(procs)" = 0 ] && ok "(9) no process left" || bad "(9) $(procs) process(es) left"

echo "tests=$((n - f))/$n"
exit $f
