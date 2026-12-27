#!/usr/bin/env bash
# test-idle-wait.sh
here=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/test-idle-wait.XXXXXX")
sleep 300 &
LIVE=$!
trap 'kill $LIVE; rm -rf "$T"' EXIT
fails=0
ok() { if eval "$2"; then echo "ok   $1"; else
  echo "FAIL $1"
  fails=$((fails + 1))
fi; }
mkdir "$T/path"
cat >"$T/path/ssh" <<'S'
#!/bin/bash
while [ "$1" = -o ]; do shift 2; done
echo "$1" >>"$R/asked"
cat "$R/host.$1" 2>/dev/null || exit 255
S
chmod +x "$T/path/ssh"
printf '#!/bin/sh\ncat "$R/squeue.json" 2>/dev/null || exit 1\n' >"$T/path/squeue"
cat >"$T/path/sinfo" <<'S'
#!/bin/sh
[ -e "$R/sinfo.json" ] || exit 1
case " $* " in *" -N "*) exec cat "$R/sinfo.json" ;; esac
exec python3 -I - "$R/sinfo.json" <<'P'
import json, sys
merged = {}
for n in json.load(open(sys.argv[1]))["sinfo"]:
    m = merged.setdefault(tuple(n["node"]["state"]), n)
    if m is not n:
        m["nodes"]["nodes"] += n["nodes"]["nodes"]
        for k in ("total", "allocated"):
            m["cpus"][k] += n["cpus"][k]
        m["memory"]["maximum"] = max(m["memory"]["maximum"], n["memory"]["maximum"])
        m["memory"]["allocated"] += n["memory"]["allocated"]
print(json.dumps({"sinfo": list(merged.values())}))
P
S
chmod +x "$T/path/squeue" "$T/path/sinfo"
nodes() {
  python3 -I - "$@" >"$R/sinfo.json" <<'P'
import json, sys
a = sys.argv[1:] + ["0", "0"]
out = []
for name, st, used, cpus, spec, mem, mspec, feat, disk in (
    ("host-b", a[0], a[2], 16, "12-15", 22000, 10000, "ssd", 2),
    ("host-c", a[1], a[3], 22, "16-21", 124000, 94000, "ramdisk", 4),
):
    out.append({"node": {"state": st.split("+")}, "nodes": {"nodes": [name]}, "cpus": {"total": cpus, "allocated": int(used)},
                "memory": {"maximum": mem, "allocated": 0}, "resource_spec": {"cpus": spec, "memory": mspec},
                "features": {"active": feat}, "gres": {"total": "disk:%d" % disk, "used": "disk:0"}})
print(json.dumps({"sinfo": out}))
P
}
queue() {
  python3 -I - "$@" >"$R/squeue.json" <<'P'
import json, sys, time
a, jobs = sys.argv[1:], []
num = lambda n: {"set": True, "infinite": False, "number": n}
for i, sec, why, cpu, mem, feat in zip(*[iter(a)] * 6):
    jobs.append({"job_id": int(i), "name": "job" + i, "job_state": ["PENDING"], "state_reason": why, "cpus": num(int(cpu)),
                 "memory_per_node": num(int(mem)), "memory_per_cpu": num(0), "features": feat, "tres_per_node": "",
                 "submit_time": num(int(time.time()) - int(sec)), "eligible_time": num(0), "required_nodes": "", "excluded_nodes": ""})
print(json.dumps({"jobs": jobs}))
P
}
machine() {
  if [ "$1" = host-main ]; then
    mkdir -p "$R/proc/pressure"
    awk -v n="$(nproc)" -v p="$2" 'BEGIN{printf "%.2f 1 1 1/1 1\n", n*p/100}' >"$R/proc/loadavg"
    printf 'MemTotal: 1000 kB\nMemAvailable: %d kB\nShmem: 0 kB\n' $((1000 - $3 * 10)) >"$R/proc/meminfo"
    echo "some avg10=$4 avg60=1.00 avg300=1.00 total=1" >"$R/proc/pressure/io"
  else
    printf 'load %s 100\nmem 1000 %d %d\nio %s\nend\n' "$2" $((1000 - $3 * 10)) $((${5:-0} * 10)) "$4" >"$R/host.$1"
  fi
}
new_case() {
  export R=$T/$1
  mkdir -p "$R/state/inbox" "$R/state/out" "$R/state/rules" "$R/door"
  printf 'HOST host-b /opt/mdaai/work/eph\nHOST host-c /opt/mdaai/work/eph\n' >"$R/state/rules/MACHINES.md"
  machine host-main 200 40 80
  machine host-b 90 20 1
  machine host-c 90 20 1
  nodes IDLE IDLE
  queue
}
mark() { printf 'B %s %s\n' $(($(date +%s) - $2)) "$3" >"$R/state/out/bg-$1.qwait"; }
record() {
  python3 - "$@" "$LIVE" >"$R/door/$1-$LIVE" <<'P'
import json, sys, time
k, i, sec, hosts, stuck, pid = sys.argv[1:]
born = open("/proc/%s/stat" % pid).read().rsplit(")", 1)[1].split()[19]
print(json.dumps({"id": i, "pid": int(pid), "born": born, "hosts": json.loads(hosts), "stuck": json.loads(stuck), "at": time.time() - int(sec)}))
P
}
run() { IDLE_ROOT=$R IDLE_PROC=$R/proc IDLE_LOCK=$R/heavy FAIR_STATE=$R/door PATH=$T/path:$PATH python3 -I "$here/idle-wait-alarm" "$@" >>"$R/log" 2>&1; }
box() { cat "$R/state/inbox/inbox.tsv" 2>/dev/null | grep -c -- "$1"; }
total() { tail -n 1 "$R"/state/idle-wait/2*.tsv 2>/dev/null | awk -F'\t' '{print $NF}'; }

