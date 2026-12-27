#!/bin/bash
# test-cardtools-android-xml.sh: tests that an emulator run names the first failing test and brings
# its files back.
# Run by hand after a change.
set -u
H=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/andxml.XXXXXX")
trap 'rm -rf "$T"' EXIT
n=0
f=0
chk() {
  n=$((n + 1))
  if eval "$2"; then echo "ok   $1"; else
    f=$((f + 1))
    echo "FAIL $1"
  fi
}
mkdir -p "$T/root/app/build/outputs/androidTest-results/connected"
cat >"$T/root/app/build/outputs/androidTest-results/connected/TEST-a.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="x" tests="2" failures="1" errors="0" skipped="0">
  <testcase name="okTest" classname="com.x.OkTest" time="0.1"/>
  <testcase name="panelVisible" classname="com.x.NoticeTapTest" time="0.2">
    <failure message="fg: the panel must be visible (NoticeTapTest.kt:115)" type="java.lang.AssertionError">trace</failure>
  </testcase>
</testsuite>
XML
touch -d '1 hour ago' "$T/mark"
python3 - "$H/cardtools-serve" "$T/py.py" <<'PY'
import sys, re
s = open(sys.argv[1]).read()
m = re.search(r"python3 - \"\$R\" \"\$D/.start\" \"\$rc\" \"\$DL\" <<'PY'\n(.*?)\nPY\n", s, re.S)
open(sys.argv[2], "w").write(m.group(1).replace("%%", "%"))
PY
OUT=$(python3 "$T/py.py" "$T/root" "$T/mark" 1 0)
chk "result line keeps tests=/failures= format" 'echo "$OUT" | grep -q "^ANDEMU-RESULT FAIL tests=2 failures=1 errors=0 skipped=0 suites=1 gradle_rc=1"'
chk "first_fail names class.method and message" 'echo "$OUT" | grep -q "first_fail=NoticeTapTest.panelVisible: fg: the panel must be visible (NoticeTapTest.kt:115)"'
sed -i 's/failures="1"/failures="0"/; /<failure/d' "$T/root/app/build/outputs/androidTest-results/connected/TEST-a.xml"
OUT2=$(python3 "$T/py.py" "$T/root" "$T/mark" 0 0)
chk "PASS line has no first_fail" '! echo "$OUT2" | grep -q first_fail && echo "$OUT2" | grep -q "^ANDEMU-RESULT PASS"'
mkdir -p "$T/w/bin/main-ops" "$T/w/state/out" "$T/w/proj/build/ui-shots/androidtest/xml"
cp "$H/android-test" "$T/w/bin/main-ops/android-test"
printf 'import sys\nsys.exit(0)\n' >"$T/w/bin/main-ops/cardtools-client.py"
echo '<testsuite/>' >"$T/w/proj/build/ui-shots/androidtest/xml/a.xml"
echo log >"$T/w/proj/build/ui-shots/androidtest/logcat.txt"
(cd "$T/w" && BG_ID=zz MDAAI_GATE_ROOT="$T/w" bash bin/main-ops/android-test --dir proj --ui x >"$T/w.out" 2>&1)
chk "artifacts copied to state/out/bg-<id>-androidtest/" '[ -f "$T/w/state/out/bg-zz-androidtest/xml/a.xml" ] && [ -f "$T/w/state/out/bg-zz-androidtest/logcat.txt" ] && [ -f "$T/w/proj/build/ui-shots/androidtest/logcat.txt" ]'
git init -q "$T/repo"
mkdir -p "$T/repo/apps/phone/android/build/ui-shots/androidtest/xml" "$T/repo/sub/dir" "$T/repo/state/out"
echo '<testsuite/>' >"$T/repo/apps/phone/android/build/ui-shots/androidtest/xml/b.xml"
echo log2 >"$T/repo/apps/phone/android/build/ui-shots/androidtest/logcat.txt"
echo png >"$T/repo/apps/phone/android/build/ui-shots/screen.png"
(cd "$T/repo/sub/dir" && BG_ID=sub1 MDAAI_GATE_ROOT="$T/repo" bash "$T/w/bin/main-ops/android-test" --ui x >"$T/sub.out" 2>&1)
chk "subdir default --dir copies XML, logcat, and shots" '[ -f "$T/repo/state/out/bg-sub1-androidtest/xml/b.xml" ] && [ -f "$T/repo/state/out/bg-sub1-androidtest/logcat.txt" ] && [ -f "$T/repo/state/out/bg-sub1-androidtest/shots/screen.png" ] && [ -f "$T/repo/apps/phone/android/build/ui-shots/screen.png" ]'
(
  export HOME="$T/eh" ANDROID_HOME="$T/eh/.cache/android-test/sdk-1"
  export CARDTOOLS_REMOTE_PREFIX="bash -c" CARDTOOLS_SCRATCH="$T/escratch" CARDTOOLS_KVM_DEV=/dev/null
  S="$ANDROID_HOME" C="$HOME/.cache/android-test"
  mkdir -p "$S/emulator" "$S/platform-tools" "$S/system-images/android-28/default/x86_64" "$C/jdk-1/bin" "$C/avd/ui28.avd" "$T/et/a"
  printf 'x=1\n' >"$C/avd/ui28.avd/config.ini"
  printf '#!/bin/bash\nexit 0\n' >"$C/jdk-1/bin/java"
  printf '#!/bin/bash\nexec python3 -c "import time; time.sleep(600)" "$@" E2ESTUB=%s\n' "$T" >"$S/emulator/emulator"
  cat >"$S/platform-tools/adb" <<EOS
#!/bin/bash
case "\$*" in *sys.boot_completed*) echo 1;; esac
case "\$*" in
  *"logcat -c"*) echo "logcat-clear" >>"$T/eev";;
  *"logcat -d"*) echo "logcat-dump \$*" >>"$T/eev"; case "\$*" in *TABS*) echo "01-01 TABS: tab=42ms";; *) echo "01-01 E AndroidRuntime: full-log-line";; esac;;
  *"emu kill"*) echo "emu-kill" >>"$T/eev";;
