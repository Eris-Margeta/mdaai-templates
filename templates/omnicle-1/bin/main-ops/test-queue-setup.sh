#!/usr/bin/env bash
# test-queue-setup.sh: tests that setup/mdaai-setup apply queue makes the files of the queue from setup.toml.
# Run by hand after a change; needs no Slurm.
set -u
R=$(cd "$(dirname "$0")/../.." && pwd -P)
T=$(mktemp -d "${TMPDIR:-/tmp}/queue-setup.XXXXXX") && trap 'rm -rf -- "${T:?}"' EXIT
bad=0
ck() {
  local w=$1
  shift
  if "$@"; then echo "ok   $w"; else
    echo "FAIL $w"
    bad=1
  fi
}
has() { grep -qF -- "$1" "$T/out"; }
not() { ! "$@"; }
mkdir -p "$T/hq/ops" "$T/hq/bin/main-ops" "$T/hq/state/rules" && cp -r "$R/setup" "$R/setup.example.toml" "$T/hq/" && cp -r "$R/ops/slurm" "$T/hq/ops/" &&
  cp -r "$R/bin/main-ops/machines-ready" "$R/bin/main-ops/lib" "$T/hq/bin/main-ops/" && cp "$R"/state/rules/{QUEUE-SWITCH,MACHINE-TOOLS.tsv} "$T/hq/state/rules/" || exit 1
made=$T/hq/state/slurm/conf
apply() {
  printf '%s\n' "$1" >"$T/hq/setup.toml"
  python3 "$T/hq/setup/mdaai-setup" apply queue >"$T/out" 2>&1
}
one='[[queue.machines]]
name = "host-main"
cpus = 4
memory_mb = 4000'
two='[queue]
address = "192.0.2.1"
hostname = "desk"
tools = ["node26"]
'$one'
keep_cores = 1
keep_mb = 1000
[[queue.machines]]
name = "host-b"
address = "192.0.2.2"
hostname = "shelf"
cpus = 16
threads_per_core = 2
memory_mb = 64000
disk_jobs = 4
kind = "ramdisk"'
apply '' && ck "no machine: off, nothing written" not test -e "$made"
"$T/hq/ops/slurm/slurm-setup" status >"$T/out" 2>&1
ck "slurm-setup without machines says what to fill in" has "Fill in [queue] in setup.toml"
apply "$one"
ck "one machine: rc 0" test $? = 0
ck "one machine: nothing answers for no-tool" grep -q '^NodeName=no-tool NodeAddr=127\.0\.0\.2 ' "$made/slurm.conf"
ck "one machine: works without an address" grep -q '^SlurmctldHost=.*(127\.0\.0\.1)$' "$made/slurm.conf"
apply "$two"
ck "two machines: rc 0" test $? = 0
ck "two machines: controller" grep -qx 'SlurmctldHost=desk(192\.0\.2\.1)' "$made/slurm.conf"
ck "two machines: room that stays free" grep -q '^NodeName=host-main NodeHostname=desk .* CPUs=4 .* CoreSpecCount=1 RealMemory=4000 MemSpecLimit=1000 ' "$made/slurm.conf"
ck "two machines: threads and kind" grep -q '^NodeName=host-b NodeHostname=shelf NodeAddr=192\.0\.2\.2 CPUs=16 .*CoresPerSocket=8 ThreadsPerCore=2 .*Gres=disk:4 Feature=ramdisk ' "$made/slurm.conf"
ck "a tool that no machine has can be asked for" grep -q '^NodeName=no-tool .*Feature=ssd,ramdisk,hdd,node26 State=DOWN' "$made/slurm.conf"
ck "the list of machines" test "$(cat "$made/machines")" = "host-main host-b"
ck "no mark is left" not grep -q '^@' "$made/slurm.conf"
python3 -I "$T/hq/bin/main-ops/machines-ready" --slurm-conf "$made/slurm.conf" >"$T/conf" 2>"$T/out"
ck "slurm.conf passes the check of the tools" cmp -s "$T/conf" "$made/slurm.conf"
apply "$two" && ck "a second run changes nothing" has "queue: OK"
refuse() {
  apply "${two/"$2"/"$3"}"
  ck "refused: $1" test $? = 1
  ck "refused: $1, by name" has "$4"
}
refuse "no address of the main machine" 'address = "192.0.2.1"' '' "queue.address is needed"
refuse "nothing left for jobs" 'keep_mb = 1000' 'keep_mb = 4000' "host-main: keep_cores or keep_mb leaves nothing"
refuse "a kind nobody knows" 'kind = "ramdisk"' 'kind = "fast"' "host-b: kind must be one of"
refuse "a name twice" 'name = "host-b"' 'name = "host-main"' "'host-main': the name is missing, taken"
refuse "a missing size" 'cpus = 16' 'cpus = 0' "host-b: cpus and memory_mb are needed"
[ $bad = 0 ] && echo "PASS queue setup"
exit $bad
