#!/usr/bin/env bash
# test-autoland-nudge.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
NUDGE=${NUDGE_UNDER_TEST:-$HERE/autoland-nudge}
T=$(mktemp -d "${TMPDIR:-/tmp}/nudge.XXXXXX")
trap 'rm -rf "$T"' EXIT
fails=0

cat >"$T/systemctl" <<'F'
#!/usr/bin/env bash
case " $* " in
  *" show "*) if [ -e "$D/busy" ]; then echo activating; else echo inactive; fi ;;
  *" start "*)
    [ -e "$D/refuse" ] && { echo "Unit mdaai-autoland.service not found." >&2; exit 5; }
    exec 8>"$D/fake.lock"; flock 8
    [ -e "$D/busy" ] && exit 0
    touch "$D/busy"; date +%s.%N >> "$D/passes"
    ( sleep "$PASS"; rm -f "$D/busy" ) 8>&- </dev/null >/dev/null 2>&1 & ;;
esac
F
printf '#!/usr/bin/env bash\n"$@" </dev/null >/dev/null 2>&1 &\n' >"$T/launch"
printf '#!/usr/bin/env bash\necho "no bus" >&2; exit 1\n' >"$T/nolaunch"
chmod +x "$T/systemctl" "$T/launch" "$T/nolaunch"

setup() {
  export D="$T/$1" PASS=3
  mkdir -p "$D"
  : >"$D/passes"
  : >"$D/inbox.tsv"
  export NUDGE_DIR="$D" NUDGE_SYSTEMCTL="$T/systemctl" NUDGE_LAUNCH="$T/launch" NUDGE_WINDOW=1 AUTOLAND_INBOX="$D/inbox.tsv"
}
nudge() { bash "$NUDGE" "$@"; }
passes() { wc -l <"$D/passes"; }
check() {
  if [ "$2" = "$3" ]; then echo "ok   $1"; else
    echo "FAIL $1: got '$2' want '$3'"
    fails=$((fails + 1))
  fi
}

setup ten
for _ in $(seq 10); do nudge & done
wait
sleep 6
check "ten calls at once make one pass" "$(passes)" 1

setup during
nudge
sleep 2
check "first call starts a pass" "$(passes)" 1
for _ in 1 2 3; do nudge; done
sleep 7
check "calls during a pass make exactly one more" "$(passes)" 2

setup other
touch "$D/busy"
nudge
sleep 2
check "no start is thrown into a running pass" "$(passes)" 0
rm "$D/busy"
sleep 3
check "it comes after that pass" "$(passes)" 1

setup refused
touch "$D/refuse"
(
  trap 'nudge' EXIT; exit 7
)
check "a nudge on exit leaves the caller's result" "$?" 7
nudge
check "nudge itself ends 0 on a failing start" "$?" 0
sleep 4
n=$(grep -c 'ALARM.*mdaai-autoland.service.*not found' "$D/inbox.tsv")
check "failing start is an inbox line" "$((n > 0))" 1

setup nofollow
export NUDGE_LAUNCH="$T/nolaunch"
nudge 2>/dev/null
check "no follower: nudge ends 0" "$?" 0
check "no follower: started directly" "$(passes)" 1
check "no follower: named in inbox" "$(grep -c 'ALARM.*no bus' "$D/inbox.tsv")" 1

sleep 3
if [ "$fails" = 0 ]; then echo "PASS test-autoland-nudge"; else echo "FAILED test-autoland-nudge: $fails"; fi
exit $((fails > 0))
