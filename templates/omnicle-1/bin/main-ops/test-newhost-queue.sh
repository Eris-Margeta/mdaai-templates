#!/usr/bin/env bash
# test-newhost-queue.sh
set -u
R=$(cd "$(dirname "$0")/../.." && pwd -P)
T=$(mktemp -d "${TMPDIR:-/tmp}/newhost-queue.XXXXXX") && trap 'rm -rf -- "${T:?}"' EXIT
bad=0
ck() {
  local w=$1
  shift
  if "$@"; then echo "ok   $w"; else
    echo "FAIL $w"
    sed 's/^/     /' "$T/out" | tail -n 8
    bad=1
  fi
}
has() { grep -qE -- "$1" "$T/out"; }
not() { ! "$@"; }
H=$T/hq made=$T/hq/state/slurm/conf
mkdir -p "$H/ops" "$H/bin/main-ops" "$H/state/rules" "$H/state/fleet" "$T/bin" "$T/ssh" "$T/st/etc" "$T/run"
cp -r "$R/setup" "$R/setup.example.toml" "$H/" && cp -r "$R/ops/slurm" "$R/ops/newhost" "$H/ops/" && rm -f "$H/ops/newhost/settings.toml" &&
  cp -r "$R/bin/main-ops/machines-ready" "$R/bin/main-ops/lib" "$H/bin/main-ops/" &&
  cp "$R"/state/rules/{QUEUE-SWITCH,MACHINE-TOOLS.tsv,MACHINES.md,CI-CAPACITY} "$H/state/rules/" && cp "$R/state/fleet/REGISTRY.md" "$H/state/fleet/" || exit 1
echo key >"$T/ssh/id" && echo 'ssh-ed25519 AAAA test' >"$T/ssh/id.pub" && : >"$T/ssh/config"
sed -E "s|^key .*|key = \"$T/ssh/id\"|; s|^secrets .*|secrets = \"$T/secrets\"|" "$R/ops/newhost/settings.example.toml" >"$T/settings.toml"
export ADD_ROOT=$H ADD_SSH_DIR=$T/ssh ADD_SETTINGS=$T/settings.toml ADD_NO_SYNC=1 ADD_WAIT=0 ADD_READY=$T/bin/ready ADD_RUN=$T/run ST=$T/st

cat >"$T/bin/ssh" <<'F'
#!/bin/bash
while :; do case $1 in -o | -i) shift 2 ;; -*) shift ;; *) break ;; esac; done
to=$1
shift
c=$*
echo "ssh $to ${c:0:60}" >>"$ST/calls"
s=$(tr -d '\0')
case $c in
*"bash -s"*)
  part=$(sed -n 's/^# part \([a-z0-9]*\) plan=.*/\1/p' <<<"$s")
  case "$part $s" in
  " "*'echo END=1'*)
    printf '%s\n' CPU=Made-up THREADS=32 MEM_MB=128700 VIRT=svm PVE=9.3.1 POOL=local-lvm POOL_GB=343 \
      'DISK=nvme0n1 500 nvme system' GW=192.0.2.1 DNS=192.0.2.1 END=1 ;;
  " "*'xargs -P 4'*) echo 1000 ;;
  " "*) ;;
  *) echo "ok    $part" && echo "end   $part" ;;
  esac ;;
*boot_id*) cat "$ST/boot" 2>/dev/null || echo b0 ;;
*"systemctl reboot"*) echo "b$RANDOM$RANDOM" >"$ST/boot" ;;
"cat /etc/"*"/proof"*) cat "$ST/proof" 2>/dev/null ;;
*"/proof.new"*) sed "s/^echo '\([^']*\)'.*/\1/" <<<"$c" >"$ST/proof" ;;
*nproc*) echo "${VMSIZE:-30 125000}" ;;
esac
exit 0
F
cat >"$T/bin/sudo" <<'F'
#!/bin/bash
while :; do case $1 in -n) shift ;; -u) shift 2 ;; *) break ;; esac; done
case $1 in
scontrol) exec "$@" ;;
bash)
  case $3 in *"tar -C /etc/slurm"*) tar -C "$ST/etc" -xf - ;; esac
  echo "here ${3:0:60}" >>"$ST/calls" ;;
