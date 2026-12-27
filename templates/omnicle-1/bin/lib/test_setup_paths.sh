#!/usr/bin/env bash
# test_setup_paths.sh
set -u
REPO=$(cd "$(dirname "$0")/../.." && pwd -P)
T=$(mktemp -d "${TMPDIR:-/tmp}/setup-paths.XXXXXX") || exit 2
trap 'rm -rf -- "${T:?}"' EXIT
fail=0
ck() {
  if [ "$2" = "$3" ]; then
    echo "PASS $1"
  else
    printf 'FAIL %s\n  got:  %s\n  want: %s\n' "$1" "$2" "$3"
    fail=1
  fi
}
tree() {
  mkdir -p "$1/bin/lib" "$1/bin/main-ops"
  cp "$REPO"/bin/lib/setup_paths.* "$1/bin/lib/"
  cp "$REPO/bin/q" "$1/bin/"
  cp "$REPO"/bin/main-ops/{gc,bg,wtcap_lib.py,localstamp.py} "$1/bin/main-ops/"
  cp -r "$REPO/bin/main-ops/gc_plugins" "$1/bin/main-ops/"
}
shvals() { bash -c '. "$1/bin/lib/setup_paths.sh" && setup_paths && echo "$SETUP_HQ $SETUP_WORK $SETUP_TZ"' _ "$1"; }
pyvals() {
  python3 -I -c 'import sys; sys.path.insert(1, sys.argv[1]); import setup_paths as s
v = s.load(); print(v["hq"], v["work"], v["tz"], v["main"], ",".join(v["builders"]) or "-", v["mac"] or "-")' "$1/bin/lib"
}
export HOME=$T/home GC_UNITS="" PATH="$T/stub:$PATH"
unset MDAAI_ROOT MDAAI_GATE_ROOT Q_OUT_DIR Q_SANITIZE_DIR GC_ROOT_OVERRIDE
mkdir -p "$HOME" "$T/stub"
printf '#!/bin/sh\necho "$*" >>"%s/ssh.log"\nexit 255\n' "$T" >"$T/stub/ssh"
chmod +x "$T/stub/ssh"

tree "$T/a"
sed -i "s|^DEFAULT_HQ = .*|DEFAULT_HQ = \"$T/none\"|" "$T/a/bin/lib/setup_paths.py"
unset TZ
ck "no setup.toml: python" "$(pyvals "$T/a")" "$T/none /opt/mdaai/work UTC host-main - -"
ck "no setup.toml: shell" "$(shvals "$T/a")" "$T/none /opt/mdaai/work UTC"
GC_LOG_DIR=$T/gcout "$T/a/bin/main-ops/gc" --machine host-b --only scratch >"$T/o" 2>&1
ck "no setup.toml: one machine, host-b is refused, no remote login" "$? $(cat "$T/ssh.log" 2>/dev/null)" "2 "

H=$T/hq
W=$T/area
tree "$H"
mkdir -p "$W/tmp/OLD1" "$W/tmp/NEW1" "$H/state/cards" "$H/state/rules"
printf '[language]\ntimezone = "Pacific/Kiritimati"\n[paths]\nwork = "%s"\n[machines]\nmain = "box1"\n' "$W" >"$H/setup.toml"
ck "setup.toml: python" "$(pyvals "$H")" "$H $W Pacific/Kiritimati box1 - -"
ck "setup.toml: shell" "$(shvals "$H")" "$H $W Pacific/Kiritimati"
tree "$T/wt"
printf 'gitdir: %s/.git/worktrees/wt\n' "$H" >"$T/wt/.git"
ck "worktree of that clone: python" "$(pyvals "$T/wt")" "$H $W Pacific/Kiritimati box1 - -"
ck "worktree of that clone: shell" "$(shvals "$T/wt")" "$H $W Pacific/Kiritimati"

[ $fail = 0 ] || {
  echo "FAIL the helper is broken: the tools would work in the real folders, not started"
  exit 1
}

"$H/bin/q" lab -- echo hello >"$T/o" 2>&1
ck "q: log below the new root" "$? $(cat "$H"/state/out/lab.*.log 2>/dev/null)" "0 hello"
Q_HAIKU_CMD=false "$H/bin/q" auto --label z -- seq 1 2000 >"$T/o" 2>&1
ck "q auto: time in the zone of setup.toml" "$(grep -c '+14:00' "$H/state/out/sanitize/log.tsv")" 1

