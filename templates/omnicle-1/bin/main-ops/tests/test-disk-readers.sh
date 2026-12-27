#!/usr/bin/env bash
# test-disk-readers.sh
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/dr-test.XXXXXX")
trap 'chmod -R u+rw "$T"; rm -rf "$T"' EXIT
python3 -I - "$HERE/disk-readers" "$T" <<'PY'
import json, os, subprocess, sys
prog, T = sys.argv[1:]
UID = os.getuid()
fails = 0

def proc(f, pid, read, unit="a.service", ppid=1, start=None, state="S", ign=0, argv=("tool",), unreadable=False, syscr=None, uid=UID, write=0):
    d = f"{f}/{pid}"
    os.makedirs(d)
    rest = [state, str(ppid)] + ["0"] * 17 + [str(start or pid)]
    open(f"{d}/stat", "w").write(f"{pid} (x y) {' '.join(rest)}\n")
    open(f"{d}/status", "w").write(f"Name:\tx\nUid:\t{uid}\t{uid}\t{uid}\t{uid}\nSigIgn:\t{ign:016x}\n")
    open(f"{d}/cgroup", "w").write(f"0::/user.slice/app.slice/{unit}\n")
    open(f"{d}/cmdline", "w").write("\0".join(argv) + "\0")
    open(f"{d}/io", "w").write(f"syscr: {read if syscr is None else syscr}\nread_bytes: {read}\nwrite_bytes: {write}\n")
    if unreadable:
        os.chmod(f"{d}/io", 0)

def run(name, frames, disk, extra=("--json",)):
    base = f"{T}/{name}"
    for i, (procs, sectors) in enumerate(zip(frames, disk)):
        f = f"{base}/frames/{i:03d}"
        os.makedirs(f)
        open(f"{f}/diskstats", "w").write(f" 8 0 sda 1 0 {sectors} 0 0 0 0 0 0 0 0\n 8 1 sda1 1 0 {sectors} 0 0 0 0 0 0 0 0\n")
        for p in procs:
            proc(f, **p)
    env = dict(os.environ, DISK_READERS_FRAMES=f"{base}/frames", DISK_READERS_OUT=f"{base}/out")
    r = subprocess.run([sys.executable, "-I", prog, *extra], env=env, capture_output=True, text=True)
    if r.returncode:
        print(r.stderr[-1500:])
        return None, r.stdout, base
    return (json.loads(r.stdout) if "--json" in extra else None), r.stdout, base

def check(name, got, want):
    global fails
    ok = got == want
    fails += not ok
    print(("ok   " if ok else "FAIL ") + name + ("" if ok else f": got {got!r} want {want!r}"))

def reads(j):
    return {u["unit"]: u["read_bytes"] for u in j["units"]} if j else None

P = lambda pid, read, **k: dict(pid=pid, read=read, **k)

j, *_ = run("two", [[P(10, 100), P(11, 50)], [P(10, 1100), P(11, 250)]], [0, 4])
check("two processes of one unit", reads(j), {"a.service": 1200})
check("share of the disk and not assigned", j and (j["disk_read_bytes"], j["not_assigned_pct"]), (2048, 41.4))

j, *_ = run("waited", [[P(10, 0), P(11, 0, ppid=10)], [P(10, 0), P(11, 300, ppid=10)], [P(10, 520)]], [0, 1, 2])
check("child waited for counts once", reads(j), {"a.service": 520})

j, *_ = run("late", [[P(10, 0), P(11, 0, ppid=10)], [P(10, 0), P(11, 300, ppid=10)], [P(10, 0)], [P(10, 500)]], [0, 1, 1, 2])
check("child waited for, numbers one look late", reads(j), {"a.service": 500})

j, *_ = run("late0", [[P(10, 0), P(11, 0, ppid=10)], [P(10, 0), P(11, 0, ppid=10, syscr=300, write=70)], [P(10, 0)], [P(10, 0, syscr=300, write=70)]], [0, 1, 1, 2])
check("numbers one look late, nothing read from disk", j and [(u["read_bytes"], u["syscr"], u["write_bytes"]) for u in j["units"]], [(0, 300, 70)])

j, *_ = run("chain", [[P(10, 0)], [P(10, 0), P(11, 100, ppid=10), P(12, 200, ppid=11)], [P(10, 300)]], [0, 1, 1])
check("a chain of ended children counts once", reads(j), {"a.service": 300})

ign = 1 << 16
j, *_ = run("nowait", [[P(10, 0, ign=ign)], [P(10, 0, ign=ign), P(11, 300, ppid=10)], [P(10, 400, ign=ign)]], [0, 1, 2])
check("child not waited for", reads(j), {"a.service": 700})

j, *_ = run("zombie", [[P(10, 0)], [P(10, 0), P(11, 300, ppid=10)], [P(10, 0), P(11, 0, ppid=10, state="Z", unreadable=True)], [P(10, 300)]], [0, 1, 1, 1])
check("a zombie is not counted twice nor called unreadable", j and (reads(j), j["unreadable"]), ({"a.service": 300}, []))

j, *_ = run("reuse", [[P(10, 900, start=1)], [P(10, 100, start=2, unit="b.service")]], [0, 1])
check("process id used again", reads(j), {"b.service": 100})