esac
F
cat >"$T/bin/scontrol" <<'F'
#!/bin/bash
case "$*" in
*"show job"*) echo "JobId=42 JobState=COMPLETED x" ;;
*"show node"*) grep -q "^NodeName=${!#} " "$ST/etc/slurm.conf" 2>/dev/null && echo "NodeName=${!#} State=$(cat "$ST/state" 2>/dev/null || echo IDLE) x" ;;
*state=drain*) echo IDLE+DRAIN >"$ST/state" ;;
*state=resume*) echo IDLE >"$ST/state" ;;
esac
F
printf '#!/bin/bash\nexit 0\n' | tee "$T/bin/squeue" "$T/bin/ssh-keygen" >"$T/bin/ready"
printf '#!/bin/bash\necho 42\n' >"$T/bin/sbatch"
printf '#!/bin/bash\nexit 1\n' >"$T/bin/ping"
chmod +x "$T/bin"/*
PATH=$T/bin:$PATH
run() { "$@" >"$T/out" 2>&1 </dev/null; }
add() { run bash "$H/ops/newhost/add-machine" "$@"; }
places() { run python3 -I "$H/ops/newhost/places" "$@"; }
knows() { [[ " $(cat "$made/machines") " == *" $1 "* ]]; }

add box1 --at 192.0.2.9
ck "no setup.toml: refused at once" test $? = 2
ck "  it says what is missing, and nothing was sent" has 'cannot take box1 yet.*there is no setup.toml'
ck "  no machine was asked" not test -e "$T/st/calls"
cp "$R/setup.example.toml" "$H/setup.toml"
add box1 --at 192.0.2.9
ck "no address in [queue]: refused at once" test $? = 2
ck "  by name" has 'queue\.address is needed'
sed 's/^controller = .*/controller = "desk"/' "$T/settings.toml" >"$T/other.toml"
ADD_SETTINGS=$T/other.toml places ready box1
ck "another name for the controller: refused by name" has 'newhost.controller must be "host-main"'

python3 - "$H/setup.toml" <<'P'
import re, sys
s = open(sys.argv[1]).read()
s = re.sub(r'(?m)(^\[queue\]\n(?:.*\n)*?)address = ""', r'\1address = "192.0.2.10"', s, count=1)
s = s.replace("\n[tools]\n", '''
# my big one: keep this line
[[queue.machines]]
name = "host-b"            # behind the door
address = "192.0.2.12"
hostname = "shelf"
cpus = 16
memory_mb = 64000

# about the tools
[tools]
''', 1)
open(sys.argv[1], "w").write(s)
P
cp "$H/setup.toml" "$T/before"
run python3 "$H/setup/mdaai-setup" apply queue
ck "the queue of the installation is there" knows host-b

add box1 --at 192.0.2.9
ck "add-machine goes to its end" test $? = 0
ck "  it says so" has 'box1 is added'
cp "$H/setup.toml" "$T/with"
ck "  its block is in setup.toml with the sizes of the machine" python3 -I - "$H/setup.toml" <<'P'
import sys, tomllib
m = tomllib.load(open(sys.argv[1], "rb"))["queue"]["machines"]
want = {"name": "box1", "address": "192.0.2.40", "cpus": 30, "threads_per_core": 1, "memory_mb": 125000}
want |= {"keep_cores": 7, "keep_mb": 31250, "disk_jobs": 4, "kind": "ssd"}
sys.exit([x["name"] for x in m] != ["host-b", "box1"] or m[1] != want)
P
ck "  slurm-setup knows it" knows box1
ck "  and the machine that was there" knows host-b
ck "  it is a node, in the partition, in the hosts" test "$(grep -cE '^NodeName=box1 |^PartitionName=.*,box1,' "$made/slurm.conf") $(grep -c ' box1$' "$made/hosts")" = '2 1'
ck "  the controller got the new list" cmp -s "$made/slurm.conf" "$T/st/etc/slurm.conf"
ck "  the machine and the others were asked by their names" test "$(grep -oE '^ssh (box1|host-b) sudo' "$T/st/calls" | sort -u | wc -l)" = 2
places check
ck "  it stands in every place" has '^ok   box1 stands in all'
add box1 --at 192.0.2.9
ck "a second run changes nothing" cmp -s "$T/with" "$H/setup.toml"

add box1 --remove --gone
ck "--remove goes to its end" test $? = 0
ck "  setup.toml is as before, byte for byte" cmp -s "$T/before" "$H/setup.toml"
ck "  slurm-setup does not know it any more" not knows box1
ck "  it is in no file of the queue" not grep -rq box1 "$made"
ck "  the controller got the new list" cmp -s "$made/slurm.conf" "$T/st/etc/slurm.conf"

cp "$T/with" "$H/setup.toml"
places where box1
ck "broken off after setup.toml: it is found" has 'queue +\[\[queue.machines\]\] .*name=box1'
places remove box1
ck "  and taken out" cmp -s "$T/before" "$H/setup.toml"

places remove host-b --only queue
ck "a block by hand goes, the text around it stays" test "$(diff "$T/before" "$H/setup.toml" | grep -c '^[<>]')" = 6
ck "  the words above and below too" test "$(grep -cE '^# (my big one|about the tools)' "$H/setup.toml")" = 2
ck "the last machine is out: the list for the controller has none" test "$(cat "$made/machines")" = host-main
ck "  and slurm-setup still sends it" run "$H/ops/slurm/slurm-setup" config host-main
ck "  without a machine in it" test "$(grep -c '^NodeName=' "$T/st/etc/slurm.conf")" = 1

printf '[queue]\naddress = "192.0.2.10"\nmachines = [{name = "host-b", address = "192.0.2.12", cpus = 4, memory_mb = 8000}]\n' | tee "$H/setup.toml" >"$T/inline"
places ready box1
ck "machines in one line: refused before anything is installed, with the cure" has 'write each as a \[\[queue.machines\]\] block'
ck "  the file is untouched" cmp -s "$T/inline" "$H/setup.toml"
[ $bad = 0 ] && echo "PASS newhost queue"
exit $bad
