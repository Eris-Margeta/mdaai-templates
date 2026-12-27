#!/bin/bash
# test-cardtools.sh: tests cardtools-serve and its client with a stand-in for the build machine.
# Run by hand after a change.
main() {
  set -u
  H=$(cd "$(dirname "$0")" && pwd)
  T=$(mktemp -d "${TMPDIR:-/tmp}/cardtools-test.XXXXXX")
  SRV=""
  trap '[ -n "$SRV" ] && kill $SRV 2>/dev/null; rm -rf "$T"' EXIT
  fails=0
  n=0
  ok() {
    n=$((n + 1))
    echo "PASS $1"
  }
  bad() {
    n=$((n + 1))
    fails=$((fails + 1))
    echo "FAIL $1"
  }
  export CARDTOOLS_REMOTE_PREFIX="bash -c" CARDTOOLS_SCRATCH=$T/scratch CARDTOOLS_WT_ROOT=$T/jobs CARDTOOLS_CI_LOCAL=$T/fake-ci-local CARDTOOLS_SOCK=$T/s.sock CARDTOOLS_KVM_DEV=$T/kvmdir/kvm
  export ANDROID_HOME=$T/sdk
  mkdir -p $T/jobs
  W=$T/jobs/TEST-CARD1
  git init -q $T/main
  git -C $T/main -c user.name=t -c user.email=t@t commit -q --allow-empty -m i
  git -C $T/main worktree add -q -b card/x $W
  mkdir -p $W/apps/phone/android $W/contracts
  echo '{}' >$W/contracts/api.json
  cat >$W/apps/phone/android/gradlew <<'EOF'
#!/bin/bash
echo "FAKE-GRADLE args: $*"; ls ../../../contracts >/dev/null || exit 9; echo "UNCOMMITTED: $(cat NEW.txt 2>/dev/null)"
case "$*" in *failme*) exit 7;; esac
EOF
  chmod +x $W/apps/phone/android/gradlew
  git -C $W add -A
  git -C $W -c user.name=t -c user.email=t@t commit -q -m g
  echo hello >$W/apps/phone/android/NEW.txt
  printf '#!/bin/bash\necho "FAKE-CI-LOCAL $*"; exit 0\n' >$T/fake-ci-local
  chmod +x $T/fake-ci-local
  python3 -I - $T/s.sock $H/cardtools-serve <<'PY' &
import os, socket, subprocess, sys
p, srv = sys.argv[1:3]; s = socket.socket(socket.AF_UNIX); s.bind(p); s.listen(8)
while True:
    c, _ = s.accept(); subprocess.Popen([srv], stdin=c, stdout=c); c.close()