new_case idle
machine host-b 17 20 1
mark W1-A 300 'fair-yield:host-main:_disk_wait_68____limit_50_'
run
ok "a waiting job and an idle machine: one line with job, machine, reason" '[ "$(box "WHY:IDLE-WAIT W1-A waits 30. s while host-b idle .processor 17 %.*Refused: fair-yield:host-main: disk wait 68")" = 1 ]'
ok "the feeder's file holds time, job and machine" '[ "$(cut -f2,3 "$R/state/idle-wait/alarm.last")" = "$(printf "W1-A\thost-b")" ] && [ $(($(date +%s) - $(cut -f1 "$R/state/idle-wait/alarm.last"))) -lt 30 ]'
ok "the day starts with one minute" '[ "$(total)" = 1.0 ]'
touch -d '60 seconds ago' "$R/state/idle-wait/beat"
run
ok "the next run adds a minute and tells the inbox nothing new" '[ "$(total)" = 2.0 ] && [ "$(box IDLE-WAIT)" = 1 ]'
mark W1-B 90 'ci-host:host-c:other'
touch -d '60 seconds ago' "$R/state/idle-wait/beat"
run
ok "a second job: its own line, two more minutes" '[ "$(total)" = 4.0 ] && [ "$(box "W1-B waits")" = 1 ]'

new_case busy
mark W1-A 300 'fair-yield:host-main:_disk_wait_68_'
run
ok "every machine busy: no alarm, no minute" '[ "$(box .)" = 0 ] && [ ! -e "$R/state/idle-wait/alarm.last" ] && [ -z "$(total)" ]'
for one in "95 5 1" "5 95 1" "5 5 60"; do
  machine host-b $one
  run
done
ok "one of processor, memory, disk wait is enough to be busy" '[ "$(box .)" = 0 ]'
machine host-c 5 35 1 30
run
ok "files on a RAM disk are no work" '[ "$(box "while host-c idle .processor 5 %, memory 5 %")" = 1 ]'

new_case not_waiting
machine host-b 5 5 1
mark W1-SHORT 40 'fair-yield:host-main:_load_'
mark W1-MAC 900 'mac-slot:mac-ios-slots'
mark W1-LOCK 900 'W1-OTHER'
mark W1-OLD 900 'fair-yield:host-main:_load_'
touch -d '10 minutes ago' "$R/state/out/bg-W1-OLD.qwait"
mark W1-ENDED 900 'fair-yield:host-main:_load_'
echo "E $(date +%s)" >>"$R/state/out/bg-W1-ENDED.qwait"
echo x >"$R/heavy.wait.4194999"
run
ok "short, Mac, card lock, dead and ended waits: no alarm" '[ "$(box .)" = 0 ]'

new_case door
machine host-c 5 5 1
record w CARD01 200 '["host-main"]' '["host-main"]'
run
ok "the door's line without a mark, bound to host-main: said" '[ "$(box "CARD01 waits 20. s while host-c idle.*host-main over its limit; never asked host-c, only host-main")" = 1 ]'
record w CARD01 200 '["host-main"]' '["host-main"]'
mark bg-name 200 'fair-yield:host-main:_load_200'
touch -d '60 seconds ago' "$R/state/idle-wait/beat"
rm "$R/state/idle-wait/told"
run
ok "the same job in both places counts once" '[ "$(total)" = 2.0 ]'
rm "$R/door/"* "$R/state/out/"*
echo "/x/suite.sh" >"$R/heavy.wait.$LIVE"
touch -d '100 seconds ago' "$R/heavy.wait.$LIVE"
run
ok "a wait at heavy-lock" '[ "$(box "/x/suite.sh waits 10. s.*heavy-lock")" = 1 ]'

