#!/bin/bash
# test-worker-telemetry-waitloop.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/test-wt-waitloop.XXXXXX")
trap 'rm -rf "$T"' EXIT
mkdir -p "$T/root/state/out" "$T/root/state/workers"
cat >"$T/fx.txt" <<'FX'
## W9999-CARD012310-R4
{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "miCasakg", "name": "Bash", "input": {"command": "htim wait-active --limit 9m --summary -- /opt/mdaai/hq/bin/main-ops/bg wait W9999-CARD012310-R4-full2"}}]}}
{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "miCasakg", "is_error": true, "content": "Exit code 124\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nBG-WAIT running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nwait-active: limit 9m 00s passed, not idle (last activity 45s ago); extending, hard cap 36m 00s\nBG-WAIT still-running W9999-CARD012310-R4-full2 log=state/out/bg-W9999-CARD012310-R4-full2.log\nwait-active: NOT OK rc=124 wall=9m 01s extended=yes"}]}}
{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "m7cNtBbh", "name": "Bash", "input": {"command": "htim wait-active --limit 9m --summary -- /opt/mdaai/hq/bin/main-ops/bg wait W9999-CARD012310-R4-full3"}}]}}
{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "m7cNtBbh", "is_error": true, "content": "Exit code 124\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT still-running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nwait-active: NOT OK rc=124 wall=9m 00s"}]}}
{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "c5ATLB9s", "name": "Bash", "input": {"command": "htim wait-active --limit 9m --summary -- /opt/mdaai/hq/bin/main-ops/bg wait W9999-CARD012310-R4-full3"}}]}}
{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "c5ATLB9s", "is_error": true, "content": "Exit code 124\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nBG-WAIT running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nwait-active: limit 9m 00s passed, not idle (last activity 45s ago); extending, hard cap 36m 00s\nBG-WAIT still-running W9999-CARD012310-R4-full3 log=state/out/bg-W9999-CARD012310-R4-full3.log\nwait-active: NOT OK rc=124 wall=9m 02s extended=yes"}]}}
## W9999-CARD0092
{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "U74m5ZbA", "name": "Bash", "input": {"command": "/opt/mdaai/hq/bin/main-ops/bg wait W9999-CARD0092-v-host-b"}}]}}
{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "U74m5ZbA", "is_error": true, "content": "Exit code 124\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT still-running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log"}]}}
{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "xWWSxErx", "name": "Bash", "input": {"command": "/opt/mdaai/hq/bin/main-ops/bg wait W9999-CARD0092-v-host-b"}}]}}
{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "xWWSxErx", "is_error": true, "content": "Exit code 124\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log\nBG-WAIT still-running W9999-CARD0092-v-host-b log=state/out/bg-W9999-CARD0092-v-host-b.log"}]}}
{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "gJ4pvMTD", "name": "Bash", "input": {"command": "/opt/mdaai/hq/bin/main-ops/bg wait W9999-CARD0092-v-host-c"}}]}}
{"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "gJ4pvMTD", "is_error": true, "content": "Exit code 124\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log\nBG-WAIT still-running W9999-CARD0092-v-host-c log=state/out/bg-W9999-CARD0092-v-host-c.log"}]}}
FX
python3 -I - "$HERE" "$T" <<'PY'
import copy, json, os, sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import worker_telemetry as wt
tmp = Path(sys.argv[2]); root = tmp / "root"
res = []
def ok(name, good, val=""):
    res.append(good); print(("ok " if good else "FAIL ") + name, val)
def feed(events):
    agg = copy.deepcopy(wt.EMPTY)
    for n, ev in enumerate(events):
        wt.Telemetry.feed(agg, ev, 1000.0 + n)
    return agg
def call(n, cmd, out, err):
    u = f"t{n}"
    return [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": u, "name": "Bash", "input": {"command": cmd}}]}},
            {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": u, "is_error": err, "content": out}]}}]
def rep(agg):
    return max(agg["rep"].values() or [0])
def thrice(cmd, out="Exit code 1\nFAIL test_x: 1 failed", err=True):
    return rep(feed([e for n in range(3) for e in call(n, cmd, out, err)]))

fx = {}
for l in (tmp / "fx.txt").read_text().splitlines():
    if l.startswith("## "):
        cur = fx.setdefault(l[3:], [])
    elif l:
        cur.append(json.loads(l))
for wid, ev in fx.items():
    a = feed(ev)
    ok(f"fixture-{wid}-no-loop", len(ev) == 6 and rep(a) < 3, rep(a))

B = "/opt/mdaai/hq/bin/main-ops/bg"
red = "Exit code 124\nBG-WAIT still-running J FAIL"
for name, cmd in (("bg-wait", f"{B} wait W1-t"), ("htim-wait-active", f"htim wait-active --limit 9m --summary -- {B} wait W1-t"),
                  ("npx-wait-active", f"npx holy-time-is-money wait-active --limit 9m -- {B} wait W1-t --max 5m 2>&1 | tail -3"),
                  ("htim-wait-file", "htim wait-file /tmp/x.done --limit 9m"), ("remote-run-status", "remote-run --status 1234"),
                  ("job-named-like-test", f"cd /x && {B} wait W1-ci-local")):
    v = thrice(cmd, red)
    ok(f"wait-{name}", v == 0, v)
for name, cmd in (("plain-test", "bash bin/main-ops/test-x.sh"),
                  ("wait-active-runs-test", "htim wait-active --limit 9m --summary -- bash bin/main-ops/test-x.sh"),
                  ("wait-active-runs-test-near-state", "htim wait-active --limit 9m -- bash -c 'bash test-x.sh > state/out/bg-x.log'"),
                  ("wait-then-test", f"{B} wait W1-t; bash bin/main-ops/test-x.sh"),
                  ("bg-start-and-wait", f"{B} W1-t -- bash test-x.sh && {B} wait W1-t")):
    v = thrice(cmd)
    ok(f"real-loop-{name}", v == 3, v)

edit = [{"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "e", "name": "Edit", "input": {"file_path": "/x/a.py"}}]}}]
a = feed(edit + [e for n in range(50) for e in call(n, f"{B} wait W1-t", "Exit code 124\nBG-WAIT running W1-t", True)])
ok("live-waits-not-noprogress", a["np"] <= 1, a["np"])

wid = "W9999-DEADWAIT"
def run(job, alive=(), end=False, after=()):
    ev = call(1, f"htim wait-active --limit 9m -- {B} wait {job}", "Exit code 3\nBG-END rc=unknown (unit gone, no end file)", True) + list(after)
    (root / "state/workers" / f"{wid}.events.jsonl").write_text("".join(json.dumps(e) + "\n" for e in ev))
    for p in (root / "state").rglob("*"):
        if p.is_file() and p.suffix != ".jsonl":
            p.unlink()
    if end:
        (root / "state/out" / f"bg-{job}.end").write_text(f"rc=1 id={job}\n")
    (tmp / "units").write_text(f"{wid}\t{wt.now() - 60}\n")
    (tmp / "bg").write_text("".join(f"{j}\n" for j in alive))
    os.environ.update(BOARD_UNITS=str(tmp / "units"), BOARD_BGALL=str(tmp / "bg"), BOARD_BGJOBS=str(tmp / "nojobs"))
    (tmp / "nojobs").write_text("")
    return "DEAD-WAIT bg:" + job in json.dumps(wt.evaluate(root), default=str)
ok("dead-job-named", run(f"{wid}-v"))
ok("live-job-not-named", not run(f"{wid}-v", alive=[f"{wid}-v"]))
ok("ended-job-not-named", not run(f"{wid}-v", end=True))
ok("moved-on-not-named", not run(f"{wid}-v", after=call(2, "ls", "a", False)))
sys.exit(0 if all(res) else 1)
PY