esac
exit 0
EOS
  cat >"$T/et/a/gradlew" <<'EOS'
#!/bin/bash
R=$(pwd -P)
mkdir -p "$R/app/build/outputs/androidTest-results/connected"
cat >"$R/app/build/outputs/androidTest-results/connected/TEST-a.xml" <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="x" tests="2" failures="1" errors="0" skipped="0">
  <testcase name="okTest" classname="com.x.OkTest" time="0.1"/>
  <testcase name="panelVisible" classname="com.x.NoticeTapTest" time="0.2">
    <failure message="fg: the panel must be visible (NoticeTapTest.kt:115)" type="java.lang.AssertionError">trace</failure>
  </testcase>
</testsuite>
XML
exit 1
EOS
  chmod +x "$S/emulator/emulator" "$S/platform-tools/adb" "$C/jdk-1/bin/java" "$T/et/a/gradlew"
  tar -c -C "$T/et" . >"$T/et.tar"
  sz=$(stat -c %s "$T/et.tar")
  for mode in plain flagged; do
    rm -f "$T/eev"
    lc=
    [ "$mode" = flagged ] && lc=',"logcat":["TABS"]'
    {
      printf '{"op":"android","id":"e2e","dir":"a","args":[":app:connectedDebugAndroidTest"],"size":%s,"ui":true%s}\n' "$sz" "$lc"
      cat "$T/et.tar"
    } | "$H/cardtools-serve" >"$T/e2e.$mode" 2>&1
    cp -f "$T/eev" "$T/eev.$mode" 2>/dev/null
    mkdir -p "$T/unp.$mode"
    python3 - "$T/e2e.$mode" "$T/unp.$mode" <<'PY'
import base64, io, sys, tarfile
lines, cap, parts = open(sys.argv[1], errors="replace").read().splitlines(), False, []
for l in lines:
    if l.startswith("ANDSHOTS-BEGIN "): cap = True
    elif l.startswith("ANDSHOTS-END"): cap = False
    elif cap: parts.append(l.strip())
if parts:
    with tarfile.open(fileobj=io.BytesIO(base64.b64decode("".join(parts))), mode="r:") as tf:
        kw = {"filter": "data"} if hasattr(tarfile, "data_filter") else {}
        tf.extractall(sys.argv[2], **kw)
PY
  done
)
chk "e2e plain --ui ships XML + full logcat and names first_fail" 'grep -q "^ANDEMU-RESULT FAIL tests=2 failures=1 errors=0 skipped=0 suites=1 gradle_rc=1 first_fail=NoticeTapTest.panelVisible: fg: the panel must be visible (NoticeTapTest.kt:115)" "$T/e2e.plain" && [ "$(find "$T/unp.plain/androidtest/xml" -name "*-TEST-a.xml" | wc -l)" = 1 ] && grep -q "full-log-line" "$T/unp.plain/androidtest/logcat.txt"'
chk "e2e --logcat makes one logcat-dump and ships filtered logcat + XML" '[ "$(grep -c "^logcat-dump " "$T/eev.flagged")" = 1 ] && grep -q "TABS: tab=42ms" "$T/unp.flagged/androidtest/logcat.txt" && [ "$(find "$T/unp.flagged/androidtest/xml" -name "*-TEST-a.xml" | wc -l)" = 1 ]'
echo "test-cardtools-android-xml: $((n - f))/$n"
[ "$f" = 0 ]
