#!/usr/bin/env bash
# test-qwait-wall.sh: tests that time spent waiting in a queue does not count as a worker's run time.
# Run by enforce-doctor, or by hand.
# Without it, a worker that is only waiting its turn could be stopped as running too long.
set -u
H=$(cd "$(dirname "$0")/../main-ops" && pwd)
T=$(mktemp -d)
trap 'rm -rf "$T"' EXIT
unset EXAMPLETOOL_CALLER BG_ID
mkdir -p $T/state/workers $T/state/out $T/state/rules
printf 'runc sonnet\n' >$T/state/workers/W-FIX.run.sh
now=$(date +%s)
printf 'W-FIX\t%s\n' $((now - 94 * 60)) >$T/units
fails=0
ev() { BOARD_UNITS=$T/units BOARD_BGJOBS=$T/none python3 -I - "$H" "$T" <<'PY'
import sys, time; sys.path.insert(0, sys.argv[1]); from pathlib import Path
import worker_telemetry as wt
lim = wt.limits(Path(sys.argv[2])); lim['lane']['sonnet']['WALL'] = 90
r = wt.evaluate(root=Path(sys.argv[2]), lim=lim, inbox_lines=[])[0]
print('STOP' if r['status'] == 'STOP' else 'OK', round(r['run_min']), round(r.get('q_min', 0)), r.get('why', ''), r.get('evidence', ''))
PY
}
chk() { case "$2" in $3) echo "PASS $1" ;; *)
  echo "FAIL $1: got '$2' want '$3'"
  fails=1
  ;;
esac; }
chk noqueue "$(ev)" "STOP 94 0 *wall 94>90min*"
printf 'B %s\nE %s\nB %s\nE %s\n' $((now - 90 * 60)) $((now - 63 * 60)) $((now - 55 * 60)) $((now - 26 * 60)) >$T/state/out/bg-W-FIX-ci1.qwait
printf 'B %s\nE %s\n' $((now - 88 * 60)) $((now - 70 * 60)) >$T/state/out/bg-W-FIX-yield.qwait
chk queued-not-counted "$(ev)" "OK 38 56*"
printf 'B %s\n' $((now - 20 * 60)) >$T/state/out/bg-other-job.qwait
echo W-FIX >$T/state/out/bg-other-job.owner
chk owner-open "$(ev)" "OK 18 76*"
touch -d @$((now - 15 * 60)) $T/state/out/bg-other-job.qwait
chk open-stale "$(ev)" "OK 30 64*"
rm $T/state/out/bg-other-job.owner
mv $T/state/out/bg-other-job.qwait $T/state/out/bg-W-FIXX-ci.qwait
chk not-mine "$(ev)" "OK 38 56*"
printf 'W-FIX\t%s\n' $((now - 190 * 60)) >$T/units
printf 'B %s ci-host:host-b:K-HOLDER\n' $((now - 190 * 60)) >$T/state/out/bg-W-FIX-ci2.qwait
chk qwait-no-kill "$(ev)" "OK 0 190 *QWAIT 190>60min*on ci-host:host-b:K-HOLDER (bg:W-FIX-ci2)*"
rm -f $T/state/out/bg-W-FIX*
printf 'W-FIX\t%s\n' $((now - 200 * 60)) >$T/units
printf 'B %s\nE %s\n' $((now - 200 * 60)) $((now - 140 * 60)) >$T/state/out/bg-W-FIX-ci2.qwait
chk runaway "$(ev)" "STOP 140 60 LIMIT *wall 140>90min (+queue 60)*"
rm -f $T/state/out/bg-W-FIX-*.qwait
printf 'W-FIX\t%s\n' $((now - 80 * 60)) >$T/units
printf 'B %s\nB %s\nE %s\n' $((now - 80 * 60)) $((now - 20 * 60)) $((now - 10 * 60)) >$T/state/out/bg-W-FIX.qwait
chk dead-waiter "$(ev)" "OK 67 13*"
rm -f $T/state/out/bg-W-FIX.qwait
MDAAI_GATE_ROOT=$T BG_ID=W-FIX-ci3 $H/qwait-mark B
MDAAI_GATE_ROOT=$T $H/qwait-mark B
chk mark-written "$(cut -d' ' -f1 $T/state/out/bg-W-FIX-ci3.qwait | tr -d '\n')" "B"
chk mark-nokey "$(ls $T/state/out | grep -c '^bg-\.qwait')" "0"
MDAAI_GATE_ROOT=$T BG_ID=W-FIX-ci4 $H/qwait-mark B 'land-lock:company site'
touch -d @$((now - 600)) $T/state/out/bg-W-FIX-ci4.qwait
MDAAI_GATE_ROOT=$T BG_ID=W-FIX-ci4 $H/qwait-mark B shopapp-yield:busy
chk mark-holder "$(cut -d' ' -f1,3 $T/state/out/bg-W-FIX-ci4.qwait | tr '\n' ' ')" "B land-lock:company_site E B shopapp-yield:busy "
chk mark-close "$(sed -n 2p $T/state/out/bg-W-FIX-ci4.qwait)" "E $((now - 600))"
rp() {
  local id=$1 lane=$2 kill=$3 raw=$4 jl j; shift 4
  rm -f $T/state/out/bg-*
  printf '%s\t%s\n' $id $((kill - raw * 60)) >$T/units
  printf 'runc %s\n' $lane >$T/state/workers/$id.run.sh
  for jl in "$@"; do
    j=${jl%%=*}
    printf '%s\n' ${jl#*=} | tr ',' '\n' | paste -d' ' - - >$T/state/out/bg-$j.qwait
    [ $j = $id ] || echo $id >$T/state/out/bg-$j.owner
  done
  BOARD_UNITS=$T/units BOARD_BGJOBS=$T/none python3 -I - "$H" "$T" $((kill + 30)) <<'PY2'
import sys; sys.path.insert(0, sys.argv[1]); from pathlib import Path
import worker_telemetry as wt
r = wt.evaluate(root=Path(sys.argv[2]), t=float(sys.argv[3]), inbox_lines=[])[0]
print('STOP' if r['status'] == 'STOP' else 'OK', round(r['run_min']), round(r['q_min']), r['why'], r['evidence'])
PY2
}
cp "$(cd "$(dirname "$0")/../.." && pwd)"/state/rules/WORKER-LIMITS $T/state/rules/
chk replay-1 "$(rp W9999-CARD90841 sonnet 1700060777 180 W9999-CARD90841=B,1700050056,E,1700050358,B,1700051002,B,1700058051 \
  W9999-CARD90841-verify=B,1700052670,E,1700054476,B,1700054477,E,1700056282 W9999-CARD90841-c=B,1700059690,E,1700061202)" "OK 66 114 *QWAIT 114>60min*"
chk replay-2 "$(rp W9999-CARD678712 haiku 1700058007 122 W9999-CARD678712-jvm=B,1700050965,E,1700052528 W9999-CARD678712-jvm2=B,1700052638,E,1700054461 \
  W9999-CARD678712-jvm3=B,1700054473,E,1700056275 W9999-CARD678712-jvm4=B,1700056918,E,1700058719)" "OK 17 105 *QWAIT 105>60min*"
exit $fails
