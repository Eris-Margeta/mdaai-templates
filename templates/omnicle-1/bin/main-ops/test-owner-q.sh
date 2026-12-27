#!/usr/bin/env bash
# test-owner-q.sh: tests owner-q in a folder of its own.
# Run by hand after a change.
set -u

SCRIPT_DIR=$(cd "$(dirname "$(readlink -f "$0")")" && pwd)
OWNER_Q="$SCRIPT_DIR/owner-q"

TMP_ROOT=$(mktemp -d)
trap 'rm -rf "$TMP_ROOT"' EXIT

mkdir -p "$TMP_ROOT/state/owner"
WAITING="$TMP_ROOT/state/owner/WAITING.md"
PROMISES="$TMP_ROOT/state/owner/PROMISES.md"
: >"$WAITING"
: >"$PROMISES"

export MDAAI_ROOT="$TMP_ROOT"
export OO_NOW=1700000000
EXPECTED_TS=$(TZ=${TZ:-UTC} date -d "@$OO_NOW" '+%d.%m %H:%M')
EXPECTED_HM=$(TZ=${TZ:-UTC} date -d "@$OO_NOW" '+%H:%M')
ORD=$(TZ=${TZ:-UTC} date -d "@$OO_NOW" '+%Y%m%d-%H%M')
ORD0=$(TZ=${TZ:-UTC} date -d "@$((OO_NOW - 86400))" '+%Y%m%d-%H%M')
FIX="$TMP_ROOT/fix"
mkdir -p "$FIX/state/rules" "$FIX/private/orders"
{
  echo "- HARD TEAPOTS (order $ORD): empty teapots are washed every evening without asking"
  echo "- CUPS: cups stay blue"
} >"$FIX/state/rules/STANDING.md"
echo 'wash the teapots, never ask me' >"$FIX/private/orders/$ORD-teapots.md"
export HHS_ROOT="$FIX" HHS_MIN=1 HHS_CACHE=off

pass=0
fail=0

check() {
  local name=$1
  shift
  if "$@"; then
    echo "PASS: $name"
    pass=$((pass + 1))
  else
    echo "FAIL: $name"
    fail=$((fail + 1))
  fi
}

test_help_long() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" --help >"$out" 2>"$err" || rc=$?
  [ "$rc" -eq 0 ] && grep -q 'usage: owner-q' "$out" && [ ! -s "$err" ] && [ ! -s "$WAITING" ]
}

test_help_short() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" -h >"$out" 2>"$err" || rc=$?
  [ "$rc" -eq 0 ] && grep -q 'usage: owner-q' "$out" && [ ! -s "$err" ] && [ ! -s "$WAITING" ]
}

test_dash_question() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" "-x foo" >"$out" 2>"$err" || rc=$?
  [ "$rc" -eq 2 ] && [ -s "$err" ] && [ ! -s "$WAITING" ]
}

test_bogus_flag() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" --bogus >"$out" 2>"$err" || rc=$?
  [ "$rc" -eq 2 ] && [ -s "$err" ] && [ ! -s "$WAITING" ]
}

test_normal_question() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" --none-found "Q-T1 a normal question" >"$out" 2>"$err" || rc=$?
  local expected="- OPEN $EXPECTED_TS Q-T1 a normal question"
  [ "$rc" -eq 0 ] && [ "$(wc -l <"$WAITING")" -eq 1 ] && [ "$(cat "$WAITING")" = "$expected" ]
}

test_decide() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" --decide Q-T1 "yes" >"$out" 2>"$err" || rc=$?
  local expected="- DECIDED yes by owner $EXPECTED_HM - $EXPECTED_TS Q-T1 a normal question"
  [ "$rc" -eq 0 ] && [ "$(cat "$out")" = "$expected" ] && ! grep -q "Q-T1" "$WAITING"
}

test_promise() {
  local out err rc=0
  out=$(mktemp "$TMP_ROOT/out.XXXXXX")
  err=$(mktemp "$TMP_ROOT/err.XXXXXX")
  "$OWNER_Q" --promise "deliver tests" >"$out" 2>"$err" || rc=$?
  local expected="- OPEN $EXPECTED_TS deliver tests"
  [ "$rc" -eq 0 ] && [ "$(wc -l <"$PROMISES")" -eq 1 ] && [ "$(cat "$PROMISES")" = "$expected" ]
}

Q="Q-T2 shall we wash the empty teapots?"
sum() { sha256sum "$WAITING"; }

test_refuses_once() {
  local before err rc=0
  before=$(sum)
  err=$("$OWNER_Q" "$Q" 2>&1 >/dev/null) || rc=$?
  [ "$rc" -eq 3 ] && [ "$before" = "$(sum)" ] && grep -q "$ORD" <<<"$err"
}

test_answered_by() {
  local rc=0
  "$OWNER_Q" --answered-by "$ORD" "$Q" >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 0 ] && [ "$(tail -1 "$WAITING")" = "- ANSWERED by $ORD $EXPECTED_TS $Q" ] &&
    ! grep -q "^- OPEN .*Q-T2" "$WAITING"
}

test_answered_by_unknown() {
  local before rc=0
  before=$(sum)
  "$OWNER_Q" --answered-by "$ORD0" "$Q" >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 1 ] && [ "$before" = "$(sum)" ]
}

test_none_found() {
  local rc=0
  "$OWNER_Q" --none-found "Q-T3 which colour for the door?" >/dev/null 2>&1 || rc=$?
  [ "$rc" -eq 0 ] && [ "$(tail -1 "$WAITING")" = "- OPEN $EXPECTED_TS Q-T3 which colour for the door?" ]
}

test_failed_lookup() {
  local before err rc flag
  before=$(sum)
  for flag in "" --none-found "--answered-by $ORD"; do
    rc=0
    err=$(HHS_ROOT="$TMP_ROOT/none" "$OWNER_Q" $flag "$Q" 2>&1) || rc=$?
    [ "$rc" -eq 4 ] && grep -q FAILED <<<"$err" && ! grep -qi 'none found' <<<"$err" || return 1
  done
  [ "$before" = "$(sum)" ]
}


check "--help exits 0, prints usage, leaves WAITING.md unchanged" test_help_long
check "-h exits 0, prints usage, leaves WAITING.md unchanged" test_help_short
check "question starting with '-' exits 2 with stderr, leaves WAITING.md unchanged" test_dash_question
check "--bogus exits 2 with stderr, leaves WAITING.md unchanged" test_bogus_flag
check "normal question appends one OPEN line" test_normal_question
check "--decide updates OPEN line to DECIDED" test_decide
check "--promise appends one OPEN line to PROMISES.md" test_promise
check "a question without an answer is refused once and shows the rule" test_refuses_once
check "--answered-by passes and does not open the question" test_answered_by
check "--answered-by an unknown rule adds nothing" test_answered_by_unknown
check "--none-found passes and opens the question" test_none_found
check "a failed lookup adds nothing and never says none found" test_failed_lookup

echo "SUMMARY: $pass/$((pass + fail)) passed"
[ "$fail" -eq 0 ]