new_case blind
rm "$R/host.host-b"
mark W1-A 300 'fair-yield:host-main:_load_'
run
run
ok "a machine without an answer is not idle" '[ "$(box .)" = 0 ]'
run
run
ok "after 3 runs one line says it is not known" '[ "$(box "IDLE-WAIT-BLIND host-b")" = 1 ] && [ "$(box .)" = 1 ]'

new_case silent
run
run --watch
ok "a fresh run: the watchdog is quiet" '[ "$(box .)" = 0 ]'
touch -d '170 seconds ago' "$R/state/idle-wait/beat"
run --watch
ok "under 3 minutes: quiet" '[ "$(box .)" = 0 ]'
touch -d '185 seconds ago' "$R/state/idle-wait/beat"
run --watch
run --watch
ok "3 minutes of silence: one line" '[ "$(box "WHY:IDLE-WAIT-SILENT")" = 1 ] && [ "$(box .)" = 1 ]'
new_case never
run --watch
touch -d '185 seconds ago' "$R/state/idle-wait/watch.since"
run --watch
ok "never ran at all: said too" '[ "$(box "WHY:IDLE-WAIT-SILENT")" = 1 ]'

new_case cost
machine host-b 5 5 1
for i in $(seq 3000); do echo "E 1"; done | split -l 1 -a 4 --additional-suffix=.qwait - "$R/state/out/bg-old"
touch -d '2 days ago' "$R"/state/out/*
mark W1-A 300 'fair-yield:host-main:_load_'
TIMEFORMAT='%U %S'
ms=$({ time run; } 2>&1 | awk '{print int(($1+$2)*1000)}')
ok "3000 old marks: under 1 s of work ($ms ms), each machine asked once" '[ "$ms" -lt 1000 ] && [ "$(sort "$R/asked" | tr "\n" " ")" = "host-b host-c " ] && [ "$(box W1-A)" = 1 ]'
ok "no run left a Python error" '! grep -l Traceback "$T"/*/log'

ago() {
  python3 -I - "$R/state/idle-wait/queue.json" "$1" <<'P'
import json, sys
p, d = sys.argv[1], int(sys.argv[2])
def back(v):
    if isinstance(v, dict):
        return {k: (x - d if k in ("since", "told", "beat") and x else back(x)) for k, x in v.items()}
    return v
s = back(json.load(open(p)))
json.dump(s, open(p, "w"))
P
}
day() { tail -n 1 "$R"/state/idle-wait/2*.tsv 2>/dev/null | cut -f6; }

new_case q_idle
machine host-b 5 5 1
queue 11 300 Resources 4 2000 ssd 12 40 Resources 4 2000 ssd 13 900 JobHeldUser 4 2000 ssd 14 900 Dependency 4 2000 ssd
run
ok "queue: one line with job, machine and Slurm's reason" '[ "$(box "WHY:IDLE-WAIT slurm 11 job11 waits 30. s while host-b idle .*Refused: Slurm: Resources")" = 1 ] && [ "$(box .)" = 1 ]'
ok "queue: the day's row has its own column of seconds" '[ "$(day)" = 60 ] && head -n 1 "$R"/state/idle-wait/2*.tsv | grep -q "queue_s_of_the_day.minutes_of_the_day$"'
ok "queue: the feeder is told" '[ "$(cut -f2,3 "$R/state/idle-wait/alarm.last")" = "$(printf "slurm 11 job11\thost-b")" ]'
ago 60
touch -d "60 seconds ago" "$R/state/idle-wait/beat"
run
ok "queue: the next run adds its seconds and says nothing new" '[ "$(day)" = 120 ] && [ "$(box .)" = 1 ]'

new_case q_full
machine host-b 5 5 1
nodes IDLE IDLE 12 16
queue 11 300 Resources 4 2000 ""
run
ok "queue: both machines full: the job rightly waits, no line" '[ "$(box .)" = 0 ] && [ -z "$(day)" ] && grep -q "queue: 1 waiting, 0 s beside an idle machine" "$R/log"'
nodes IDLE IDLE
machine host-b 90 5 1
run
ok "queue: room in Slurm but the machine is busy: no line" '[ "$(box .)" = 0 ]'
machine host-b 5 5 1
queue 11 300 Resources 4 2000 ramdisk
run
ok "queue: the idle machine lacks the feature: no line" '[ "$(box .)" = 0 ]'

new_case q_second
machine host-c 5 5 1
queue 15 300 Resources 4 2000 ramdisk
run
ok "queue: both machines in the same state: the wait beside the second one is seen" '[ "$(box "WHY:IDLE-WAIT slurm 15 job15 .* while host-c idle")" = 1 ] && [ "$(box .)" = 1 ] && [ "$(day)" = 60 ]'

