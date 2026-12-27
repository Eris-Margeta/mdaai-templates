#!/bin/bash
# test-scratch-dir.sh
set -uo pipefail
B=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
SD=$B/scratch-dir
T=$(mktemp -d "${TMPDIR:-/opt/mdaai/work/tmp}/scratch-dir-test.XXXXXX") || exit 1
export SCRATCH_DIR_ROOT=/dev/shm/mdaai-scratch-test.$$ SCRATCH_DIR_DISK=$T/disk SCRATCH_DIR_MEMINFO=$T/meminfo
unset SCRATCH_DIR_OFF SCRATCH_DIR_CAP_GB SCRATCH_DIR_MIN_FREE_GB
R=$SCRATCH_DIR_ROOT
mkdir -p "$T/disk"
[ "$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2{print int($4/1048576)}')" -ge 4 ] 2>/dev/null &&
  ! findmnt -no OPTIONS /dev/shm | grep -qw noexec || {
  rm -rf -- "$T"
  echo "SKIP needs the memory folder /dev/shm with 4 GB free and without noexec: every case is about folders of 1 to 3 GB in it"
  exit 77
}
pass=0 fail=0
trap '"$SD" --sweep >/dev/null 2>&1; rm -rf -- "$R" "$T"' EXIT
ok() { pass=$((pass + 1)); }
no() {
  fail=$((fail + 1))
  echo "FAIL: $*"
}
t() {
  local n=$1
  shift
  if "$@"; then ok; else no "$n"; fi
}
mem() { echo "MemAvailable: $(($1 * 1048576)) kB" >"$T/meminfo"; }
left() { find "$R" -mindepth 1 -maxdepth 1 ! -name '.*' 2>/dev/null | wc -l; }
in_mem() { [[ $1 == "$R"/* && -d $1 ]]; }
on_disk() { [[ $1 == "$T"/disk/* && -d $1 ]]; }
starts() { [[ $1 == "$2"* ]]; }
job() {
  local o=$1
  shift
  bash -c 'd=$("$0" "${@:2}"); echo "$d" >"$1.n"; mv "$1.n" "$1"; exec sleep 300' "$SD" "$o" "$@" 2>/dev/null &
  J=$!
  for _ in $(seq 400); do
    [ -s "$o" ] && break
    sleep 0.05
  done
  D=$(cat "$o" 2>/dev/null)
}
end_job() {
  kill -9 "$1" 2>/dev/null
  wait "$1" 2>/dev/null
}

mem 76
d=$("$SD" A 2)
t "76 GB free: in memory" in_mem "$d"
echo x >"$d/f"
"$SD" --sweep >/dev/null
t "owner alive (called through a subshell): the cleaner keeps it" test -f "$d/f"
mkdir "$d/ro" && touch "$d/ro/f" && chmod 500 "$d/ro"
"$SD" --rm "$d"
t "--rm removes, read-only folders too" test ! -e "$d"

mem 26
d=$("$SD" A 2 2>"$T/err")
t "less than 25 GB would stay: rc 0" test $? = 0
t "less than 25 GB would stay: disk folder" on_disk "$d"
t "says why" grep -q "memory short" "$T/err"
"$SD" --rm "$d"
t "--rm removes the disk folder" test ! -e "$d"
"$SD" A 2 --mem-only >"$T/out" 2>/dev/null
t "--mem-only without memory: rc 75, no folder" test "$?:$(cat "$T/out")" = 75:
rm "$T/meminfo"
d=$("$SD" A 2 2>/dev/null)
t "unreadable memory figure: disk" on_disk "$d"
mem 76
d=$(SCRATCH_DIR_OFF=1 "$SD" A 2 2>/dev/null)
t "switched off: disk" on_disk "$d"
d=$(SCRATCH_DIR_ROOT=/proc/nope "$SD" A 2 2>/dev/null)
t "no memory folder possible: disk" on_disk "$d"
ln -s "$T" "$R.ln"
d=$(SCRATCH_DIR_ROOT=$R.ln "$SD" A 2 2>/dev/null)
rm "$R.ln"
t "root is a link: disk" on_disk "$d"

mem 200
job "$T/j1" J1 3
j1=$J d1=$D
t "first job 3 GB: memory" in_mem "$d1"
d=$(SCRATCH_DIR_CAP_GB=4 "$SD" A 2 2>"$T/err")
t "3 + 2 over a cap of 4 GB: disk" on_disk "$d"
t "cap is named" grep -q "cap:" "$T/err"
mem 30
d=$("$SD" A 3 2>/dev/null)
t "reserved but unused memory counts (30 - 3 - 3 < 25): disk" on_disk "$d"
mkdir -p "$d1/ro/x" && chmod 500 "$d1/ro"
"$SD" --sweep >/dev/null
t "running job kept" test -d "$d1"
end_job "$j1"
"$SD" --sweep >/dev/null
t "killed job: folder gone after the cleaner" test "$(left):$(ls -A "$R/.jobs")" = 0:

job "$T/j2" J2 1
j2=$J d2=$D
(cd "$d2" && exec sleep 300) &
s=$!
for _ in $(seq 400); do
  [ "$(readlink /proc/$s/cwd)" = "$d2" ] && break
  sleep 0.05
done
end_job "$j2"
"$SD" --sweep >/dev/null
t "a process still works in it: kept" test -d "$d2"
end_job $s
"$SD" --sweep >/dev/null
t "then removed" test ! -e "$d2"
job "$T/j3" J3 1
j3=$J d3=$D
end_job "$j3"
d=$("$SD" A 1)
t "a create cleans dead jobs first" test ! -e "$d3"
"$SD" --rm "$d"

mkdir "$R/alien" "$T/disk/alien"
for x in "$R/alien" "$T/disk/alien" "$T" "$R/.jobs"; do "$SD" --rm "$x" 2>/dev/null && no "--rm took $x" || ok; done
"$SD" --sweep >/dev/null
t "folders it did not make stay" test -d "$R/alien" -a -d "$T/disk/alien" -a -d "$R/.jobs"
rmdir "$R/alien"
for bad in "../x 1" "A 0" "A -1" "A x" ""; do
  "$SD" $bad >/dev/null 2>&1 && no "accepted bad arguments: $bad" || ok
done

mem 76
cat >"$T/cg.py" <<'P'
import importlib.util, os, subprocess, sys
from pathlib import Path
b, t, mode = sys.argv[1], Path(sys.argv[2]), sys.argv[3]
sys.path.insert(0, b)
s = importlib.util.spec_from_file_location("cardgate", b + "/cardgate.py")
m = importlib.util.module_from_spec(s)
s.loader.exec_module(m)
r = t / ("repo-" + mode)
if not r.exists():
    r.mkdir()
    g = lambda *a: subprocess.run(["git", "-C", str(r), "-c", "user.name=t", "-c", "user.email=t@t", *a], check=True, capture_output=True)
    g("init", "-q", "-b", "main")
    (r / "big").write_bytes(b"0123456789" * (20000 if mode == "small" else 15000000))
    if mode == "zig":
        (r / "build.zig").write_text("x")
    if mode == "shopapp":
        (r / "apps/server").mkdir(parents=True)
        (r / "apps/server/x").write_text("x")
    g("add", "-A")
    g("commit", "-qm", "x")
tmp, wt, _s, _l = m.mk_wt(r, "HEAD", None)
rc, out = m.sh('echo "$TMPDIR"', wt, str(t / "cg.log"))
print(wt, out.strip(), flush=True)
if mode == "kill":
    os.kill(os.getpid(), 9)
m.rm_wt(r, tmp)
print("left", os.path.lexists(tmp))
P
cg() {
  WT='' TD=''
  TMPDIR=$T/disk python3 -I "$T/cg.py" "$B" "$T" "$1" 2>"$T/cg.err" >"$T/cg.out"
  read -r WT TD <"$T/cg.out" || cat "$T/cg.err"
}
cg big
t "cardgate: 150 MB tree in memory ($WT)" starts "$WT" "$R/"
t "cardgate: its checks get scratch in memory ($TD)" starts "$TD" "$R/"
t "cardgate: removed at the end" test "$(tail -1 "$T/cg.out"):$(left)" = "left False:0"
for k in small zig shopapp; do
  cg $k
  t "cardgate: $k tree stays on disk ($WT)" starts "$WT" "$T/disk/cardgate-"
  t "cardgate: $k scratch unchanged" test "$TD" = "$T/disk"
done
mem 20
cg big
mem 76
t "cardgate: memory short: disk ($WT)" starts "$WT" "$T/disk/cardgate-"
cg kill
t "cardgate killed: folder is there" test "$(left)" = 1
"$SD" --sweep >/dev/null
t "cardgate killed: gone after the cleaner" test "$(left)" = 0
t "cardgate killed: git forgot the worktree" test "$(git -C "$T/repo-kill" worktree list | wc -l)" = 1

W=${SHOPAPP_PG_WRAP:-/opt/mdaai/data/ci-local/_cache/pg18/wrap}
if [ -x "$W/initdb" ]; then
  export PGTEST_LOCAL=1
  q='"$0"/psql -Atc "show data_directory" "$DATABASE_URL"'
  d=$("$B/shopapp-pgtest" -- bash -c "$q" "$W" 2>"$T/pg.err")
  t "pgtest: database in memory ($d)" starts "$d" "$R/"
  t "pgtest: nothing left" test "$(left)" = 0
  "$B/shopapp-pgtest" -- bash -c 'exit 7' 2>/dev/null
  t "pgtest: exit code of the command" test $? = 7
  d=$(SCRATCH_DIR_OFF=1 "$B/shopapp-pgtest" -- bash -c "$q" "$W" 2>/dev/null)
  t "pgtest: no memory: /opt/mdaai/work/tmp as before ($d)" starts "$d" /opt/mdaai/work/tmp/pgtest-
  x=$("$SD" PGX 1)
  d=$("$B/shopapp-pgtest" --scratch "$x" -- bash -c "$q" "$W" 2>/dev/null)
  t "pgtest: --scratch takes a folder of the helper ($d)" test "$d" = "$x/pg/data"
  "$SD" --rm "$x"
  "$B/shopapp-pgtest" --scratch "/etc/x" -- true 2>/dev/null
  t "pgtest: --scratch elsewhere refused" test $? = 64
  "$B/shopapp-pgtest" -- bash -c 'echo $$ >"$0.n"; mv "$0.n" "$0"; exec sleep 300' "$T/up" 2>/dev/null &
  p=$!
  for _ in $(seq 600); do
    [ -s "$T/up" ] && break
    sleep 0.05
  done
  c=$(cat "$T/up")
  pm=$(head -qn1 "$R"/*/pg/data/postmaster.pid 2>/dev/null)
  end_job $p
  t "pgtest killed: its Postgres still runs (${pm:-none})" test -n "$pm" -a -d "/proc/${pm:-none}"
  "$SD" --sweep >/dev/null
  t "pgtest killed: folder gone after the cleaner" test "$(left)" = 0
  t "pgtest killed: its Postgres stopped" test -n "$pm" -a ! -d "/proc/${pm:-self}"
  [ -n "$c" ] && kill "$c" 2>/dev/null
else
  echo "SKIP pgtest: no Postgres in $W"
fi

mkdir -p "$T/repos/MDAAI-HQ/sub" "$T/repos/shopapp" "$T/plain" "$T/disk2"
g() { git -c user.name=t -c user.email=t@t -c init.defaultBranch=main "$@"; }
for r in MDAAI-HQ shopapp; do
  g -C "$T/repos/$r" init -q
  echo x >"$T/repos/$r/f"
  g -C "$T/repos/$r" add f
  g -C "$T/repos/$r" commit -qm init
done
g -C "$T/repos/MDAAI-HQ" worktree add -q -b card/W-T "$T/wt-mdaai" main
mkdir -p "$T/wt-mdaai/nested"
g -C "$T/repos/shopapp" worktree add -q -b card/K-T "$T/wt-shopapp" main

mem 15
d=$("$SD" --tmpdir W-MDAAI --repo "$T/repos/MDAAI-HQ" --disk "$T/disk2/W-MDAAI" 2>"$T/tm.err")
t "tmpdir: MDAAI-HQ at 15 GB -> $R/W-MDAAI ($d)" test "$d" = "$R/W-MDAAI" -a -d "$d"
t "tmpdir: MDAAI-HQ no fallback log line" test ! -s "$T/tm.err"
"$SD" --rm "$d"
t "tmpdir: ended job --rm leaves nothing" test ! -e "$d" -a ! -e "$R/.jobs/W-MDAAI.json"

d=$("$SD" --tmpdir W-WT --repo "$T/wt-mdaai/nested" --disk "$T/disk2/W-WT" 2>"$T/tm.err")
t "tmpdir: MDAAI-HQ worktree subdir -> $R/W-WT ($d)" test "$d" = "$R/W-WT" -a -d "$d"
"$SD" --rm "$d"

for other in "$T/repos/shopapp" "$T/wt-shopapp" "$T/plain"; do
  d=$("$SD" --tmpdir W-OTH --repo "$other" --disk "$T/disk2/W-OTH" 2>"$T/tm.err")
  t "tmpdir: other repo ($other) -> disk ($d)" test "$d" = "$T/disk2/W-OTH" -a -d "$d"
  t "tmpdir: other repo no fallback warning" test ! -s "$T/tm.err"
done

mem 14
d=$("$SD" --tmpdir W-LOW --repo "$T/repos/MDAAI-HQ" --disk "$T/disk2/W-LOW" 2>"$T/tm.err")
t "tmpdir: 14 GB (< 15 GB) -> disk ($d)" test "$d" = "$T/disk2/W-LOW" -a -d "$d"
t "tmpdir: low mem logs one line" test "$(wc -l <"$T/tm.err")" = 1
t "tmpdir: low mem reason named" grep -q "available memory" "$T/tm.err"

mem 40
dd if=/dev/zero of="$R/.fill" bs=1M count=2 status=none
d=$(SCRATCH_DIR_TMP_MAX_USED_GB=0.001 "$SD" --tmpdir W-FULL --repo "$T/repos/MDAAI-HQ" --disk "$T/disk2/W-FULL" 2>"$T/tm.err")
t "tmpdir: full scratch -> disk ($d)" test "$d" = "$T/disk2/W-FULL" -a -d "$d"
t "tmpdir: full scratch logs one line" test "$(wc -l <"$T/tm.err")" = 1
t "tmpdir: full scratch reason named" grep -q "uses " "$T/tm.err"
rm -f "$R/.fill"

mem 40
bash -c 'd=$("$0" --tmpdir W-DEAD --repo "$2" --pid $$); echo "$d" >"$1.n"; mv "$1.n" "$1"; exec sleep 300' "$SD" "$T/td1" "$T/repos/MDAAI-HQ" 2>/dev/null &
p_dead=$!
for _ in $(seq 200); do
  [ -s "$T/td1" ] && break
  sleep 0.05
done
d_dead=$(cat "$T/td1")
end_job "$p_dead"
t "tmpdir: killed job folder present before sweep" test -d "$d_dead"
now_s=$(date +%s)
SCRATCH_DIR_NOW=$((now_s + 5 * 3600)) "$SD" --sweep --daily >/dev/null
t "tmpdir: killed job < 6h kept by daily sweep" test -d "$d_dead"
SCRATCH_DIR_NOW=$((now_s + 7 * 3600)) "$SD" --sweep --daily >/dev/null
t "tmpdir: killed job > 6h removed by daily sweep" test ! -e "$d_dead" -a ! -e "$R/.jobs/W-DEAD.json"

bash -c 'd=$("$0" --tmpdir W-LIVE --repo "$2" --pid $$); echo "$d" >"$1.n"; mv "$1.n" "$1"; exec sleep 300' "$SD" "$T/td2" "$T/repos/MDAAI-HQ" 2>/dev/null &
p_live=$!
for _ in $(seq 200); do
  [ -s "$T/td2" ] && break
  sleep 0.05
done
d_live=$(cat "$T/td2")
SCRATCH_DIR_NOW=$((now_s + 10 * 3600)) "$SD" --sweep --daily >/dev/null
t "tmpdir: live job older than 6h never swept" test -d "$d_live"
end_job "$p_live"
SCRATCH_DIR_NOW=$((now_s + 10 * 3600)) "$SD" --sweep --daily >/dev/null
t "tmpdir: once dead and > 6h, swept" test ! -e "$d_live"

bash -c 'd=$("$0" --tmpdir W-ENVU --repo "$2" --pid $$); echo "$d" >"$1.n"; mv "$1.n" "$1"; exec sleep 300' "$SD" "$T/td3" "$T/repos/MDAAI-HQ" 2>/dev/null &
p_env=$!
for _ in $(seq 200); do
  [ -s "$T/td3" ] && break
  sleep 0.05
done
d_env=$(cat "$T/td3")
TMPDIR=$d_env sleep 300 &
p_user=$!
sleep 0.1
end_job "$p_env"
SCRATCH_DIR_NOW=$((now_s + 10 * 3600)) "$SD" --sweep --daily >/dev/null
t "tmpdir: live process with TMPDIR in folder keeps it" test -d "$d_env"
end_job "$p_user"
SCRATCH_DIR_NOW=$((now_s + 10 * 3600)) "$SD" --sweep --daily >/dev/null
t "tmpdir: removed once TMPDIR user ends" test ! -e "$d_env"

mkdir -p "$R/p2-corrupt" "$R/p2-noowner" "$R/p2-chmod" "$R/p2-nonote" "$T/keep-outside"
echo "not-json{" >"$R/.jobs/p2-corrupt.json"
echo '{"made": 1}' >"$R/.jobs/p2-noowner.json"
echo '{"pid": 999999, "start": "1", "made": 1}' >"$R/.jobs/p2-chmod.json"
chmod 000 "$R/.jobs/p2-chmod.json"
ln -s "$T/keep-outside" "$R/p1-sym"
echo '{"pid": 999999, "start": "1", "made": 1}' >"$R/.jobs/p1-sym.json"
SCRATCH_DIR_NOW=$((now_s + 10 * 3600)) "$SD" --sweep --daily >/dev/null
t "P2: corrupt owner note stays" test -d "$R/p2-corrupt"
t "P2: missing owner fields stays" test -d "$R/p2-noowner"
t "P2: unreadable owner note stays" test -d "$R/p2-chmod"
t "P2: folder without owner note stays" test -d "$R/p2-nonote"
"$SD" --rm "$R/p1-sym" 2>/dev/null && no "P1: --rm accepted symlink" || ok
t "P1: symlink target outside mdaai-scratch untouched" test -d "$T/keep-outside"
chmod 600 "$R/.jobs/p2-chmod.json"
rm -rf "$R/p2-corrupt" "$R/p2-noowner" "$R/p2-chmod" "$R/p2-nonote" "$R/p1-sym" \
  "$R/.jobs/p2-corrupt.json" "$R/.jobs/p2-noowner.json" "$R/.jobs/p2-chmod.json" "$R/.jobs/p1-sym.json"

cat >"$T/fake-systemctl" <<'SH'
#!/bin/bash
printf '%s\n' "$*" >>"${SC_LOG:?}"
SH
chmod +x "$T/fake-systemctl"
inst_out=$(SCRATCH_DIR_UNIT_DIR="$T/units" SCRATCH_DIR_SYSTEMCTL="$T/fake-systemctl" SC_LOG="$T/sc.log" "$SD" --install 2>&1)
t "install: service + timer created" test -f "$T/units/mdaai-scratch-sweep.service" -a -f "$T/units/mdaai-scratch-sweep.timer"
t "install: service runs --sweep --daily" grep -q -- "--sweep --daily" "$T/units/mdaai-scratch-sweep.service"
t "install: enables timer" grep -q "enable --now mdaai-scratch-sweep.timer" "$T/sc.log"
t "install: prints REGISTRY row" grep -q "REGISTRY row" <<<"$inst_out"

mem 40
mkdir -p "$T/bgroot/state/out" "$T/bgroot/state/inbox" "$T/bgtmp"
(cd "$T/wt-mdaai" && MDAAI_GATE_ROOT="$T/bgroot" MDAAI_GATE_ROOT_TEST=1 BG_SYSTEMD_RUN=1 BG_TMP_ROOT="$T/bgtmp" \
  bash "$B/bg" --run mem1 -- bash -c 'echo "BG_TMP=$TMPDIR"; echo hi >"$TMPDIR/f"' >/dev/null 2>&1)
t "bg MDAAI-HQ: TMPDIR in memory" grep -q "^BG_TMP=$R/bg-mem1$" "$T/bgroot/state/out/bg-mem1.log"
t "bg MDAAI-HQ: ended job leaves nothing" test ! -e "$R/bg-mem1" -a ! -e "$R/.jobs/bg-mem1.json"
t "bg MDAAI-HQ: log+end stay on disk (DO 4)" test -f "$T/bgroot/state/out/bg-mem1.log" -a -f "$T/bgroot/state/out/bg-mem1.end"

(cd "$T/repos/shopapp" && MDAAI_GATE_ROOT="$T/bgroot" MDAAI_GATE_ROOT_TEST=1 BG_SYSTEMD_RUN=1 BG_TMP_ROOT="$T/bgtmp" \
  bash "$B/bg" --run oth1 -- bash -c 'echo "BG_TMP=$TMPDIR"' >/dev/null 2>&1)
t "bg other repo: TMPDIR on disk" grep -q "^BG_TMP=$T/bgtmp/bg-oth1$" "$T/bgroot/state/out/bg-oth1.log"
t "bg other repo: disk temp cleaned" test ! -e "$T/bgtmp/bg-oth1"

mem 10
(cd "$T/wt-mdaai" && MDAAI_GATE_ROOT="$T/bgroot" MDAAI_GATE_ROOT_TEST=1 BG_SYSTEMD_RUN=1 BG_TMP_ROOT="$T/bgtmp" \
  bash "$B/bg" --run low1 -- bash -c 'echo "BG_TMP=$TMPDIR"' >/dev/null 2>&1)
t "bg MDAAI-HQ low mem: TMPDIR on disk" grep -q "^BG_TMP=$T/bgtmp/bg-low1$" "$T/bgroot/state/out/bg-low1.log"
t "bg MDAAI-HQ low mem: fallback logged" grep -q "scratch-dir: disk (available memory" "$T/bgroot/state/out/bg-low1.log"

mem 40
cat >"$T/stub-cw-sd" <<'SH'
#!/bin/bash
: >"${CW_ENV:?}"
while [ $# -gt 0 ]; do
  case "$1" in -E) printf '%s\n' "$2" >>"$CW_ENV"; shift 2 ;; *) shift ;; esac
done
exit "${CW_RC:-0}"
SH
chmod +x "$T/stub-cw-sd"
printf '#!/bin/bash\nexit 0\n' >"$T/fake.run.sh"
chmod +x "$T/fake.run.sh"

HTIM_STEP=1 WORKER_TMP_ROOT="$T/cwt" WORKER_SYSTEMD_RUN="$T/stub-cw-sd" CW_ENV="$T/cw1.env" \
  bash "$B/claude-worker.sh" --unit-start W-CW1 "$T/fake.run.sh" "$T/wt-mdaai" 2>"$T/cw1.err"
cw1_tmp=$(awk -F= '$1=="TMPDIR"{sub(/^TMPDIR=/,""); print; exit}' "$T/cw1.env")
t "claude-worker MDAAI-HQ: unit TMPDIR in memory ($cw1_tmp)" test "$cw1_tmp" = "$R/W-CW1" -a -d "$cw1_tmp"
"$SD" --rm "$cw1_tmp"

HTIM_STEP=1 WORKER_TMP_ROOT="$T/cwt" WORKER_SYSTEMD_RUN="$T/stub-cw-sd" CW_ENV="$T/cw2.env" \
  bash "$B/claude-worker.sh" --unit-start W-CW2 "$T/fake.run.sh" "$T/repos/shopapp" 2>"$T/cw2.err"
cw2_tmp=$(awk -F= '$1=="TMPDIR"{sub(/^TMPDIR=/,""); print; exit}' "$T/cw2.env")
t "claude-worker other repo: unit TMPDIR on disk ($cw2_tmp)" test "$cw2_tmp" = "$T/cwt/W-CW2" -a -d "$cw2_tmp"

mem 12
HTIM_STEP=1 WORKER_TMP_ROOT="$T/cwt" WORKER_SYSTEMD_RUN="$T/stub-cw-sd" CW_ENV="$T/cw3.env" \
  bash "$B/claude-worker.sh" --unit-start W-CW3 "$T/fake.run.sh" "$T/wt-mdaai" 2>"$T/cw3.err"
cw3_tmp=$(awk -F= '$1=="TMPDIR"{sub(/^TMPDIR=/,""); print; exit}' "$T/cw3.env")
t "claude-worker low mem: unit TMPDIR on disk ($cw3_tmp)" test "$cw3_tmp" = "$T/cwt/W-CW3"
t "claude-worker low mem: logged reason" grep -q "available memory" "$T/cw3.err"

mem 40
HTIM_STEP=1 WORKER_TMP_ROOT="$T/cwt" WORKER_SYSTEMD_RUN="$T/stub-cw-sd" CW_ENV="$T/cw4.env" CW_RC=1 \
  bash "$B/claude-worker.sh" --unit-start W-CW4 "$T/fake.run.sh" "$T/wt-mdaai" 2>/dev/null
t "claude-worker failed unit start cleans memory dir" test ! -e "$R/W-CW4" -a ! -e "$R/.jobs/W-CW4.json"

(cd "$T/wt-mdaai" && exec env MDAAI_GATE_ROOT="$T/bgroot" MDAAI_GATE_ROOT_TEST=1 BG_SYSTEMD_RUN=1 BG_TMP_ROOT="$T/bgtmp" \
  bash "$B/bg" --run sigterm1 -- bash -c 'echo up >"$TMPDIR/up"; exec sleep 30' >/dev/null 2>&1) &
bg_sp=$!
for _ in $(seq 200); do
  [ -f "$R/bg-sigterm1/up" ] && break
  sleep 0.05
done
t "bg SIGTERM: memory dir exists while running" test -f "$R/bg-sigterm1/up"
kill -TERM "$bg_sp" 2>/dev/null
wait "$bg_sp" 2>/dev/null
t "bg SIGTERM: memory dir removed on stop" test ! -e "$R/bg-sigterm1" -a ! -e "$R/.jobs/bg-sigterm1.json"
t "bg SIGTERM: end file written on disk" grep -q '^rc=143 ' "$T/bgroot/state/out/bg-sigterm1.end"

sigign_ok() { [[ $1 =~ ^[0-9a-fA-F]+$ ]] && [ $((16#$1 & 6)) -eq 0 ]; }
(cd "$T/wt-mdaai" && MDAAI_GATE_ROOT="$T/bgroot" MDAAI_GATE_ROOT_TEST=1 BG_SYSTEMD_RUN=1 BG_TMP_ROOT="$T/bgtmp" \
  bash "$B/bg" --run sigign1 -- bash -c 'awk "/^SigIgn:/{print \"SIGIGN=\" \$2}" /proc/self/status' >/dev/null 2>&1)
si1=$(sed -n 's/^SIGIGN=//p' "$T/bgroot/state/out/bg-sigign1.log" | tail -n 1)
t "bg --run (Linux env): SigIgn bits 0x6 are 0 (got ${si1:-empty})" sigign_ok "${si1:-}"
(cd "$T/wt-mdaai" && MDAAI_GATE_ROOT="$T/bgroot" MDAAI_GATE_ROOT_TEST=1 BG_SYSTEMD_RUN=1 BG_OS=Darwin BG_TMP_ROOT="$T/bgtmp" \
  bash "$B/bg" --run sigign-mac -- bash -c 'awk "/^SigIgn:/{print \"SIGIGN=\" \$2}" /proc/self/status' >/dev/null 2>&1)
si2=$(sed -n 's/^SIGIGN=//p' "$T/bgroot/state/out/bg-sigign-mac.log" | tail -n 1)
t "bg --run (launchd/perl): SigIgn bits 0x6 are 0 (got ${si2:-empty})" sigign_ok "${si2:-}"

t "claude-worker run.sh wired to scratch-dir" grep -q -- '--tmpdir "$ID" --repo "$CWD"' "$B/claude-worker.sh"
t "claude-worker run.sh wired to _clean_mem_tmp" grep -q '_clean_mem_tmp' "$B/claude-worker.sh"
HTIM_STEP=1 WORKER_TMP_ROOT="$T/cwt" WORKER_SYSTEMD_RUN="$T/stub-cw-sd" CW_ENV="$T/cw5.env" \
  bash "$B/claude-worker.sh" --unit-start W-CW5 "$T/fake.run.sh" "$T/wt-mdaai" 2>/dev/null
cat >"$T/cw5-run.sh" <<EOS
#!/bin/bash
export WORKER_TMP_ROOT="$T/cwt" WORKER_ART_ROOT="$T/cwa"
$(
  . "$B/worker-scratch-lib.sh"
  WORKER_TMP_ROOT="$T/cwt" WORKER_ART_ROOT="$T/cwa" worker_scratch_head W-CW5
)
_DISK_RUN_TMP="\$TMPDIR"
_MEM_TMP=""
_MT=\$("$SD" --tmpdir W-CW5 --repo "$T/wt-mdaai" --disk "\$_DISK_RUN_TMP" --pid \$\$ --unit-name "mdaai-w-W-CW5") || _MT=""
if [ -n "\$_MT" ] && [ "\$_MT" != "\$_DISK_RUN_TMP" ] && [ -d "\$_MT" ]; then
  rmdir "\$_DISK_RUN_TMP" 2>/dev/null || true
  export TMPDIR="\$_MT"
  _MEM_TMP="\$_MT"
fi
echo "TMP=\$TMPDIR CS=\$CARD_SCRATCH CA=\$CARD_ARTIFACTS" >"$T/cw5.out"
echo keep >"\$CARD_SCRATCH/out.txt"
echo tmp >"\$TMPDIR/tmp.txt"
[ -z "\$_MEM_TMP" ] || "$SD" --rm "\$_MEM_TMP"
EOS
bash "$T/cw5-run.sh"
t "claude-worker run.sh: TMPDIR in memory, CARD_SCRATCH+ARTIFACTS on disk (DO 4)" \
  grep -qxF "TMP=$R/W-CW5 CS=$T/cwt/W-CW5 CA=$T/cwa/W-CW5" "$T/cw5.out"
t "claude-worker run.sh: memory TMPDIR removed at exit" test ! -e "$R/W-CW5" -a ! -e "$R/.jobs/W-CW5.json"
t "claude-worker run.sh: disk CARD_SCRATCH output kept" test -f "$T/cwt/W-CW5/out.txt"

echo "test-scratch-dir: pass=$pass fail=$fail"
[ $fail = 0 ]