PY
  SRV=$!
  for i in $(seq 50); do
    [ -S $T/s.sock ] && break
    sleep 0.1
  done
  cd $W || exit 1
  out=$($H/android-test --timeout 120 :app:testDebugUnitTest --tests 'a.b.C*' 2>&1)
  rc=$?
  [ $rc = 0 ] && echo "$out" | grep -q 'FAKE-GRADLE args: --no-daemon :app:testDebugUnitTest --tests a.b.C\*' && ok "trivial gradle task runs on fake host-b, rc 0, output streamed" || bad "trivial task rc=$rc: $out"
  echo "$out" | grep -q 'UNCOMMITTED: hello' && ok "uncommitted worktree file shipped" || bad "uncommitted not shipped"
  o=$(printf '{"op":"android","id":"x","dir":"a","args":["help"],"size":5}\nabcde' | env -u CARDTOOLS_REMOTE_PREFIX CARDTOOLS_HOST= $H/cardtools-serve 2>&1)
  echo "$o" | grep -q '^ANDROID-HOST-REFUSED no machine for Android builds' && echo "$o" | grep -q '^CARDTOOLS-RC 94' && ok "no build machine set: refused with the setting to change" || bad "no build machine: $o"
  [ -z "$(ls $T/scratch 2>/dev/null | grep -v '^\.slot')" ] && ok "scratch dir cleaned up" || bad "scratch left: $(ls $T/scratch)"
  $H/android-test failme >/dev/null 2>&1
  [ $? = 7 ] && ok "remote exit code returned (7)" || bad "exit code not returned"
  t0=$SECONDS
  o=$($H/android-test connectedDebugAndroidTest 2>&1)
  rc=$?
  [ $rc = 91 ] && echo "$o" | grep -q '^EMU-REFUSED .*: no usable /dev/kvm -> run emulator tests on a machine with hardware virtualization' && [ $((SECONDS - t0)) -le 10 ] && ok "no-kvm: connected*AndroidTest refused fast, rc 91 + pointer line" || bad "no-kvm refuse rc=$rc: $o"
  o=$($H/android-test --ui connectedDebugAndroidTest 2>&1)
  rc=$?
  [ $rc = 91 ] && echo "$o" | grep -q '^EMU-REFUSED' && ok "no-kvm: --ui refused" || bad "no-kvm --ui rc=$rc: $o"
  o=$($H/android-test :app:testDebugUnitTest 2>&1)
  rc=$?
  [ $rc = 0 ] && ok "no-kvm: unit tests unaffected" || bad "no-kvm unit rc=$rc: $o"
  mkdir -p $T/kvmdir
  : >$T/kvmdir/kvm
  o=$($H/android-test connectedDebugAndroidTest 2>&1)
  rc=$?
  echo "$o" | grep -q EMU-REFUSED && bad "kvm present still refused: $o" || ok "kvm present (fake probe): not refused, proceeds (rc $rc)"
  for a in ':app:x;id' 'help$(id)' '--init-script' '-I' '-Pfoo=$(id)' '--tests' '`id`' ':a b'; do
    o=$($H/android-test "$a" 2>&1)
    [ $? = 2 ] && echo "$o" | grep -q DENIED && ok "refused arg: $a" || bad "arg accepted: $a ($o)"
  done
  o=$($H/android-test --dir ../../etc help 2>&1)
  [ $? = 2 ] && ok "refused --dir traversal" || bad "dir traversal: $o"
  o=$($H/android-test --dir /etc help 2>&1)
  [ $? = 2 ] && ok "refused absolute --dir" || bad "abs dir: $o"
  printf '{"op":"sh","cmd":"id"}\n' | $H/cardtools-serve | grep -q 'DENIED: unknown op' && ok "no generic exec op (id/cat/ssh impossible)" || bad "generic op"
  printf '{"op":"android","id":"x","dir":"a","args":["help"],"size":5,"timeout":99999}\n' | $H/cardtools-serve | grep -q DENIED && ok "timeout capped" || bad "timeout cap"
  grep -n -E '\bssh\b|\.ssh|id_ed25519|subprocess.*(sh|bash)' $H/cardtools-client.py | grep -v -E '^\S+:\s*(#|"""|No ssh)' | grep -q -E 'ssh -|\["ssh|\.ssh' && bad "client touches ssh" || ok "client has no ssh/keys code"
  r=$($H/ci-local-card $W --smoke --where host-b 2>&1)
  [ $? = 0 ] && echo "$r" | grep -q "FAKE-CI-LOCAL $W --smoke --where host-b --id TEST-CARD1" && ok "ci-local-card runs ci-local for card worktree (id defaulted)" || bad "ci-local-card: $r"
  r=$($H/ci-local-card $T/main --smoke 2>&1)
  [ $? = 2 ] && ok "ci-local-card refuses non-card worktree" || bad "non-card wt: $r"
  r=$($H/ci-local-card $W --smoke ';id' 2>&1)
  [ $? = 2 ] && ok "ci-local-card refuses unknown arg" || bad "ci arg: $r"
  r=$($H/ci-local-card $W --base 'zz' 2>&1)
  [ $? = 2 ] && ok "ci-local-card validates --base" || bad "base: $r"
  printf '#!/bin/bash\nc=%s/cnt; n=$(cat $c 2>/dev/null || echo 0); echo $((n+1)) >$c\nif [ $n -lt 2 ]; then echo "ssh: connect to host x port 22: No route to host" >&2; exit 255; fi\nexec bash -c "$@"\n' "$T" >$T/flaky-ssh
  chmod +x $T/flaky-ssh
  rm -f $T/cnt
  r=$(CARDTOOLS_REMOTE_PREFIX=$T/flaky-ssh CARDTOOLS_RETRY_SLEEP=0.2 python3 -I - $W $H <<'PY2' 2>&1
import json, subprocess, sys, io, tarfile, os
w, h = sys.argv[1:3]
buf = io.BytesIO()
with tarfile.open(fileobj=buf, mode="w") as t:
    pass
data = buf.getvalue()
req = json.dumps({"op": "android", "id": "x", "dir": "apps/phone/android", "args": ["help"], "size": len(data)}).encode() + b"\n" + data
print(subprocess.run([h + "/cardtools-serve"], input=req, capture_output=True).stdout.decode())
PY2
  )
  echo "$r" | grep -q 'runner unreachable' && ! echo "$r" | grep -q 'short tar' && ok "unreachable host retried, no short-tar misreport" || bad "flaky host: $r"
  printf '{"op":"android","id":"x","dir":"a","args":["help"],"size":50}\nabc' | $H/cardtools-serve | grep -q 'short tar' && ok "truly short tar still rc 98" || bad "short tar detect"
  o=$($H/android-test --logcat TABS help 2>&1)
  [ $? = 2 ] && echo "$o" | grep -q -- '--logcat needs --ui' && ok "--logcat without --ui refused rc 2" || bad "logcat w/o ui: $o"
  o=$($H/android-test --ui --logcat 'BAD TAG;id' help 2>&1)
  [ $? = 2 ] && echo "$o" | grep -q 'tags matching' && ok "--logcat bad tag refused rc 2" || bad "logcat bad tag: $o"
  o=$($H/android-test --ui --logcat A,B,C,D,E,F,G,H,I help 2>&1)
  [ $? = 2 ] && ok "--logcat more than 8 tags refused rc 2" || bad "logcat 9 tags: $o"
  printf '{"op":"android","id":"x","dir":"a","args":["help"],"size":5,"logcat":["A"]}\nabcde' | $H/cardtools-serve | grep -q 'DENIED: logcat needs ui' && ok "server refuses logcat without ui" || bad "server logcat w/o ui"
  (
    export HOME=$T/lh ANDROID_HOME=$T/lh/.cache/android-test/sdk-1 CARDTOOLS_KVM_DEV=/dev/null
    S=$ANDROID_HOME C=$HOME/.cache/android-test
    mkdir -p $S/emulator $S/platform-tools $S/system-images/android-28/default/x86_64 $C/jdk-1/bin $C/avd/ui28.avd $T/lt/a
    printf 'x=1\n' >$C/avd/ui28.avd/config.ini
    printf '#!/bin/bash\nexit 0\n' >$C/jdk-1/bin/java
    printf '#!/bin/bash\necho "emu-start" >>%s/ev\nexec python3 -c "import time; time.sleep(600)" "$@" LCSTUB=%s\n' $T $T >$S/emulator/emulator
    cat >$S/platform-tools/adb <<EOS
#!/bin/bash
case "\$*" in *sys.boot_completed*) echo 1;; esac
case "\$*" in *"logcat -c"*) echo "logcat-clear" >>$T/ev;; *"logcat -d"*) echo "logcat-dump \$*" >>$T/ev; echo "01-01 TABS: tab=42ms";; *"emu kill"*) echo "emu-kill" >>$T/ev;; esac
exit 0
EOS
    printf '#!/bin/bash\necho "gradle-run" >>%s/ev\nexit 0\n' $T >$T/lt/a/gradlew
    chmod +x $S/emulator/emulator $S/platform-tools/adb $C/jdk-1/bin/java $T/lt/a/gradlew
    tar -c -C $T/lt . >$T/lt.tar
    sz=$(stat -c %s $T/lt.tar)
    for mode in with without; do
      rm -f $T/ev
      lc=
      [ $mode = with ] && lc=',"logcat":["TABS","START"]'
      {
        printf '{"op":"android","id":"lc","dir":"a","args":["help"],"size":%s,"ui":true%s}\n' $sz "$lc"
        cat $T/lt.tar
      } | $H/cardtools-serve >$T/lc.$mode 2>&1
      cp -f $T/ev $T/ev.$mode 2>/dev/null
    done
    echo done >$T/lc.done
  )
  if [ -e $T/lc.done ]; then
    awk '/== LOGCAT BEGIN ==/{b=1;next} /== LOGCAT END ==/{b=0} b' $T/lc.with | grep -q 'TABS: tab=42ms' && ok "logcat dump appears between the markers" || bad "no logcat section: $(tail -n8 $T/lc.with | tr '\n' ' ')"
    [ "$(grep -n -E '^(logcat-clear|gradle-run|logcat-dump|emu-kill)' $T/ev.with | cut -d: -f2 | cut -d' ' -f1 | tr '\n' ' ')" = "logcat-clear gradle-run logcat-dump emu-kill " ] && ok "logcat -c before the test step, dump before the emulator kill" || bad "logcat order: $(tr '\n' '|' <$T/ev.with)"
    grep -q "^logcat-dump .*-d -v time -s 'TABS:\*' 'START:\*'\| -d -v time -s TABS:\* START:\*" $T/ev.with && ok "logcat dump filtered to the given tags" || bad "logcat filter: $(grep logcat-dump $T/ev.with)"
    ! grep -q '^logcat' $T/ev.without && ok "no --logcat: no logcat adb calls" || bad "logcat calls without flag"
    ! grep -q 'LOGCAT' $T/lc.without && ok "no --logcat: no LOGCAT output" || bad "LOGCAT in plain run"
  else
    bad "logcat fake emulator run did not complete"
  fi
  kill $SRV
  SRV=""
  sleep 0.2
  $H/android-test help >/dev/null 2>&1
  [ $? = 111 ] && ok "socket down -> exit 111 with hint" || bad "socket down code"
  echo "tests $((n - fails))/$n"; exit $fails
}
main "$@"; exit $?
