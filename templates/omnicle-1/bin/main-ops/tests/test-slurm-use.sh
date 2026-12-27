#!/usr/bin/env bash
# test-slurm-use.sh
set -uo pipefail
root=$(cd "$(dirname "$0")/../../.." && pwd)
S=$root/ops/slurm
T=$(mktemp -d "${TMPDIR:-/tmp}/slurm-use.XXXXXX")
trap 'rm -rf "$T"' EXIT
red=0
is() { if [ "$2" = "$3" ]; then echo "PASS $1"; else
  echo "FAIL $1: got '$2', want '$3'"
  red=1
fi; }
mkdir -p "$T/bin" "$T/q" "$T/g"
cp "$S/slurm-run" "$T/q/"
cp "$S/slurm-size" "$S/slurm.conf" "$T/q/" 2>/dev/null
cat >"$T/q/srun-lan" <<'S'
#!/bin/sh
echo "$*" >>"$T/srun.args"
exit ${STUB_RC:-0}
S
cat >"$T/bin/squeue" <<'S'
#!/bin/sh
echo "7 ${STUB_STATE:-COMPLETED} host-b"
S
cat >"$T/bin/scontrol" <<'S'
#!/bin/sh
echo "$*" >>"$T/scontrol.args"
[ -n "${STUB_BROKEN:-}" ] && exit 1
[ "$1" = show ] || exit 0
echo "JobId=7 Comment=${STUB_COMMENT-use:734003200:0:8000000} "
echo "   SubmitTime=2026-01-26T10:00:00 StartTime=2026-01-26T10:00:03 EndTime=2026-01-26T10:00:13"
echo "   ExitCode=0:0 NumCPUs=2"
S
chmod +x "$T/q/srun-lan" "$T/bin/"*
export T PATH="$T/bin:$PATH" SLURM_USE_FILE="$T/state/use.tsv" SLURM_RUN_CONF="$T/conf" QUEUE_SIZES=0
echo 'TaskEpilog=/etc/slurm/job-epilog' >"$T/conf"
run() { bash "$T/q/slurm-run" "$@" 2>"$T/err"; }
last() { tail -n1 "$SLURM_USE_FILE" 2>/dev/null | cut -f"$1" | tr '\t' ' '; }

printf '734003200\n' >"$T/g/memory.peak"
printf 'oom 1\noom_kill 2\n' >"$T/g/memory.events"
printf 'usage_usec 8000000\n' >"$T/g/cpu.stat"
: >"$T/scontrol.args"
JOB_CGROUP=$T/g SLURM_JOB_ID=7 sh "$S/job-epilog"
rc=$?
is "epilog rc" $rc 0
is "epilog writes the numbers on the job" "$(cat "$T/scontrol.args")" "update jobid=7 comment=use:734003200:2:8000000"
: >"$T/scontrol.args"
JOB_CGROUP=$T/nothing SLURM_JOB_ID=7 sh "$S/job-epilog"
is "no group: missing, not 0" "$(cat "$T/scontrol.args")" "update jobid=7 comment=use:-:-:-"
STUB_BROKEN=1 JOB_CGROUP=$T/g SLURM_JOB_ID=7 sh "$S/job-epilog"
is "queue not reachable: epilog rc 0" $? 0

