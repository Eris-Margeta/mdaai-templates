#!/bin/bash
# test-round-abandon.sh
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/test-round-abandon.XXXXXX")
trap 'rm -rf "$T"' EXIT
fail=0 n=0
chk() {
  n=$((n + 1))
  if [ "$2" = "$3" ]; then echo "PASS $1"; else
    echo "FAIL $1 (got $2 want $3)"
    fail=1
  fi
}
gg() { git -C "$G" -c user.name=t -c user.email=t@t "$@"; }

A=$T/a
G=$T/repo
export ABANDON_ROOT=$A ABANDON_ACTIVE=$T/active.txt ABANDON_REPO=$G
: >"$T/active.txt"
mkdir -p "$A/state/autoland" "$A/state/workers" "$A/state/main" "$A/state/cards" "$A/state/jobs/prompts/src"
git init -q -b main "$G"
gg commit -q --allow-empty -m base
F=$A/state/main/abandoned.txt
last() { tail -n1 "$F"; }
stops() {
  python3 -I - "$HERE/autoland" "$A" "$1" "$2" <<'PY'
import importlib.machinery, importlib.util, pathlib, sys
loader = importlib.machinery.SourceFileLoader("al", sys.argv[1])
al = importlib.util.module_from_spec(importlib.util.spec_from_loader("al", loader))
loader.exec_module(al)
al.ROOT = pathlib.Path(sys.argv[2])
al.unmerged = lambda c: (0, "")
al.alarm_once = lambda *a: None
print("stop" if al.abandoned(sys.argv[3], sys.argv[4]) else "go")
PY
}
for p in P1 P2 P3 P4 P5 P6; do echo brief >"$A/state/workers/$p.brief.md"; done
for s in R1 AF1 ACI2 AC3; do
  out=$("$HERE/abandon" "P1-$s" "round gave up" 2>&1)
  chk "$s of a living parent rc" $? 0
  chk "$s new form" "$(last)" "P1-$s lands via parent P1: round gave up"
  chk "$s says so" "$(printf '%s' "$out" | grep -c 'lands via parent P1')" 1
  chk "$s does not stop the parent" "$(stops P1 "P1-$s")" go
done
"$HERE/abandon" P1-R1-AF1 "nested" >/dev/null 2>&1
chk "round of a round names the card" "$(last)" "P1-R1-AF1 lands via parent P1: nested"
echo "P2 given up" >>"$F"
"$HERE/abandon" P2-R1 "also" >/dev/null 2>&1
chk "parent with own line: plain" "$(last)" "P2-R1 also"
echo '{"id":"P3","step":"done","end":"LANDED"}' >"$A/state/autoland/P3.json"
"$HERE/abandon" P3-R1 "late" >/dev/null 2>&1
chk "autoland LANDED parent: plain" "$(last)" "P3-R1 late"
gg checkout -q -b card/P4
gg commit -q --allow-empty -m "P4: work"
gg checkout -q main
gg merge -q --no-ff card/P4 -m "Merge branch 'refs/heads/card/P4'"
"$HERE/abandon" P4-R1 "late" >/dev/null 2>&1
chk "merged parent: plain" "$(last)" "P4-R1 late"
printf 'P5\tLANDED\t1m\n' >"$A/state/cards/LEDGER.tsv"
"$HERE/abandon" P5-R1 "late" >/dev/null 2>&1
chk "ledger LANDED parent: plain" "$(last)" "P5-R1 late"
"$HERE/abandon" NOPE-R1 "who" >/dev/null 2>&1
chk "unknown parent: plain" "$(last)" "NOPE-R1 who"
echo '{broken' >"$A/state/autoland/P6.json"
"$HERE/abandon" P6-R1 "unreadable" >/dev/null 2>&1
chk "unreadable parent: plain" "$(last)" "P6-R1 unreadable"
"$HERE/abandon" --stop-parent P1-R9 "stop it all" >/dev/null 2>&1
chk "--stop-parent rc" $? 0
chk "--stop-parent: plain" "$(last)" "P1-R9 stop it all"
chk "--stop-parent stops the parent" "$(stops P1 P1-R9)" stop
"$HERE/abandon" P1-FIX "no round" >/dev/null 2>&1
chk "no round: as before" "$(last)" "P1-FIX no round"
"$HERE/abandon" P1 "card itself" >/dev/null 2>&1
chk "card: as before" "$(last)" "P1 card itself"
"$HERE/abandon" P4-R2 lands via parent P4 >/dev/null 2>&1
chk "typed lands-via still needs REDIRECT" $? 64
"$HERE/abandon" P1-R4 waits for X >/dev/null 2>&1
chk "wait still refused" $? 64