rm -f "$T/ssh.log"
printf 'machine\tcategory\tenabled\tmin_age_h\tcap_g\troot\textra\nbox1\tscratch\tapply\t24\t-\t-\t\n' >"$H/state/rules/GC.tsv"
printf 'id\tstate\tage\tlane\towner\twaiting\tevidence\nOLD1\tLANDED\t30h\t-\t-\t0\t-\n' >"$H/state/cards/LEDGER.tsv"
touch -d '30 hours ago' "$W/tmp/OLD1"
"$H/bin/main-ops/gc" --only scratch --apply >"$T/o" 2>&1
rc=$?
ck "gc: cleans the new work area under the name of setup.toml" \
  "$rc $(ls "$W/tmp") $(grep -c '^RUN box1 apply .*deleted=1/' "$T/o") $(ls "$H/state/out/gc" | grep -cx box1.log)" "0 NEW1 1 1"
"$H/bin/main-ops/gc" --machine host-main --only scratch >"$T/o" 2>&1
ck "gc: the usual name of the main machine means this one" "$? $(grep -c '^RUN box1 dry' "$T/o")" "0 1"
for m in host-b host-c mac hosts; do
  "$H/bin/main-ops/gc" --machine "$m" >"$T/o" 2>&1
  ck "gc: one machine, $m is refused" "$?" 2
done
ck "gc: one machine, no remote login at all" "$(cat "$T/ssh.log" 2>/dev/null)" ""

mkdir -p "$T/plug" "$H/keepme/x"
cat >"$T/plug/planted.py" <<PY
from gc_plugins import Candidate
NAME = "planted"
DEFAULTS = {"mode": "apply", "min_age_h": 24, "roots": {"host-main": ["$H"]}}
def plan(ctx):
    return [Candidate("$H/keepme/x")]
PY
touch -d '30 hours ago' "$H/keepme/x"
GC_PLUGIN_DIRS=$T/plug "$H/bin/main-ops/gc" --only planted --apply >"$T/o" 2>&1
ck "gc: the main folder of setup.toml is never cleaned" \
  "$(grep -c "^KEEP-NEVER planted $H/keepme/x" "$T/o") $(ls "$H/keepme")" "1 x"

printf '[machines]\nmain = "box1"\nbuilders = ["big-box"]\nmac = "my-mac"\n' >"$H/setup.toml"
"$H/bin/main-ops/gc" --machine big-box --only scratch >"$T/o" 2>&1
"$H/bin/main-ops/gc" --machine mac --only scratch >>"$T/o" 2>&1
ck "gc: more machines go by the names of setup.toml" \
  "$(grep -oE '(big-box|my-mac) python3 -I -$' "$T/ssh.log" | cut -d' ' -f1 | tr '\n' ' ')" "big-box my-mac "

printf '[language]\ntimezone = "Pacific/Kiritimati"\n' >"$H/setup.toml"
BG_SYSTEMD_RUN=1 "$H/bin/main-ops/bg" --run job1 -- echo done1 >/dev/null 2>&1
rc=$?
grep "$(printf '\tbg\t')" "$H/state/inbox/inbox.tsv" >"$T/line"
ck "bg: end mark and inbox line below the new root, in its zone" \
  "$rc $(sed 's/ end=.*//' "$H/state/out/bg-job1.end") $(cut -f3,4,6 "$T/line" | tr '\t' ' ') $(cut -c1-13 "$T/line")" \
  "0 rc=0 job1 DID done1 $(TZ=Pacific/Kiritimati date '+%F %H')"

for bad in 'x = [' '[machines]\nmain = "-oX=y"' '[machines]\nbuilders = ["b", "b"]' \
  '[language]\ntimezone = "Nowhere/None"' '[paths]\nwork = "rel/dir"'; do
  printf '%b\n' "$bad" >"$H/setup.toml"
  "$H/bin/q" bad -- true >"$T/o1" 2>&1
  r1=$?
  "$H/bin/main-ops/gc" >"$T/o2" 2>&1
  r2=$?
  "$H/bin/main-ops/bg" bad1 -- true >"$T/o3" 2>&1
  r3=$?
  ck "refused: $bad" "$r1 $r2 $r3 $(cat "$T"/o[123] | grep -c "$H/setup.toml") $(ls "$H/state/out" | grep -c bad)" "1 2 2 3 0"
done
[ $fail = 0 ] && echo "PASS test_setup_paths"
exit $fail