run -k web -c 2 -m 1500 -n a -- true
is "good run rc" $? 0
is "good run line" "$(last 3-12)" "web host-b 1500 700 2 0.8 3 10 ok 0"
STUB_COMMENT='(null)' run -k web -- true
is "no numbers: written as missing" "$(last 6),$(last 8)" "-,-"
STUB_RC=1 STUB_STATE=OUT_OF_MEMORY run -k web -m 900 -- true
is "memory rc" $? 137
is "memory marked" "$(last 5),$(last 11-12)" "900,memory 137"
STUB_RC=7 STUB_STATE=FAILED run -- false
is "red command rc" $? 7
is "red command line, no class" "$(last 3),$(last 11-12)" "-,failed 7"
STUB_BROKEN=1 run -k web -- true
is "broken scontrol leaves rc 0" $? 0
STUB_BROKEN=1 STUB_RC=7 STUB_STATE=FAILED run -k web -- false
is "broken scontrol leaves rc 7" $? 7
SLURM_USE_FILE=/proc/nope/use.tsv run -- true
is "file not writable leaves rc 0" $? 0
n=$(wc -l <"$SLURM_USE_FILE")
: >"$T/scontrol.args"
: >"$T/conf"
run -k web -- true
is "no epilog line in slurm.conf: nothing written" "$(wc -l <"$SLURM_USE_FILE"),$(wc -c <"$T/scontrol.args")" "$n,0"
echo 'TaskEpilog=/etc/slurm/job-epilog' >"$T/conf"

now=$(date +%s)
{
  printf '%s\told\n' $((now - 15 * 86400))
  printf '%s\tkept\n' $((now - 13 * 86400))
} >"$SLURM_USE_FILE"
run -- true
is "older than 14 days goes, the rest stays" "$(cut -f2 "$SLURM_USE_FILE" | sed 's/\..*//' | tr '\n' ' ')" "kept run "
{ printf '%s\told\n' $((now - 15 * 86400)); } >"$SLURM_USE_FILE"
for i in $(seq 30); do run -n "p$i" -- true & done
wait
is "30 jobs end together, no line lost" "$(wc -l <"$SLURM_USE_FILE")" 30

line() { printf '%s\tj\t%s\thost-b\t%s\t%s\t1\t1\t0\t1\t%s\t0\n' "$now" "$1" "$2" "$3" "$4" >>"$SLURM_USE_FILE"; }
size() { bash "$S/slurm-size" "$@"; }
: >"$SLURM_USE_FILE"
line k 2000 700 ok
line k 2000 600 ok
line k 2000 - ok
line k 2000 9999 failed
line other 2000 5000 ok
is "fewer than 3 good runs: the caller's number" "$(size k 4000)" 4000
line k 2000 650 ok
is "largest of the good runs plus 15 percent" "$(size k 4000)" 805
line k 1000 1000 memory
is "ended for memory counts as 1.5 times asked" "$(size k 4000)" 1500
for i in $(seq 20); do line k 2000 100 ok; done
is "only the last 20" "$(size k 4000)" 115
line big 80000 0 memory
line big 80000 0 memory
line big 80000 0 memory
mkdir -p "$T/m/ops/slurm" "$T/m/state/slurm/conf" && cp "$S/slurm-size" "$T/m/ops/slurm/"
echo 'NodeName=a RealMemory=112500 MemSpecLimit=28125' >"$T/m/state/slurm/conf/slurm.conf"
is "never more than the biggest machine has" "$(bash "$T/m/ops/slurm/slurm-size" big 4000)" 84375
is "no file: the caller's number" "$(SLURM_USE_FILE=$T/none size k 4000)" 4000

asked() {
  : >"$T/srun.args"
  SLURM_RUN_CONF=/dev/null run "$@" -- true
  grep -o -- '--mem=[^ ]*' "$T/srun.args"
}
is "sizes 0: the caller's number" "$(asked -k k -m auto:4000)" "--mem=4000M"
is "sizes 1: from the file" "$(QUEUE_SIZES=1 asked -k k -m auto:4000)" "--mem=115M"
is "auto without a number, sizes 0" "$(asked -k k -m auto)" "--mem=1000M"

is "slurm.conf has the line" "$(grep -c '^TaskEpilog=/etc/slurm/job-epilog$' "$S/slurm.conf")" 1
is "slurm-setup sends and marks it executable" "$(grep -o job-epilog "$S/slurm-setup" | wc -l)" 3
is "the switch is off" "$(awk '$1 == "sizes" {print $2}' "$root/state/rules/QUEUE-SWITCH")" 0
exit $red