R=$T/root
G=$R
mkdir -p "$R/state/jobs/prompts/src" "$R/state/workers" "$R/state/autoland" "$R/state/main" "$T/wt" "$T/out"
git init -q -b main "$R"
gg commit -q --allow-empty -m base
: >"$T/units"
NOW=$(date +%s)
export MDAAI_ROOT=$R CARD_LEDGER_NOW=$((NOW + 7200)) CARD_LEDGER_WORKTREES=$T/wt \
  CARD_LEDGER_HORIZON_DAYS=30 LIVE_WORK_UNITS=$T/units LIVE_WORK_JOBS_OUT=$T/out
card() {
  local when="-$2 minutes"
  printf 'TIER sol-low\nsrc\n' >"$R/state/jobs/prompts/src/$1.md"
  touch -d "$when" "$R/state/jobs/prompts/src/$1.md"
  if [ -n "${3:-}" ]; then
    echo "$3 $1 evidence" >"$R/state/workers/$1.result"
    touch -d "$when" "$R/state/workers/$1.result"
  fi
}
card LIVE1 300
card LIVE1-R1 200 DIDNT
card MORE1 300 DIDNT
card MORE1-R1 200 DIDNT
card MORE1-R2 100
card GONE1 300
card GONE1-R1 200 DIDNT
echo "GONE1 given up" >"$R/state/main/abandoned.txt"
card SOLO1-R1 200 DIDNT
card HELD1 300
echo "HOLD: owner said so" >>"$R/state/jobs/prompts/src/HELD1.md"
touch -d "-300 minutes" "$R/state/jobs/prompts/src/HELD1.md"
card HELD1-R1 200 DIDNT
work() {
  gg checkout -q -b "card/$1" main
  gg commit -q --allow-empty -m "$1: work"
  gg checkout -q main
}
card UND1 300 DIDNT
card UND1-R1 200 DID
work UND1-R1
echo '{"id":"UND1-R1","step":"done"}' >"$R/state/autoland/UND1-R1.json"
card UNC1 300
card UNC1-R1 200 DID
work UNC1-R1
card UNE1 300 DID
card UNE1-R1 200 DID
work UNE1-R1
card UNN1 100 DID
card UNN1-R1 200 DID
work UNN1-R1
card LIV1 300 DIDNT
card LIV1-R1 200 DID
work LIV1-R1
echo '{"id":"LIV1-R1","step":"judge"}' >"$R/state/autoland/LIV1-R1.json"
card LIP1 300 DID
card LIP1-R1 200 DID
work LIP1-R1
echo '{"id":"LIP1","step":"judge"}' >"$R/state/autoland/LIP1.json"
card ERL1 300 DIDNT
card ERL1-R1 200 DID
work ERL1-R1
card ERL1-R2 100
card SA1 300 DIDNT
card SA1-R1 200 DID
work SA1-R1
echo '{"id":"SA1-R1","step":"done"}' >"$R/state/autoland/SA1-R1.json"
card SA1-R1-AF1 100 DID
card SC1 300 DIDNT
card SC1-R1 200 DID
work SC1-R1
card SC1-R2 100 DID
card SL1 300 DIDNT
card SL1-R1 200 DID
work SL1-R1
card SL1-R2 100 DID
work SL1-R2
gg merge -q --no-ff card/SL1-R2 -m "Merge branch 'refs/heads/card/SL1-R2'"
card SD1 300 DIDNT
card SD1-R1 200 DID
work SD1-R1
card SD1-R2 150 DIDNT
card SD1-R3 100 DID
card SF1 300 DIDNT
card SF1-R1 200 DID
work SF1-R1
echo '{"id":"SF1-R1","step":"done"}' >"$R/state/autoland/SF1-R1.json"
card SF1-R1-AF1 100
card SH1 300 DIDNT
card SH1-R1 200 DID
work SH1-R1
card SH1-R2 100
echo "HOLD: owner said so" >>"$R/state/jobs/prompts/src/SH1-R2.md"
touch -d "-100 minutes" "$R/state/jobs/prompts/src/SH1-R2.md"
card SV1 300 DIDNT
card SV1-R1 200 DID
work SV1-R1
card SV1-R2 100 DID
work SV1-R2
echo '{"id":"SV1-R2","step":"judge"}' >"$R/state/autoland/SV1-R2.json"
card UNH1 300
echo "HOLD: owner said so" >>"$R/state/jobs/prompts/src/UNH1.md"
touch -d "-300 minutes" "$R/state/jobs/prompts/src/UNH1.md"
card UNH1-R1 200 DID
work UNH1-R1
card ZA1 300 DIDNT
card ZA1-R1 200 DID
work ZA1-R1
echo brief >"$R/state/workers/ZA1-R2.brief.md"
echo "DIDNT ZA1-R2 WHY:OWN x" >"$R/state/workers/ZA1-R2.result"
touch -d "-100 minutes" "$R/state/workers/ZA1-R2.brief.md" "$R/state/workers/ZA1-R2.result"
echo "ZA1-R2 lands via parent ZA1: gave up" >>"$R/state/main/abandoned.txt"
old() {
  echo brief >"$R/state/workers/$1.brief.md"
  echo "$3 $1 evidence" >"$R/state/workers/$1.result"
  touch -d "-$2 minutes" "$R/state/workers/$1.brief.md" "$R/state/workers/$1.result"
}
old ZL1 300 DIDNT
old ZL1-R1 200 DID
work ZL1-R1
old ZL1-R2 100 DIDNT
echo "ZL1-R2 lands via parent ZL1: gave up" >>"$R/state/main/abandoned.txt"
old ZP1 300 DID
old ZP1-R1 200 DID
work ZP1-R1
for p in ZL1-R2 ZP1; do
  echo "{\"id\":\"$p\",\"step\":\"judge\"}" >"$R/state/autoland/$p.json"
  touch -d "-90 minutes" "$R/state/autoland/$p.json"
