#!/usr/bin/env bash
# test-bg-launchd.sh
set -u
B=$(cd "$(dirname "$0")" && pwd -P)/bg
T=$(mktemp -d "${TMPDIR:-/tmp}/bg-launchd.XXXXXX") || exit 2
T=$(cd "$T" && pwd -P)
P=ldt$$
export MDAAI_GATE_ROOT=$T
unset BG_SYSTEMD_RUN BG_IS_ACTIVE INVOCATION_ID XPC_SERVICE_NAME
fail=0
ck() {
  if [ "$2" = "$3" ]; then
    echo "PASS $1"
  else
    printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"
    fail=1
  fi
}
if [ "$(uname -s)" = Darwin ]; then
  echo "launchctl: real"
  L=launchctl
else
  echo "launchctl: stand-in (no Mac here)"
  export BG_OS=Darwin BG_LAUNCHCTL=$T/launchctl
  L=$BG_LAUNCHCTL
  mkdir -p "$T/jobs"
  cat >"$L" <<'PY'
#!/usr/bin/env python3
import os, plistlib, signal, subprocess, sys
jobs = os.path.join(os.path.dirname(os.path.realpath(__file__)), "jobs")
cmd, target = sys.argv[1], sys.argv[2]
parts = target.split("/")
if cmd == "print" and len(parts) == 2:
    sys.exit(0 if parts[0] == "user" else 113)
if cmd == "bootstrap":
    with open(sys.argv[3], "rb") as f:
        job = plistlib.load(f)
    env = {k: os.environ[k] for k in ("HOME", "BG_OS", "BG_LAUNCHCTL")}
    env.update(job["EnvironmentVariables"], XPC_SERVICE_NAME=job["Label"])
    with open(job["StandardErrorPath"], "ab") as err:
        p = subprocess.Popen(job["ProgramArguments"], env=env, cwd=job["WorkingDirectory"], start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=err)
    with open(os.path.join(jobs, job["Label"]), "w") as f:
        f.write(str(p.pid))
    sys.exit(0)
f = os.path.join(jobs, parts[-1])
if parts[0] != "user" or not os.path.exists(f):
    sys.exit(113)
pid = int(open(f).read())
try:
    run = open("/proc/%d/stat" % pid).read().rsplit(")", 1)[1].split()[0] != "Z"
except OSError:
    run = False
if cmd == "print":
    print("%s = {\n\tstate = %s\n}" % (target, "running" if run else "not running"))
elif cmd == "bootout":
    if run:
        os.kill(pid, signal.SIGTERM)
    os.unlink(f)
PY
  chmod +x "$L"
fi
known() { "$L" print "gui/$(id -u)/mdaai-bg-$1" >/dev/null 2>&1 || "$L" print "user/$(id -u)/mdaai-bg-$1" >/dev/null 2>&1; }
cleanup() {
  for j in ok bad long left next; do
    "$L" bootout "gui/$(id -u)/mdaai-bg-$P-$j" >/dev/null 2>&1
    "$L" bootout "user/$(id -u)/mdaai-bg-$P-$j" >/dev/null 2>&1
  done
  rm -rf -- "${T:?}"
}
trap cleanup EXIT
cd "$T" || exit 2

o=$(TEST_WORD='two  words & <x>' "$B" "$P-ok" -- bash -c 'echo "$PWD|$TEST_WORD|$1"; echo last' _ 'a "b" $c')
ck "start says the same line" "$o" "LAUNCHED bg $P-ok unit=mdaai-bg-$P-ok log=state/out/bg-$P-ok.log"
o=$("$B" wait "$P-ok" --max 60s)
ck "wait: rc and end line" "$? $o" "0 BG-END rc=0 $P-ok"
ck "log: folder, passed variable, arguments, end line" "$(cat "state/out/bg-$P-ok.log")" \
  "$T|two  words & <x>|a \"b\" \$c
last
BG-END rc=0 $P-ok"
ck "one inbox line" "$(cut -f2-7 state/inbox/inbox.tsv | tr '\t' ' ')" "bg $P-ok DID rc=0 last state/out/bg-$P-ok.log"
known "$P-ok"
ck "after wait launchd has forgotten the job, no description left" "$? $(ls state/out | grep -c plist)" "$(
  known none-such
  echo $?
) 0"

"$B" "$P-bad" -- bash -c 'echo oops; exit 7' >/dev/null
o=$("$B" wait "$P-bad" --max 60s)
ck "a failing job gives its rc" "$? $o $(cut -f4,5 state/inbox/inbox.tsv | tail -n 1 | tr '\t' ' ')" "7 BG-END rc=7 $P-bad DIDNT rc=7"

"$B" "$P-long" -- bash -c 'while [ ! -e go ]; do sleep 0.2; done; echo went' >/dev/null
o=$("$B" wait "$P-long" --max 2s)
ck "a running job: wait stops with 124" "$? $o" "124 BG-WAIT still-running $P-long log=state/out/bg-$P-long.log"
ck "the description is for the owner only" "$(ls -l "state/out/bg-$P-long.plist" | cut -c1-10)" "-rw-------"
"$B" --after "$P-long" "$P-next" -- echo second >/dev/null
"$B" "$P-left" -- true >/dev/null
"$B" --run "$P-x" -- true >/dev/null 2>&1
ck "--run by hand is refused" "$?" 2
ck "--after: the second job has not begun" "$(cat "state/out/bg-$P-next.log")" "QUEUED behind $P-long"
: >go
"$B" wait "$P-long" --max 60s >/dev/null
ck "the first job ends" "$?" 0
"$B" wait "$P-next" --max 60s >/dev/null
ck "then the second runs" "$? $(sed -n 2,3p "state/out/bg-$P-next.log" | tr '\n' ' ')" "0 START after $P-long second "

[ $fail = 0 ] && echo "PASS test-bg-launchd"
exit $fail