j, *_ = run("back", [[P(10, 900)], [P(10, 100)], [P(10, 150)]], [0, 1, 1])
check("counter jumps back", j and (reads(j), j["counter_back"]), ({"a.service": 50}, 1))

j, out, _ = run("unread", [[P(10, 0), P(11, 5, unit="s.service", unreadable=True)], [P(10, 10), P(11, 9, unit="s.service", unreadable=True)]], [0, 1])
check("unreadable process is counted and named", j and j["unreadable"], [{"unit": "s.service", "program": "tool", "processes": 1}])

j, *_ = run("other", [[], [P(10, 100, uid=UID + 1)]], [0, 1])
check("another user's process is not ours", reads(j), {})

names = ["mdaai-w-W9999-CARD902406.service", "mdaai-w-W9999-CARD935601.service", "mdaai-w-J9999-CARD935603-AJ1.service",
         "mdaai-bg-W9999-CARD902402-suite.service", "mdaai-bg-J9999-CARD935614-AJ1-suite.service",
         "mdaai-bg-land-W9999-CARD82931798258994.service", "mdaai-bg-W9999-CARD0001-watch.service", "dash-http.service"]
j, *_ = run("names", [[], [P(20 + i, 10, unit=n) for i, n in enumerate(names)]], [0, 1])
check("names put together", reads(j), {"mdaai-w-* worker": 20, "mdaai-w-* judge": 10, "mdaai-bg-* suite": 20,
      "mdaai-bg-* land": 10, "mdaai-bg-* watch": 10, "dash-http.service": 10})

groups = {
    "run-cilocal-*.scope": ["run-cilocal-AB-shop-app-pu-0101T051109-1864233.scope", "run-cilocal-AB-shop-app-tl-0101T043031-1407758.scope", "run-cilocal-W9999-CARD35543725553.scope"],
    "mdaai-bg-* alci": ["mdaai-bg-AB-shopapp-0101-044500-alci2.service", "mdaai-bg-AB-shopapp-0101-062748-alci1.service"],
    "mdaai-bg-* EXAMPLELIBPRE-LAND": ["mdaai-bg-EXAMPLELIBPRE-LAND-W9999-CARD0001-abcdef0123-2.service", "mdaai-bg-EXAMPLELIBPRE-LAND-W9999-CARD0002-abcdef0124.service"],
    "mdaai-bg-* green": ["mdaai-bg-W9999-CARD0003-green2.service", "mdaai-bg-W9999-CARD0003-green.service", "mdaai-bg-W9999-CARD902402-AF1-green.service"],
    "mdaai-bg-* adv": ["mdaai-bg-V1-adv-A1.service", "mdaai-bg-V1-adv-A2.service"],
    "mdaai-bg-* feeder": ["mdaai-bg-SHOPAPP-RUN1-feeder.service"],
    "mdaai-bg-* r-host-b": ["mdaai-bg-W9999-CARD902402-r-host-b.service"],
    "mdaai-bg-* r-host-c": ["mdaai-bg-W9999-CARD902402-r-host-c.service"],
    "mdaai-bg-* (no step)": ["mdaai-bg-W9999-CARD902402.service"],
    "run-*.service": ["run-p276151-i142764762.service", "run-r0123456789abcdef.service"],
    "session-*.scope": ["session-12.scope"],
    "sccache-server-*.scope": ["sccache-server-492131717-3942525-16514.scope", "sccache-server-492131717-1850841-4910.scope"],
    "ci-local-clean-*.service": ["ci-local-clean-1407758-1700000000000000000.service"],
    "mdaai-trash-*.service": ["mdaai-trash-W9999-CARD650763421.service"],
    "tmux-spawn-*.scope": ["tmux-spawn-aaaaaaaa-0000-4000-8000-000000000001.scope"],
    "ci-local-watch.service": ["ci-local-watch.service"],
}
real = [n for v in groups.values() for n in v]
j, *_ = run("unitnames", [[], [P(20 + i, 10, unit=n) for i, n in enumerate(real)]], [0, 1])
check("transient unit names put together", reads(j), {k: 10 * len(v) for k, v in groups.items()})

argvs = [("/usr/bin/bash", "/x/bin/wt-inventory", "--token", "SECRET1"), ("python3", "-c", "key='SECRET2'"),
         ("curl", "-H", "Authorization: SECRET3"), ("git", "-C", "/x", "-c", "h=SECRET4", "status", "SECRET5")]
j, out, base = run("cmd", [[], [P(30 + i, 10, unit=f"u{i}.service", argv=a) for i, a in enumerate(argvs)]], [0, 1])
check("command without arguments", j and sorted(u["command"] for u in j["units"]), ["bash wt-inventory", "curl", "git status", "python3 -c"])
tsv = [f for f in os.listdir(f"{base}/out")]
check("one tsv file", (len(tsv), tsv[0].endswith(".tsv")), (1, True))
check("no secret in any output", "SECRET" in out + open(f"{base}/out/{tsv[0]}").read(), False)

_, out, _ = run("table", [[P(10, 0), P(11, 0, unit="b.service")], [P(10, 100), P(11, 900, unit="b.service")]], [0, 4], extra=("--top", "1"))
check("table: biggest first, top, header", ("MANUAL: measurement by hand" in out, "b.service" in out, "a.service" in out, "not assigned" in out, "waited for" in out), (True, True, False, True, True))
print("FAILS", fails)
sys.exit(1 if fails else 0)
PY
