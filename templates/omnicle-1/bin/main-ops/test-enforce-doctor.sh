#!/bin/bash
# test-enforce-doctor.sh: tests enforce-doctor by breaking things on purpose in a throwaway copy.
# Run by hand. It prints PASS or FAIL for each case.
# Without it, the doctor could report that all is well when a protection is broken.
set -u
D=/opt/mdaai/hq
SELF=$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../.." && pwd)
DOC=$SELF/bin/main-ops/enforce-doctor
T=$(mktemp -d "${TMPDIR:-/tmp}/test-enforce.XXXXXX")
trap 'rm -rf "$T"' EXIT
C=$T/root
mkdir -p "$C/state/rules" "$C/state/autoland" "$C/state/inbox" "$C/state/main" "$C/state/workers" "$C/.htim" "$C/units"
rsync -a --exclude '*.bak*' --exclude '__pycache__' "$SELF/bin" "$C/"
cp -a "$D/.claude" "$C/"
[ -f "$SELF/.claude/settings.json" ] && cp -a "$SELF/.claude/settings.json" "$C/.claude/settings.json"
[ -f "$SELF/.claude/htim-worker-settings.json" ] && cp -a "$SELF/.claude/htim-worker-settings.json" "$C/.claude/htim-worker-settings.json"
cp -a "$D/state/rules/." "$C/state/rules/"
[ -f "$SELF/state/rules/TOOLS.tsv" ] && cp -a "$SELF/state/rules/TOOLS.tsv" "$C/state/rules/TOOLS.tsv"
: >"$C/state/inbox/inbox.tsv"
echo 0 >"$C/state/autoland/inbox.offset"
printf '# time\tsession\ttool\tlabel\tseconds\tmode\tstatus\n%s\tt\tBash\tx\t0.1\tfg\tok\n' "$(date -u +%FT%TZ)" >"$C/.htim/steps.tsv"
[ -f "$SELF/.htim/resources.tsv" ] && cp -a "$SELF/.htim/resources.tsv" "$C/.htim/resources.tsv"
export MDAAI_STATE_DIR=$C/state
export ENFORCE_UNIT_DIR=$C/units
: >"$C/units/mdaai-crunch-check.timer"
export ENFORCE_CRUNCH_TIMER=active
rsync -a --exclude '__pycache__' "$SELF/ops" "$SELF/setup" "$SELF/setup.example.toml" "$C/"
[ -f "$SELF/CLAUDE.md" ] && cp -a "$SELF/CLAUDE.md" "$C/CLAUDE.md"
mkdir -p "$T/tools-units"
export TOOLS_LIST_LIVE=$C TOOLS_LIST_UNITS=$T/tools-units
mkdir -p "$C/state/fleet" "$C/state/cards"
cp -a "$D/state/fleet/REGISTRY.md" "$C/state/fleet/"
[ -f "$D/state/fleet/registry.json" ] && cp -a "$D/state/fleet/registry.json" "$C/state/fleet/"
mkdir -p "$T/ssh"
if [ -r "$HOME/.ssh/config" ]; then cp -a "$HOME/.ssh/config" "$T/ssh/config"; else : >"$T/ssh/config"; fi
chmod 600 "$T/ssh/config"
export ADD_SSH_DIR=$T/ssh
while read -r _ m _; do
  [ -n "$m" ] && ADD_ROOT=$C ADD_SSH_DIR=$T/ssh ADD_SETTINGS="" ADD_NO_SYNC=1 python3 -I "$C/ops/newhost/places" remove "$m" >/dev/null 2>&1 || true
done < <(ADD_ROOT=$C ADD_SSH_DIR=$T/ssh ADD_SETTINGS="" python3 -I "$C/ops/newhost/places" check 2>/dev/null | grep '^RED ' || true)
printf 'host\trepo\n' >"$C/state/fleet/WORKTREES.tsv"
export ENFORCE_WTINV_TIMER=active
[ -f "$SELF/state/rules/PAUSED-UNITS.tsv" ] && cp -a "$SELF/state/rules/PAUSED-UNITS.tsv" "$C/state/rules/"
export ENFORCE_PAUSED_STATE=
printf '# card-ledger\nid\tstate\tage\tlane\towner\twaiting\tevidence\nX9999-CARD64261\tLANDED\t1h\t?\t-\t0\tx\n' >"$C/state/cards/LEDGER.tsv"
: >"$C/state/cards/CARDS.tsv"
export ENFORCE_RUNNING=""
LR=$T/lr
git init -q -b main "$LR" && (cd "$LR" && git config user.email t@t && git config user.name t &&
  export GIT_COMMITTER_DATE="$(date -d '3 hours ago' -R)" GIT_AUTHOR_DATE="$(date -d '3 hours ago' -R)" &&
  echo a >a && git add a && git commit -qm a && git branch card/X9999-CARD3722 && echo b >b && git add b && git commit -qm b) && rm -rf "$LR/.git/logs"
