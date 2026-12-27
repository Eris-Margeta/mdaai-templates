#!/bin/bash
# test-ci-local-slotclean.sh
cd "$(dirname "$0")" || exit 1
CORE_DIR="${CORE_DIR:-$PWD}" CI_LOCAL_TIMEOUT_SCALE=1 python3 -B - <<'PY' || exit 1
import argparse, os, shutil, signal, subprocess, sys, tempfile, threading, time
sys.path.insert(0, os.environ["CORE_DIR"])
import ci_local_core as c

D = tempfile.mkdtemp(prefix="slotclean-")
REPO, BIN = os.path.join(D, "mirror"), os.path.join(D, "bin")
os.makedirs(REPO); os.makedirs(BIN)
G = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
def git(*a):
    return subprocess.run(["git", "-C", REPO, *a], env=G, check=True, capture_output=True, text=True).stdout.strip()
git("init", "-q")
open(os.path.join(REPO, "package.json"), "w").write("{}")
git("add", "-A"); git("commit", "-qm", "x")
SHA = git("rev-parse", "HEAD")
open(os.path.join(BIN, "bun"), "w").write(
    '#!/bin/sh\nmkdir -p node_modules && touch node_modules/half\n'
    '[ -n "$HANG" ] && { echo $$ > "$HANG"; exec sleep 60; }\n[ -n "$FAIL" ] && exit 1\ntouch node_modules/done\n')
os.chmod(os.path.join(BIN, "bun"), 0o755)

INSTALL = {"run": "bun install --frozen-lockfile"}
OK = {"run": "true"}
def hang(mark="pid"):
    return {"run": 'echo $$ > "%s"; exec sleep 60' % os.path.join(D, mark)}
def hang_install(mark="pid"):
    return {"run": "bun install", "env": {"HANG": os.path.join(D, mark)}}
def limit(st):
    return dict(st, **{"timeout-minutes": 0.02})

def runner(name):
    a = argparse.Namespace(scratch=os.path.join(D, name, "run%f" % time.time()), cache=os.path.join(D, name, "cache"),
                           mirror=REPO, sha=SHA, base=SHA, parallel=8, cargo_jobs=2)
    r = c.Runner(a)
    r.log = lambda m: None
    return r

def steps(r, jid, ss):
    r.tl.jid = jid
    ws = r.workspace(jid)
    st = r.base_state({}, jid, {"timeout-minutes": 2}, ws, {}, jid)
    st["path"].insert(0, BIN)
    with open(os.path.join(D, "log-" + jid), "ab") as f:
        r.exec_steps(ss, st, f, jid)
    return ws

def waitfor(mark):
    p = os.path.join(D, mark)
    end = time.time() + 30
    while not (os.path.exists(p) and open(p).read().strip()):
        assert time.time() < end, "step never started: " + mark
        time.sleep(0.02)
    pid = int(open(p).read())
    os.unlink(p)
    return pid

FAILS = []
def check(name, jid, kept):
    r = runner(name)
    ws = r.workspace(jid)
    got = os.path.exists(os.path.join(ws, "node_modules", "half"))
    r.ws_release()
    ok = got == kept
    print("%s %s/%s: node_modules %s (want %s)" % ("ok " if ok else "BAD", name, jid,
          "kept" if got else "removed", "kept" if kept else "removed"))
    ok or FAILS.append(name + "/" + jid)

r = runner("limit")
steps(r, "inst", [limit(hang_install())])
steps(r, "test", [INSTALL, limit(hang())])
steps(r, "other", [INSTALL, OK])
r.ws_release()
check("limit", "inst", False); check("limit", "test", True); check("limit", "other", True)

r = runner("doubt")
steps(r, "noinst", [{"run": "mkdir -p node_modules && touch node_modules/half"}, limit(hang())])
steps(r, "both", [INSTALL, limit({"run": "bun install && exec sleep 60"})])
steps(r, "failed", [dict(INSTALL, env={"FAIL": "1"}, **{"continue-on-error": True}), INSTALL, limit(hang())])
steps(r, "comment", [INSTALL, limit({"run": "# no bun install here\nexec sleep 60"})])
r.ws_release()
for j in ("noinst", "both", "failed"):
    check("doubt", j, False)
check("doubt", "comment", True)

NAV = 'mkdir -p "$RUNNER_TEMP/pw" && cd "$RUNNER_TEMP/pw" && bun add --exact @playwright/test@1.65.1\ncd "$GITHUB_WORKSPACE"\n'
PROOF = 'pw="$RUNNER_TEMP/pw-proof"\nmkdir -p "$pw" && (cd "$pw" && bun add --exact @playwright/test@1.65.1 >/dev/null)\n'
r = runner("nav")
for n, s in (("nav", NAV), ("proof", PROOF)):
    mark = os.path.join(D, "ran-" + n)
    steps(r, n + "-red", [INSTALL, {"run": s + 'touch "%s-red"; exit 1' % mark}])
    steps(r, n + "-killed", [INSTALL, limit({"run": s + 'touch "%s-killed"; exec sleep 60' % mark})])
    steps(r, n + "-add", [INSTALL, limit({"run": s, "env": {"HANG": mark + "-add"}})])
r.ws_release()
for n in ("nav", "proof"):
    for k in ("red", "killed", "add"):
        assert os.path.exists(os.path.join(D, "ran-%s-%s" % (n, k))), "step never got there: %s-%s" % (n, k)
        check("nav", n + "-" + k, True)

r = runner("cancel")
th = []
def start(j, ss, mark):
    th.append(threading.Thread(target=steps, args=(r, j, ss), daemon=True))
    th[-1].start()
    waitfor(mark)
start("t1", [INSTALL, hang("p2")], "p2")
start("t2", [INSTALL, hang("p3")], "p3")
start("inst", [hang_install("p1")], "p1")
r.shutdown()
[t.join() for t in th]
check("cancel", "inst", False); check("cancel", "t1", True); check("cancel", "t2", True)

for name, ss, kept in (("hard-inst", [hang_install("h")], False), ("hard-test", [INSTALL, hang("h")], True)):
    pid = os.fork()
    if pid == 0:
        try:
            steps(runner(name), "j", ss)
        finally:
            os._exit(0)
    step = waitfor("h")
    os.kill(pid, signal.SIGKILL)
    os.waitpid(pid, 0)
    os.killpg(os.getpgid(step), signal.SIGKILL)
    check(name, "j", kept)

shutil.rmtree(D, ignore_errors=True)
if FAILS:
    sys.exit("FAILED: " + " ".join(FAILS))
print("ok slotclean")
PY