done
W=$("$HERE/card-ledger" --waiting --fresh 2>&1)
waiting() { printf '%s\n' "$W" | awk -v id="$1" '$2 == id' | grep -c .; }
chk "ended round with living parent not waiting" "$(waiting LIVE1-R1)" 0
chk "last round DIDNT: parent waiting" "$(waiting LIVE1)" 1
chk "earlier ended round not waiting" "$(waiting MORE1-R1)" 0
chk "cut last round stays waiting" "$(waiting MORE1-R2)" 1
chk "parent not flagged when last round is not DIDNT" "$(waiting MORE1)" 0
chk "round of a given-up parent waiting as before" "$(waiting GONE1-R1)" 1
chk "given-up parent not waiting" "$(waiting GONE1)" 0
chk "round without parent card waiting as before" "$(waiting SOLO1-R1)" 1
chk "held parent not waiting" "$(waiting HELD1)" 0
for p in UND1 UNC1 UNE1 UNN1; do
  chk "$p-R1 is DID-UNLANDED" "$("$HERE/card-ledger" --id "$p-R1" 2>/dev/null | cut -f2)" DID-UNLANDED
  chk "last round DID, not landed: $p waiting" "$(waiting "$p")" 1
  chk "last round DID, not landed: $p-R1 not waiting" "$(waiting "$p-R1")" 0
  chk "$p evidence names the round" "$("$HERE/card-ledger" --id "$p" 2>/dev/null | grep -c "last round $p-R1 DID, not landed")" 1
done
for p in LIV1 LIP1 UNH1; do
  chk "live lander or hold: $p not waiting" "$(waiting "$p")" 0
  chk "live lander or hold: $p-R1 not waiting" "$(waiting "$p-R1")" 0
done
chk "earlier DID round: card not waiting" "$(waiting ERL1)" 0
chk "earlier DID round: round not waiting" "$(waiting ERL1-R1)" 0
chk "earlier DID round: newer cut round waiting" "$(waiting ERL1-R2)" 1
for p in SA1 SC1 SL1 SD1 SF1; do
  chk "earlier DID round not covered: $p waiting" "$(waiting "$p")" 1
  chk "earlier DID round not covered: $p-R1 not waiting" "$(waiting "$p-R1")" 0
  chk "$p evidence names the round" "$("$HERE/card-ledger" --id "$p" 2>/dev/null | grep -c "round $p-R1 DID, not landed")" 1
done
for p in SH1 SV1; do
  chk "newer round on hold or live: $p not waiting" "$(waiting "$p")" 0
  chk "newer round on hold or live: $p-R1 not waiting" "$(waiting "$p-R1")" 0
done
chk "given-up newer round is ABANDONED" "$("$HERE/card-ledger" --id ZA1-R2 2>/dev/null | cut -f2)" ABANDONED
for run in 1 2 3; do
  W=$("$HERE/card-ledger" --waiting 2>&1)
  chk "cached run $run: no traceback" "$(printf '%s\n' "$W" | grep -c -e Traceback -e KeyError)" 0
  chk "cached run $run: ZA1 waiting" "$(waiting ZA1)" 1
  chk "cached run $run: ZA1-R1 not waiting" "$(waiting ZA1-R1)" 0
  for p in ZL1 ZP1; do chk "cached run $run: live lander, $p not waiting" "$(waiting "$p")" 0; done
done
chk "text says a round needs no line" "$("$HERE/card-ledger" 2>/dev/null | grep -c 'a round needs no line')" 1
chk "gate text says a round needs no line" "$(grep -c 'a round needs no line' "$HERE/../gate/bell-guard.py")" 1
[ $fail = 0 ] && echo "ALL PASS $n/$n" || echo "SOME FAILED"
exit $fail