mkdir -p "$T/fakebin" && printf '#!/bin/sh\necho 1\n' >"$T/fakebin/pgrep" && chmod +x "$T/fakebin/pgrep"
export PATH=$T/fakebin:$PATH
pass=0 n=0
doc() { "$DOC" --root "$C" "$@" 2>&1; }
case_() {
  local item=$1 file=$2 snip=$3
  shift 3
  n=$((n + 1))
  local bak=$T/bak.$n
  [ -e "$C/$file" ] && cp -a "$C/$file" "$bak"
  (cd "$C" && eval "$snip")
  local out
  out=$(doc --only "$item" "$@")
  if grep -qE "^FAIL +$item " <<<"$out"; then
    if [ -e "$bak" ]; then cp -a "$bak" "$C/$file"; else rm -rf "${C:?}/$file"; fi
    out=$(doc --only "$item" "$@")
    if grep -qE "^OK +$item " <<<"$out"; then
      pass=$((pass + 1))
      echo "PASS $item ($file) named when off, green when restored"
    else
      echo "FAIL $item restore not green: $(grep -E "^[A-Z]+ +$item " <<<"$out" | head -1)"
    fi
  else
    echo "FAIL $item tamper of $file NOT named: $(grep -E "^[A-Z]+ +$item " <<<"$out" | head -1)"
    if [ -e "$bak" ]; then cp -a "$bak" "$C/$file"; else rm -rf "${C:?}/$file"; fi
  fi
}
command -v htim >/dev/null || {
  echo "SKIP htim, the time keeping command, is not installed (setup/mdaai-setup apply tools): without it the doctor is red by design"
  exit 77
}
NA=--no-activity
out=$(doc $NA)
grep -q "^enforce-doctor: GREEN" <<<"$out" && echo "PASS copy green before tampering" || {
  echo "FAIL copy not green before tampering:"
  grep "^FAIL" <<<"$out"; exit 1
}
case_ a1 .claude/settings.json "python3 -c \"import json;p='.claude/settings.json';d=json.load(open(p));[m.__setitem__('hooks',[h for h in m['hooks'] if 'holy-time' not in h['command']]) for ms in d['hooks'].values() for m in ms];json.dump(d,open(p,'w'))\"" $NA
case_ a1 bin/main-ops/claude-worker.sh "sed -i 's/\\\\\$HTIMSET //' bin/main-ops/claude-worker.sh; sed -i 's/HTIMSET/HSET/g' bin/main-ops/claude-worker.sh" $NA
TD=$T/transcripts SLUG=${C//\//-}
mkdir -p "$TD/$SLUG"
export HTIM_TRANSCRIPT_DIR=$TD
tl() { printf '{"type":"%s","timestamp":"%s","message":{"content":%s}}\n' "$1" "$(date -u -d "$2" +%FT%T.000Z)" "$3"; }
tl assistant now '[{"type":"tool_use","name":"Bash"}]' >"$TD/$SLUG/busy.jsonl"
case_ a2 .htim/steps.tsv "touch -d '2 hours ago' .htim/steps.tsv; printf '#!/bin/sh\necho 1\n' >\"$T/pgrep\"; chmod +x \"$T/pgrep\""
rm -f "$TD/$SLUG/busy.jsonl"
a2case() {
  n=$((n + 1))
  touch -d '2 hours ago' "$C/.htim/steps.tsv"
  local o
  o=$(doc --only a2 | grep -E "^$2 +a2 ")
  touch "$C/.htim/steps.tsv"
  if [ -n "$o" ]; then
    pass=$((pass + 1))
    echo "PASS a2 $1 -> $2"
  else echo "FAIL a2 $1 expected $2"; fi
}
tl assistant now '[{"type":"text","text":"hi"}]' >"$TD/$SLUG/idle.jsonl"
tl user now '[{"type":"tool_result"}]' >>"$TD/$SLUG/idle.jsonl"
a2case "transcript with only text/user entries" WARN
tl assistant "3 hours ago" '[{"type":"tool_use","name":"Bash"}]' >"$TD/$SLUG/idle.jsonl"
touch -d '3 hours ago' "$TD/$SLUG/idle.jsonl"
a2case "transcript older than steps" WARN
tl assistant now '[{"type":"tool_use","name":"Bash"}]' >"$TD/$SLUG/busy.jsonl"
a2case "transcript with tool_use after steps" FAIL
n=$((n + 1))
touch "$C/.htim/steps.tsv"
if doc --only a2 | grep -qE "^OK +a2 "; then
  pass=$((pass + 1))
  echo "PASS a2 fresh steps -> ok"
else echo "FAIL a2 fresh steps not ok"; fi
rm -f "$TD/$SLUG"/*.jsonl

case_ a3 .claude/settings.json "sed -i 's#bin/gate/ctx-gate.py#bin/gate/ctx-gone.py#g' .claude/settings.json" $NA
case_ b1 bin/main-ops/cut-trigger "echo '  claude -p --model sonnet \"cut cards\"' >>bin/main-ops/cut-trigger" $NA
case_ b2 bin/main-ops/claude-worker.sh "sed -i '/cutgate.py modelcheck/d' bin/main-ops/claude-worker.sh" $NA
case_ c bin/main-ops/claude-worker.sh "sed -i 's/dupcheck/dupchk/g' bin/main-ops/claude-worker.sh" $NA
case_ d1 bin/main-ops/autoland "rm bin/main-ops/autoland" $NA
case_ d2 state/autoland/STUCK1.json "printf '{\"id\":\"STUCK1\",\"step\":\"judge\",\"job\":null}' >state/autoland/STUCK1.json; touch -d '2 hours ago' state/autoland/STUCK1.json"
case_ e1 bin/main-ops/claude-worker.sh "sed -i 's/cutgate.py modelcheck/cutgate.py modelchk/g' bin/main-ops/claude-worker.sh" $NA
case_ e2 bin/main-ops/cutgate.py "python3 - <<'P'
p='bin/main-ops/cutgate.py'; s=open(p).read(); s=s.replace('def trigger_state(now=None, projects=None):','def trigger_state(now=None, projects=None):\n    return True, \"tampered\"\n\ndef _old_trigger_state(now=None, projects=None):',1); open(p,'w').write(s)
P" $NA
case_ e3 units/mdaai-orch.service "printf '[Service]\nExecStart=/opt/mdaai/hq/bin/main-ops/claude-worker.sh W9-FORCH claude-fable-5-2 b.md\n' >units/mdaai-orch.service" $NA
case_ f bin/main-ops/ci-local "sed -i 's/qwait/qw_it/g; s/fair-yield/fair-yld/g' bin/main-ops/ci-local" $NA
case_ h1 bin/main-ops/claude-worker.sh "sed -i 's/fablegate/fablegone/g' bin/main-ops/claude-worker.sh" $NA
case_ h2 bin/main-ops/fablegate.py "python3 - <<'P'
p='bin/main-ops/fablegate.py'; s=open(p).read(); s=s.replace('def check(cid, model, kind=\"cli\", now=None):','def check(cid, model, kind=\"cli\", now=None):\n    return 0, \"tampered\"\n\ndef _old_check(cid, model, kind=\"cli\", now=None):',1); open(p,'w').write(s)
P" $NA
case_ h3 bin/main-ops/autoland "sed -i 's/r\[\"wt\"\], tier\([,)]\)/r[\"wt\"], \"claude-fable-5-2\"\1/' bin/main-ops/autoland" $NA
printf '\nF98. probe\n  GUARD: bin/main-ops/cutgate.py\n' >>"$C/state/rules/FACTORY.md"
case_ i state/rules/FACTORY.md "printf '\nF99. probe\n  GUARD: bin/main-ops/no-such-guard.sh\n' >>state/rules/FACTORY.md" $NA
case_ j1 bin/main-ops/zz-gate "printf '#!/bin/bash\\ntimeout 1800 npm test\\n' >bin/main-ops/zz-gate" $NA
case_ j1 bin/main-ops/mdaai-commit "sed -i 's/timeout-lint/timeout-lnt/g' bin/main-ops/mdaai-commit" $NA
case_ j2 state/main/live-repos.tsv "printf '%s\\tmain\\n' '$LR' >state/main/live-repos.tsv" $NA
mk42() {
  local r=$1
  git init -q -b main "$r" && (cd "$r" && git config user.email t@t && git config user.name t &&
    GIT_COMMITTER_DATE="$(date -d '6 hours ago' -R)" GIT_AUTHOR_DATE="$(date -d '6 hours ago' -R)" git commit -q --allow-empty -m base &&
    GIT_COMMITTER_DATE="$(date -d "$2" -R)" git branch card/W42-X)
  printf 'id\tstate\tage\tlane\towner\twaiting\tevidence\nW42-X\t%s\t%s\t?\t-\t0\tx\nW42-X-R2\tLANDED\t1h\t?\t-\t0\tx\n' "$3" "${4:-1h}" >"$T/ledger42"
}
j2_42() {
  n=$((n + 1))
  printf '%s\tmain\n' "$2" >"$C/state/main/live-repos.tsv"
  local o
  o=$(ENFORCE_LEDGER=$T/ledger42 doc --only j2 $NA | grep -E "^[A-Z]+ +j2 " | head -1)
  if [[ $o == "${3^^}"* ]]; then
    pass=$((pass + 1))
    echo "PASS j2 $1"
  else echo "FAIL j2 $1: $o"; fi
}
mk42 "$T/r42a" now LANDED
j2_42 "fresh branch (made now) at 6 h old base = ok" "$T/r42a" ok
mk42 "$T/r42b" "3 hours ago" LAUNCHED
j2_42 "LAUNCHED card branch made 3 h ago = ok" "$T/r42b" ok
mk42 "$T/r42c" "3 hours ago" LANDED
j2_42 "merged branch made 3 h ago, LANDED, no unit = fail" "$T/r42c" fail
mk42 "$T/r123a" "3 hours ago" HOLD 30h
j2_42 "merged 3 h ago, HOLD age 30h = fail" "$T/r123a" fail
mk42 "$T/r123b" "3 hours ago" HOLD 2h
j2_42 "merged 3 h ago, HOLD age 2h = ok" "$T/r123b" ok
mk42 "$T/r123c" "3 hours ago" LAUNCHED 5d
j2_42 "LAUNCHED age 5d = ok" "$T/r123c" ok
mk42 "$T/r123d" "3 hours ago" LANDED
ENFORCE_BG_UNITS="mdaai-bg-W42-X-R2-alci1.service" j2_42 "other card X-R2 bg unit does not keep X live = fail" "$T/r123d" fail
ENFORCE_BG_UNITS="mdaai-bg-W42-X-alci1.service" j2_42 "own bg unit keeps card live = ok" "$T/r123d" ok
rm -f "$C/state/main/live-repos.tsv"
case_ j3 state/cards/LEDGER.tsv "printf 'X9999-CARD0129\\tLOST\\t2h\\t?\\t-\\t1\\tlaunch trace\\n' >>state/cards/LEDGER.tsv" $NA
case_ j3 state/cards/CARDS.tsv "printf 'NL-X1\\tnightlane\\tr\\tB1\\tf\\topen\\t2026-01-01 10:00:00\\n' >state/cards/CARDS.tsv" $NA
j3_198() {
  local lbl=$1 exp=$2 sub=$3; shift 3
  n=$((n + 1))
  local o
  o=$("$@" 2>&1 | grep -E "^[A-Z]+ +j3 " | head -1)
  if [[ $o == "$exp"* ]] && [[ -z $sub || $o == *"$sub"* ]]; then
    pass=$((pass + 1))
    echo "PASS j3 $lbl"
  else echo "FAIL j3 $lbl (want $exp '$sub'): $o"; fi
}
cp -a "$C/state/cards/LEDGER.tsv" "$T/led198.keep"
LT_NOW=$(TZ=${TZ:-UTC} date '+%Y-%m-%d %H:%M:%S')
LT_OLD=$(TZ=${TZ:-UTC} date -d '-20 min' '+%Y-%m-%d %H:%M:%S')
LT_M30=$(TZ=${TZ:-UTC} date -d '-30 min' '+%Y-%m-%d %H:%M:%S')
touch -d '-10 min' "$C/state/cards/LEDGER.tsv"
printf 'NL-NEW1\tnightlane\tr\tB1\tf\topen\t%s\n' "$LT_NOW" >"$C/state/cards/CARDS.tsv"
j3_198 "(a) fresh open row newer than ledger mtime = ok" OK "NL-NEW1" "$DOC" --root "$C" --only j3 $NA
j3_198 "(d1) fresh open row under TZ=UTC = ok" OK "NL-NEW1" env TZ=UTC "$DOC" --root "$C" --only j3 $NA
j3_198 "(d2) fresh open row under TZ unset = ok" OK "NL-NEW1" env -u TZ "$DOC" --root "$C" --only j3 $NA
printf 'NL-NEW1\tnightlane\tr\tB1\tf\topen\t%s\n' "$LT_OLD" >"$C/state/cards/CARDS.tsv"
j3_198 "(b) open row older than ledger mtime = fail" FAIL "NL-NEW1=open-not-in-ledger" "$DOC" --root "$C" --only j3 $NA
printf 'NL-NEW1\tnightlane\tr\tB1\tf\topen\t%s\n' "$LT_NOW" >"$C/state/cards/CARDS.tsv"
printf 'X9999-CARD0129\tLOST\t2h\t?\t-\t1\tlaunch trace\n' >>"$C/state/cards/LEDGER.tsv"
touch -d '-10 min' "$C/state/cards/LEDGER.tsv"
j3_198 "(c) LOST ledger row + fresh unledgered row = fail" FAIL "X9999-CARD0129=LOST" "$DOC" --root "$C" --only j3 $NA
cp -a "$T/led198.keep" "$C/state/cards/LEDGER.tsv"
touch "$C/state/cards/LEDGER.tsv"
printf 'NL-TZ1\tnightlane\tr\tB1\tf\topen\t%s\n' "$LT_M30" >"$C/state/cards/CARDS.tsv"
j3_198 "(d3) row 30m older in local time (newer if read as UTC) under TZ=UTC = fail" FAIL "NL-TZ1=open-not-in-ledger" env TZ=UTC "$DOC" --root "$C" --only j3 $NA
j3_198 "(d4) row 30m older in local time (newer if read as UTC) under TZ unset = fail" FAIL "NL-TZ1=open-not-in-ledger" env -u TZ "$DOC" --root "$C" --only j3 $NA
printf 'NL-BAD1\tnightlane\tr\tB1\tf\topen\tnot-a-date\n' >"$C/state/cards/CARDS.tsv"
j3_198 "(e) unparsable stamp = fail" FAIL "NL-BAD1=open-not-in-ledger" "$DOC" --root "$C" --only j3 $NA
printf 'NL-BAD2\tnightlane\tr\tB1\tf\topen\n' >"$C/state/cards/CARDS.tsv"
j3_198 "(f) missing stamp = fail" FAIL "NL-BAD2=open-not-in-ledger" "$DOC" --root "$C" --only j3 $NA
: >"$C/state/cards/CARDS.tsv"
cp -a "$T/led198.keep" "$C/state/cards/LEDGER.tsv"
touch "$C/state/cards/LEDGER.tsv"
case_ j5 bin/main-ops/autoland "sed -i 's/def ci_line/def ci_lin/' bin/main-ops/autoland" $NA
out=$(doc $NA)
grep -q "^enforce-doctor: GREEN" <<<"$out" && echo "PASS copy green after all restores" || echo "FAIL copy not green after restores: $(grep ^FAIL <<<"$out" | head -3)"
case_ k1 state/rules/PROCESS-IMPROVEMENTS.md "printf '\\n## PI-99 TEST (OPEN, 01.01)\\nGuard: MISSING -> nobody\\n' >>state/rules/PROCESS-IMPROVEMENTS.md" $NA
case_ l1 .claude/settings.json "sed -i 's#bin/gate/tree-reuse-guard.py#bin/gate/tree-gone.py#g' .claude/settings.json" $NA
case_ l1 bin/main-ops/bg "sed -i 's#tree-reuse-guard.py#tree-gone.py#g' bin/main-ops/bg" $NA
case_ m1 bin/main-ops/claude-worker.sh "sed -i 's#hot-loop-guard.py#hot-gone.py#g' bin/main-ops/claude-worker.sh" $NA
CW=bin/main-ops/claude-worker.sh
for sub in "j5 launchcheck" "k2 datasafe"; do
  it=${sub% *}
  sb=${sub#* }
  case_ $it $CW "sed -i -E '/python3 .*cutgate\.py\}?\" +$sb/d' $CW" $NA
  case_ $it $CW "sed -i -E 's/^(.*python3 .*cutgate\.py\}?\" +$sb.*)\$/# \\1/' $CW" $NA
  case_ $it $CW "sed -i -E 's/^(.*python3 .*cutgate\.py\}?\" +$sb.*)\$/: # \\1/' $CW" $NA
  case_ $it $CW "sed -i -E 's/^(.*)python3 .*cutgate\.py\}?\" +$sb.*\$/\\1echo \"cutgate.py $sb\"/' $CW" $NA
  n=$((n + 1))
  cp -a "$C/$CW" "$T/cw.keep"
  sed -i -E 's#"\$\{CUTGATE_PY:-([^}]*)\}"#\1#' "$C/$CW"
  o=$(doc --only "$it" $NA | grep -E "^[A-Z]+ +$it " | head -1)
  cp -a "$T/cw.keep" "$C/$CW"
  if [[ $o == OK* ]]; then
    pass=$((pass + 1))
    echo "PASS $it literal-path $sb call accepted"
  else echo "FAIL $it literal-path call: $o"; fi
done
n=$((n + 1))
o=$(doc --only j5 $NA | grep -E "^OK +j5 ")
o2=$(doc --only k2 $NA | grep -E "^OK +k2 ")
if [ -n "$o" ] && [ -n "$o2" ]; then
  pass=$((pass + 1))
  echo "PASS current claude-worker.sh: j5 and k2 ok"
else echo "FAIL current claude-worker.sh j5/k2 not ok: $o | $o2"; fi
mkdir -p "$T/a4bin" && printf '#!/bin/sh\nexit 0\n' >"$T/a4bin/htim" && chmod +x "$T/a4bin/htim"
n=$((n + 1))
o=$(ENFORCE_UNIT_PATH="$T/a4bin:/usr/bin" doc --only a4 $NA | grep -E "^OK +a4 ")
if [[ $o == *"$T/a4bin/htim"* ]]; then
  pass=$((pass + 1))
  echo "PASS a4 ok when the unit PATH resolves htim"
else echo "FAIL a4 ok case: $o"; fi
n=$((n + 1))
cp -a "$C/bin/main-ops/htim" "$T/htim.keep"
rm -f "$C/bin/main-ops/htim"
o=$(ENFORCE_UNIT_PATH="/nonexistent-a4" doc --only a4 $NA | grep -E "^FAIL +a4 ")
cp -a "$T/htim.keep" "$C/bin/main-ops/htim"
if [[ $o == *"htim not found on the unit PATH"* ]]; then
  pass=$((pass + 1))
  echo "PASS a4 fails with a clear message when htim does not resolve"
else echo "FAIL a4 fail case: $o"; fi
cp -a "$C/state/rules/MODE" "$T/mode.keep"
printf 'MODE=CRUNCH\n' >"$C/state/rules/MODE"
case_ t1 units/mdaai-crunch-check.timer "rm units/mdaai-crunch-check.timer" $NA
mkdir -p "$C/state/out/crunch-check"
H=$C/state/out/crunch-check/history.tsv
t1_() {
  n=$((n + 1))
  printf 'MODE=%s\n' "${6:-CRUNCH}" >"$C/state/rules/MODE"
  : >"$H"
  touch -d "$3 min ago" "$C/state/rules/MODE" "$C/units/mdaai-crunch-check.timer"
  touch -d "$4 min ago" "$H"
  o=$(ENFORCE_CRUNCH_TIMER=$5 doc --only t1 $NA | grep -E "^[A-Z]+ +t1 " | head -1)
  if [[ $o == "$2 "* ]]; then
    pass=$((pass + 1))
    echo "PASS t1 $1"
  else echo "FAIL t1 $1: $o"; fi
}
t1_ "looked 40 min ago = ok" OK 600 40 active
t1_ "silent for 50 min = fail" FAIL 600 50 active
t1_ "timer not active = fail" FAIL 600 1 inactive
t1_ "just installed, no look yet = ok" OK 1 600 active
t1_ "no crunch mode = ok" OK 600 600 inactive EFFICIENCY
cp -a "$T/mode.keep" "$C/state/rules/MODE"
rm -rf "$C/state/out/crunch-check"
touch "$C/units/mdaai-crunch-check.timer"
case_ x1 bin/main-ops/tools-list "rm bin/main-ops/tools-list" $NA
case_ x1 state/rules/TOOLS.tsv "rm state/rules/TOOLS.tsv" $NA
case_ x1 bin/main-ops/zz-forgot "printf '#!/bin/sh\necho hi\n' >bin/main-ops/zz-forgot && chmod +x bin/main-ops/zz-forgot" $NA
case_ x2 bin/main-ops/hold-check "rm bin/main-ops/hold-check" $NA
case_ x2 state/autoland/ZZ-OVERDUE.hold "printf 'waiting\nHOLD-UNTIL: 2020-01-01\n' >state/autoland/ZZ-OVERDUE.hold" $NA
case_ y1 ops/newhost/places "rm ops/newhost/places" $NA
mkdir -p "$T/secrets" && : >"$T/secrets/console-box1.env"
sed "s|^secrets = .*|secrets = \"$T/secrets\"|" "$C/ops/newhost/settings.example.toml" >"$C/ops/newhost/settings.toml"
sed '/^\[queue\]/,/^address/s/^address = ""/address = "192.0.2.10"/' "$C/setup.example.toml" >"$C/setup.toml"
python3 -I - >"$T/facts" <<'PY'
import json
line = "NodeName=box1 NodeAddr=192.0.2.40 CPUs=30 SocketsPerBoard=1 CoresPerSocket=30 ThreadsPerCore=1 CoreSpecCount=7"
line += " RealMemory=125000 MemSpecLimit=31250 Gres=disk:4 Feature=ssd State=UNKNOWN"
f = dict(name="box1", kind="debian", role="tests", address="192.0.2.40", host_address="192.0.2.40", hardware="made up")
f |= dict(queue_line=line, tag="box", work="/opt/mdaai/work", work_gb=500, threads=28, checks=4, speed="1.0", date="01.01.2030")
print(json.dumps(f | dict(what="a machine of this test", caps=dict(cache=100, eph=100, sccache=50))))
PY
ADD_ROOT=$C ADD_NO_SYNC=1 python3 -I "$C/ops/newhost/places" write --facts "$T/facts" >"$T/places" 2>&1 || cat "$T/places"
case_ y1 state/rules/CI-CAPACITY "sed -i '/^box1 /d' state/rules/CI-CAPACITY" $NA
case_ y1 state/fleet/registry.json "printf '{bad' >state/fleet/registry.json" $NA
AL_T=$T/al_rows2
mkdir -p "$AL_T/root/state"/{workers,jobs,autoland,inbox,main} "$AL_T/wts" "$AL_T/disk" "$AL_T/fixout"
mkdir -m 700 "$AL_T/shm"
: >"$AL_T/active"
: >"$AL_T/launches"
printf 'MemAvailable:   30000000 kB\n' >"$AL_T/meminfo"
printf '#!/bin/sh\necho "$1 $2" >>"%s/launches"\necho "LAUNCHED $1 pid=1"\n' "$AL_T" >"$AL_T/worker"
chmod +x "$AL_T/worker"
git init -q -b main "$AL_T/MDAAI-HQ"
git -C "$AL_T/MDAAI-HQ" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
git init -q -b main "$AL_T/other"
git -C "$AL_T/other" -c user.name=t -c user.email=t@t commit -q --allow-empty -m init
al_out=$(
  AUTOLAND_ROOT=$AL_T/root AUTOLAND_WORKTREES=$AL_T/wts AUTOLAND_WORKER=$AL_T/worker \
    AUTOLAND_ACTIVE=$AL_T/active AUTOLAND_SCRATCH_ROOT=$AL_T/disk AUTOLAND_FIXOUT_BASE=$AL_T/fixout \
    SCRATCH_DIR_ROOT=$AL_T/shm SCRATCH_DIR_MEMINFO=$AL_T/meminfo \
    python3 -I - "$SELF/bin/main-ops" "$AL_T" <<'PY' 2>&1
import importlib.machinery, importlib.util, os, sys
from pathlib import Path

mo, al_t = Path(sys.argv[1]), Path(sys.argv[2])
sys.path.insert(0, str(mo))
loader = importlib.machinery.SourceFileLoader("al_rows2", str(mo / "autoland"))
spec = importlib.util.spec_from_loader("al_rows2", loader)
al = importlib.util.module_from_spec(spec)
sys.modules["al_rows2"] = al
sys.argv = ["autoland"]
loader.exec_module(al)

wdir = al_t / "root/state/workers"
cdir = al_t / "root/state/jobs"
mdaai = str(al_t / "MDAAI-HQ")
other = str(al_t / "other")

(wdir / "W9999-CARD6458.brief.md").write_text(
    "# W9999-CARD6458 (gemini-c-high, wall 30) test\n"
    "ROLE: worker\nLANE: extlane\nTIER: sol-high (WHY: extlane card, Gemini neon)\n"
    "FILES: a.txt\nTEST: cd /old/wt && true\n"
)
(cdir / "W9999-CARD6458.after.md").write_text("BAD: fix a.txt\n")
d = {"repo": mdaai, "train": "AB-MDAAI-HQ-0001"}
e = {"id": "W9999-CARD6458", "merge": "a" * 40, "tip": "b" * 40}
mark = {"root": "W9999-CARD6458", "round": 1}
gb = al.after_fix_brief("W9999-CARD74961", d, e, mark, str(al_t / "wts/W9999-CARD74961"))
(wdir / "W9999-CARD74961.brief.md").write_text(gb)
al.s_after_fix({"id": "W9999-CARD74961", "wt": str(al_t / "wts/W9999-CARD74961"), "repo": mdaai, "base": "main", "n": {}, "path": []})
g_lines = gb.splitlines()
launches = (al_t / "launches").read_text().splitlines()
ok_5a = (
    g_lines[0].startswith("# W9999-CARD74961 (gemini-c-high) ")
    and "LANE: extlane" in g_lines
    and "LANE: claude-cli" not in g_lines
    and "TIER: sol-high (WHY: extlane card, Gemini neon)" in g_lines
    and "W9999-CARD74961-AF1 gemini-c-high" in launches
)
print("CASE 5a", "OK" if ok_5a else "FAIL", g_lines[0], "|", launches)

(wdir / "W9999-CARD0834.brief.md").write_text(
    "# W9999-CARD0834 (sonnet, wall 30) test\nROLE: worker\nFILES: b.txt\n"
)
(cdir / "W9999-CARD0834.after.md").write_text("BAD: fix b.txt\n")
e2 = {"id": "W9999-CARD0834", "merge": "c" * 40, "tip": "d" * 40}
mark2 = {"root": "W9999-CARD0834", "round": 1}
nb = al.after_fix_brief("W9999-CARD76521", d, e2, mark2, str(al_t / "wts/W9999-CARD76521"))
(wdir / "W9999-CARD76521.brief.md").write_text(nb)
al.s_after_fix({"id": "W9999-CARD76521", "wt": str(al_t / "wts/W9999-CARD76521"), "repo": mdaai, "base": "main", "n": {}, "path": []})
n_lines = nb.splitlines()
launches = (al_t / "launches").read_text().splitlines()
ok_5b = (
    n_lines[0].startswith("# W9999-CARD76521 (opus) ")
    and "LANE: claude-cli" in n_lines
    and not any(l.startswith("TIER:") for l in n_lines)
    and "W9999-CARD76521-AF1 opus" in launches
)
print("CASE 5b", "OK" if ok_5b else "FAIL", n_lines[0], "|", launches)

shm = (al_t / "shm").resolve()
disk = (al_t / "disk").resolve()
d1 = al.land_scratch_make("W9999-CARD31081", mdaai)
note1 = shm / ".jobs" / (d1.name + ".json")
ok_3a = d1.resolve().parent == shm and d1.is_dir() and note1.is_file()
al.land_scratch_drop(d1)
ok_3a = ok_3a and not d1.exists() and not note1.exists()
print("CASE 3a", "OK" if ok_3a else "FAIL", d1)

d2 = al.land_scratch_make("W9999-CARD31082", other)
ok_3b = d2.resolve().parent == disk / "W9999-CARD31082" and d2.name.startswith(".run-") and d2.is_dir()
al.land_scratch_drop(d2)
ok_3b = ok_3b and not d2.exists()
print("CASE 3b", "OK" if ok_3b else "FAIL", d2)

os.environ["SCRATCH_DIR_OFF"] = "1"
d3 = al.land_scratch_make("W9999-CARD31083", mdaai)
os.environ.pop("SCRATCH_DIR_OFF", None)
ok_3c = d3.resolve().parent == disk / "W9999-CARD31083" and d3.name.startswith(".run-")
al.land_scratch_drop(d3)
ok_3c = ok_3c and not d3.exists()
print("CASE 3c", "OK" if ok_3c else "FAIL", d3)

os.environ["AUTOLAND_SCRATCH_DIR"] = str(al_t / "no-such-scratch-dir")
d4 = al.land_scratch_make("W9999-CARD31084", mdaai)
os.environ.pop("AUTOLAND_SCRATCH_DIR", None)
ok_3d = d4.resolve().parent == disk / "W9999-CARD31084" and d4.name.startswith(".run-")
al.land_scratch_drop(d4)
ok_3d = ok_3d and not d4.exists()
print("CASE 3d", "OK" if ok_3d else "FAIL", d4)
PY
)
for cid in 5a 5b 3a 3b 3c 3d; do
  n=$((n + 1))
  line=$(grep "^CASE $cid " <<<"$al_out" | head -1)
  if [[ $line == "CASE $cid OK"* ]]; then
    pass=$((pass + 1))
    echo "PASS autoland-$cid"
  else
    echo "FAIL autoland-$cid: ${line:-$al_out}"
  fi
done
echo "tamper=$pass/$n"
[ "$pass" = "$n" ]
