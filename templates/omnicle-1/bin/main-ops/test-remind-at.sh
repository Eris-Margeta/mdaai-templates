#!/usr/bin/env bash
# test-remind-at.sh: tests remind-at with real short timers.
# Run by hand after a change; needs systemd user timers.
set -u
D=$(cd "$(dirname "$0")" && pwd)
R=$D/remind-at
T=${TMPDIR:-/tmp}/remind-test-$$
mkdir -p "$T"
export REMIND_INBOX=$T/inbox.tsv TZ=UTC
P=0
N=0
UNITS=()
ok() {
  N=$((N + 1))
  if [ "$1" = 0 ]; then
    P=$((P + 1))
    echo "PASS $2"
  else echo "FAIL $2"; fi
}
cleanup() {
  for u in "${UNITS[@]}"; do systemctl --user stop "$u.timer" "$u.service" 2>/dev/null; done
  rm -f "$T/inbox.tsv"
  rmdir "$T" 2>/dev/null
}
trap cleanup EXIT
systemctl --user show-environment >/dev/null 2>&1 || {
  echo "SKIP needs a systemd user session: remind-at sets real timers and there is no session here"
  exit 77
}
ID1=test-$$-fire
UNITS+=("mdaai-remind-$ID1")
out=$(REMIND_TEST_IN=2 "$R" 00:00 "$ID1" hello world)
echo "$out" | grep -q "^REMIND-SET $ID1 .* unit=mdaai-remind-$ID1.timer$"
ok $? set-line
for i in $(seq 1 100); do
  [ -s "$T/inbox.tsv" ] && break
  sleep 0.1
done
line=$(cat "$T/inbox.tsv" 2>/dev/null)
printf '%s\n' "$line" | grep -Pq "^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\tremind\t$ID1\tREMIND\t-\thello world\t-$"
ok $? fires-exact-format
REMIND_NOW="2031-03-15 12:00" "$R" 11:59 pastid x >/dev/null 2>&1
[ $? = 2 ]
ok $? past-refused
REMIND_NOW="2031-03-15 12:00" "$R" 12:00 pastid x >/dev/null 2>&1
[ $? = 2 ]
ok $? same-minute-refused
"$R" 23:59 'bad id/x' x >/dev/null 2>&1
[ $? = 2 ]
ok $? bad-id-refused
ID2=test-$$-cancel
UNITS+=("mdaai-remind-$ID2")
REMIND_TEST_IN=4 "$R" 00:00 "$ID2" cancelme >/dev/null
"$R" --list | grep -q "mdaai-remind-$ID2"
ok $? list-shows-it
"$R" --cancel "$ID2" >/dev/null
sleep 6
! grep -q "$ID2" "$T/inbox.tsv"
ok $? cancel-stops-it
"$R" --list | grep -q "mdaai-remind-$ID2"
[ $? != 0 ]
ok $? cancelled-not-listed
c=$(REMIND_DRY=1 REMIND_NOW="2031-03-15 12:00" TZ=America/New_York "$R" 14:30 z x)
[ "$c" = "ONCALENDAR 2031-03-15 14:30:00 America/New_York" ]
ok $? calendar-string
systemd-analyze calendar "${c#ONCALENDAR }" 2>&1 | grep -q "Normalized form: 2031-03-15 14:30:00 America/New_York"
ok $? analyze-calendar
c=$(REMIND_DRY=1 REMIND_NOW="2031-03-15 12:00" "$R" --tomorrow 08:05 z x)
[ "$c" = "ONCALENDAR 2031-03-16 08:05:00 UTC" ]
ok $? tomorrow
c=$(REMIND_DRY=1 REMIND_NOW="2031-03-15 12:00" "$R" 20.03 09:00 z x)
[ "$c" = "ONCALENDAR 2031-03-20 09:00:00 UTC" ]
ok $? ddmm
echo "tests=$P/$N"
[ $P = $N ]