new_case q_unfit
machine host-b 5 5 1
queue 21 1 Resources 20 2000 "" 22 1 BadConstraints 2 2000 gpu
run
run
ok "queue: too big for every machine: UNFIT at once, once, with what is missing" '[ "$(box "WHY:UNFIT slurm 21 job21.*host-b: 20 processors asked, 12 there.*host-c: 20 processors asked, 16 there")" = 1 ]'
ok "queue: a feature nobody has: UNFIT names it" '[ "$(box "WHY:UNFIT slurm 22 job22.*no feature gpu")" = 1 ] && [ "$(box .)" = 2 ]'

new_case q_down
nodes IDLE+DRAIN IDLE
run
ok "queue: down under 2 minutes: quiet" '[ "$(box .)" = 0 ]'
ago 125
run
run
ok "queue: drained for over 2 minutes: one line" '[ "$(box "WHY:QUEUE-NODE host-b is IDLE+DRAIN")" = 1 ] && [ "$(box .)" = 1 ]'
ago 3600
run
ok "queue: again after an hour" '[ "$(box "WHY:QUEUE-NODE host-b is")" = 2 ]'
nodes IDLE IDLE
run
run
ok "queue: one line when it is over" '[ "$(box "WHY:QUEUE-NODE-OVER host-b")" = 1 ] && [ "$(box .)" = 3 ]'

new_case q_both_down
nodes DOWN DOWN
run
ago 125
run
ok "queue: two machines down together: one line each" '[ "$(box "WHY:QUEUE-NODE host-b is DOWN")" = 1 ] && [ "$(box "WHY:QUEUE-NODE host-c is DOWN")" = 1 ] && [ "$(box .)" = 2 ]'

new_case q_no_tool
nodes DOWN IDLE
python3 -I - "$R/sinfo.json" <<'P'
import copy, json, sys
d = json.load(open(sys.argv[1]))
n = copy.deepcopy(d["sinfo"][1])
n["nodes"]["nodes"], n["node"]["state"] = ["no-tool"], ["DOWN"]
n["features"]["active"] = "ssd,ramdisk,node26"
d["sinfo"].append(n)
json.dump(d, open(sys.argv[1], "w"))
P
run
ago 125
run
ok "queue: no-tool down gives no line, a machine down beside it does" '[ "$(box "WHY:QUEUE-NODE host-b is DOWN")" = 1 ] && [ "$(box no-tool)" = 0 ] && [ "$(box .)" = 1 ]'
queue 23 300 BadConstraints 2 2000 node26
run
run
ok "queue: a tool that only no-tool names: UNFIT once, with the tool and the real machines" '[ "$(box "WHY:UNFIT slurm 23 job23 can run on no machine: host-b: .*no feature node26; host-c: .*no feature node26")" = 1 ] && [ "$(box no-tool)" = 0 ] && [ "$(box .)" = 2 ]'

new_case q_ctl
rm "$R/sinfo.json"
run
ok "queue: the controller silent once: quiet" '[ "$(box .)" = 0 ] && grep -q "queue: no answer" "$R/log"'
run
run
ok "queue: twice in a row: one line" '[ "$(box "WHY:QUEUE-CONTROLLER ")" = 1 ] && [ "$(box .)" = 1 ]'
ago 3600
run
ok "queue: the controller line again after an hour" '[ "$(box "WHY:QUEUE-CONTROLLER ")" = 2 ]'
nodes IDLE IDLE
run
run
ok "queue: one line when the controller is back" '[ "$(box "WHY:QUEUE-CONTROLLER-OVER")" = 1 ] && [ "$(box .)" = 3 ]'

new_case q_blind
rm "$R/squeue.json"
mark W1-A 300 "fair-yield:host-main:_load_"
machine host-b 5 5 1
run
ok "queue: no answer is not counted as 0 seconds" '[ "$(day)" = - ]'

new_case q_off
machine host-b 5 5 1
queue 11 300 Resources 4 2000 ssd
mark W1-A 300 "fair-yield:host-main:_load_"
echo "alarm 0" >"$R/state/rules/QUEUE-SWITCH"
run
ok "queue switched off: the old checks go on, the queue is not read" '[ "$(box "W1-A waits")" = 1 ] && [ "$(box "slurm 11")" = 0 ] && [ "$(day)" = - ]'
echo "place 0" >"$R/state/rules/QUEUE-SWITCH"
run
ok "queue: no alarm line in the switch = on" '[ "$(box "slurm 11")" = 1 ]'

new_case q_twice
machine host-b 5 5 1
queue 11 300 Resources 4 2000 ssd
printf '#!/bin/sh\nsleep 1\ncat "$R/squeue.json"\n' >"$T/path/squeue"
run &
one=$!
run
wait $one
ok "two runs at once write one row" '[ "$(cat "$R"/state/idle-wait/2*.tsv | grep -c "slurm 11")" = 1 ] && [ "$(box .)" = 1 ]'

echo "test-idle-wait: $fails failed"
[ "$fails" = 0 ]
