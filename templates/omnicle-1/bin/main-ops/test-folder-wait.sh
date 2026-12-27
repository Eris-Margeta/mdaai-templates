#!/bin/bash
# test-folder-wait.sh
set -u
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/folder-wait.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT
FW=$HERE/folder-wait
export MDAAI_STATE_DIR=$T/state CARD_WORKTREE_BASE=$T/wt WORKTREE_CAP_FILE=$T/cap CARD_LEDGER=$T/ledger.tsv
export HTIM_STEP=1 NEW_TREE_OK="folder-wait test" EXAMPLELIB_PLACES=$T/places.json
export FOLDER_WAIT_REAP=$T/reap FOLDER_WAIT_WORKER=$T/worker FOLDER_WAIT_SYSTEMCTL=$T/systemctl
mkdir -p "$T/state/workers" "$T/state/inbox" "$T/wt"
REPO=$T/repo
git init -q "$REPO" && git -C "$REPO" -c user.name=t -c user.email=t@t commit -q --allow-empty -m base || exit 1
echo "$REPO 1" >"$T/cap"
echo '{}' >"$T/places.json"
: >"$T/ledger.tsv"
cat >"$T/reap" <<EOF
#!/bin/bash
echo run >>$T/reaps
[ -e $T/reap-fails ] && exit 1
for d in \$(cat $T/finished 2>/dev/null); do git -C $REPO worktree remove --force $T/wt/\$d && git -C $REPO branch -q -D card/\$d; done
rm -f $T/finished
EOF
cat >"$T/worker" <<EOF
#!/bin/bash
echo "\$1 \$2 \$3 \$4" >>$T/launches
: >$T/state/workers/\$1.run.sh
echo "LAUNCHED \$1"
EOF
cat >"$T/systemctl" <<EOF
#!/bin/bash
[ -e $T/systemctl-fails ] && { echo "Failed to connect to bus" >&2; exit 1; }
cat $T/active 2>/dev/null
exit 0
EOF
chmod +x "$T/reap" "$T/worker" "$T/systemctl"
LIST=$T/state/cards/FOLDER-WAIT.tsv
INBOX=$T/state/inbox/inbox.tsv
fails=0
ok() {
  local n=$1
  shift
  if "$@" >/dev/null 2>&1; then echo "PASS $n"; else
    echo "FAIL $n"
    fails=$((fails + 1))
  fi
}
no() { ! "$@"; }
count() {
  local n
  n=$(grep -c -- "$1" "$2" 2>/dev/null)
  echo "${n:-0}"
}
is() { [ "$1" = "$2" ]; }
brief() { echo "# $1" >"$T/state/workers/$1.brief.md"; }
refusal() { "$HERE/card-worktree" "$REPO" "$1" 2>&1; }
reset() { rm -f "$LIST" "$INBOX" "$T/launches" "$T/active" "$T/finished" "$T/reaps"; }

"$HERE/card-worktree" "$REPO" OLD1 >/dev/null 2>&1 || {
  echo "FAIL setup worktree"; exit 1
}
out=$(refusal C1)
ok "real card-worktree refuses for the limit" grep -q 'has 1 worktrees (cap 1)' <<<"$out"

brief C1
brief C2
"$FW" add C1 "$REPO" sonnet <<<"$out" >/dev/null 2>&1
ok "limit refusal enters the list" is "$(count '^C1	' "$LIST")" 1
"$FW" add C1 "$REPO" sonnet <<<"$out" >/dev/null 2>&1
ok "same card is listed once" is "$(count '^C1	' "$LIST")" 1
for other in "REFUSED card-worktree: $T/wt/X already exists" \
  "REFUSED card-worktree: WHY:LOAD host is loaded" \
  "REFUSED card-worktree: git worktree add failed: fatal: has 40 worktrees (cap 40)" \
  "has 1 worktrees (cap 1)" \
  "REFUSED card-worktree: /other/repo has 1 worktrees (cap 1). Reap first: bin/main-ops/wt-reap  | 5 oldest terminal: none"; do
  "$FW" add CX "$REPO" sonnet <<<"$other" >/dev/null 2>&1
done
ok "any other refusal never enters the list" is "$(count '^CX	' "$LIST")" 0

sleep 1
"$FW" add C2 "$REPO" haiku <<<"$(refusal C2)" >/dev/null 2>&1
"$FW" pass >/dev/null 2>&1
ok "no free folder: nothing starts" is "$(count . "$T/launches")" 0
ok "the reaper ran before counting" is "$(count run "$T/reaps")" 1
ok "folder-wait deletes no folder itself" test -d "$T/wt/OLD1"

echo OLD1 >"$T/finished"
"$FW" pass >/dev/null 2>&1
ok "freed folder: oldest card starts on the next pass" grep -qx "C1 sonnet $T/state/workers/C1.brief.md $T/wt/C1" "$T/launches"
ok "one start per pass and repo" is "$(count . "$T/launches")" 1
ok "started card left the list" is "$(count '^C1	' "$LIST")" 0
echo C1 >"$T/finished"
"$FW" pass >/dev/null 2>&1
ok "second card starts after the first" is "$(cut -d' ' -f1 "$T/launches" | tr '\n' ' ')" "C1 C2 "

reset
git -C "$REPO" worktree remove --force "$T/wt/C2"
brief R1
brief R2
printf 'R1\t%s\tsonnet\t2026-01-01 00:00:00\t-\nR2\t%s\tsonnet\t2026-01-02 00:00:00\t-\n' "$REPO" "$REPO" >"$LIST"
echo "mdaai-w-R1.service loaded active running x" >"$T/active"
"$FW" pass >/dev/null 2>&1
ok "a running card is not started twice" is "$(count '^R1 ' "$T/launches")" 0
ok "the next card takes the folder" is "$(count '^R2 ' "$T/launches")" 1

reset
git -C "$REPO" worktree remove --force "$T/wt/R2"
"$HERE/card-worktree" "$REPO" OLD2 >/dev/null 2>&1
printf 'OLD2\tDONE\n' >"$T/ledger.tsv"
printf 'W1\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
"$FW" pass >/dev/null 2>&1
"$FW" pass >/dev/null 2>&1
ok "over 60 minutes: exactly one inbox line" is "$(count 'W1' "$INBOX")" 1
ok "the card still waits" is "$(count '^W1	' "$LIST")" 1

touch "$T/systemctl-fails"
git -C "$REPO" worktree remove --force "$T/wt/OLD2"
"$FW" pass >/dev/null 2>&1
ok "systemctl unreadable: nonzero" is "$?" 1
ok "systemctl unreadable: nothing starts" is "$(count . "$T/launches")" 0
ok "systemctl unreadable: alarm" grep -q 'FOLDER-WAIT-ALARM' "$INBOX"
rm -f "$T/systemctl-fails"

reset
printf 'garbage line\n' >"$LIST"
"$FW" pass >/dev/null 2>&1
ok "bad list: nonzero" is "$?" 1
"$FW" pass >/dev/null 2>&1
ok "bad list: one alarm" is "$(count 'FOLDER-WAIT-ALARM' "$INBOX")" 1
ok "bad list is left as it was" grep -qx 'garbage line' "$LIST"

reset
printf 'F1\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
brief F1
touch "$T/reap-fails"
"$FW" pass >/dev/null 2>&1
ok "reaper fails: alarm, nothing starts" is "$? $(count . "$T/launches") $(count ALARM "$INBOX")" "1 0 1"
rm -f "$T/reap-fails"

reset
printf 'G1\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$T/gone" >"$LIST"
"$FW" pass >/dev/null 2>&1
ok "repo unreadable: alarm, card kept" is "$? $(count '^G1	' "$LIST") $(count ALARM "$INBOX")" "1 1 1"

reset
brief D1
printf 'D1\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
cat >"$T/worker-dup" <<'EOF'
#!/bin/bash
echo "REFUSED $1 WHY:DUP OTHER1 (LAUNCHED, issue #99 + title 0.80) (override only with DUP_OK=<reason>)"
exit 3
EOF
chmod +x "$T/worker-dup"
out=$(FOLDER_WAIT_WORKER="$T/worker-dup" "$FW" pass 2>&1)
ok "dup refusal with LAUNCHED text: not STARTED" no grep -q '^STARTED D1 ' <<<"$out"
ok "dup refusal with LAUNCHED text: one inbox line" is "$(count 'FOLDER-WAIT-D1' "$INBOX")" 1
ok "dup refusal with LAUNCHED text: card left list" is "$(count '^D1	' "$LIST")" 0
git -C "$REPO" worktree remove --force "$T/wt/D1"

reset
brief D2
printf 'D2\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
cat >"$T/worker-refused-and-launched" <<'EOF'
#!/bin/bash
echo "REFUSED $1 WHY:DUP OTHER1"
echo "LAUNCHED $1 pid=123"
exit 0
EOF
chmod +x "$T/worker-refused-and-launched"
out=$(FOLDER_WAIT_WORKER="$T/worker-refused-and-launched" "$FW" pass 2>&1)
ok "refused plus launched line: not STARTED" no grep -q '^STARTED D2 ' <<<"$out"
ok "refused plus launched line: one inbox line" is "$(count 'FOLDER-WAIT-D2' "$INBOX")" 1
git -C "$REPO" worktree remove --force "$T/wt/D2"

reset
brief Q1
printf 'Q1\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
cat >"$T/worker-queued-ok" <<'EOF'
#!/bin/bash
echo "QUEUED $1 pos=2 go=0 (slots full)"
exit 0
EOF
cat >"$T/worker-queued-fail" <<'EOF'
#!/bin/bash
echo "QUEUED $1 pos=2 go=0 (slots full)"
echo "FAIL $1 systemd-run refused"
exit 1
EOF
chmod +x "$T/worker-queued-ok" "$T/worker-queued-fail"
out=$(FOLDER_WAIT_WORKER="$T/worker-queued-ok" "$FW" pass 2>&1)
ok "exact extlane QUEUED line rc 0: STARTED" grep -q "^STARTED Q1 sonnet $T/wt/Q1\$" <<<"$out"
ok "exact extlane QUEUED line rc 0: no inbox error" is "$(count 'FOLDER-WAIT-Q1' "$INBOX")" 0
git -C "$REPO" worktree remove --force "$T/wt/Q1"

reset
brief Q2
printf 'Q2\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
out=$(FOLDER_WAIT_WORKER="$T/worker-queued-fail" "$FW" pass 2>&1)
ok "extlane QUEUED then FAIL rc 1: not STARTED" no grep -q '^STARTED Q2 ' <<<"$out"
ok "extlane QUEUED then FAIL rc 1: one inbox line" is "$(count 'FOLDER-WAIT-Q2' "$INBOX")" 1
git -C "$REPO" worktree remove --force "$T/wt/Q2"

reset
echo "$REPO 5" >"$T/cap"
brief MB2
brief MB3
printf 'MB1\t%s\tsonnet\t2026-01-01 00:00:00\t-\nMB2\t%s\tsonnet\t2026-01-02 00:00:00\t-\nMB3\t%s\tsonnet\t2026-01-03 00:00:00\t-\n' "$REPO" "$REPO" "$REPO" >"$LIST"
"$FW" pass >/dev/null 2>&1
rc=$?
ok "missing brief: pass returns rc 1" is "$rc" 1
ok "missing brief: alarm written" grep -q 'FOLDER-WAIT-ALARM.*MB1' "$INBOX"
ok "missing brief: bad row kept" is "$(count '^MB1	' "$LIST")" 1
ok "missing brief: next card starts" grep -qx "MB2 sonnet $T/state/workers/MB2.brief.md $T/wt/MB2" "$T/launches"
ok "missing brief: still one start per pass" is "$(count . "$T/launches")" 1
git -C "$REPO" worktree remove --force "$T/wt/MB2"
echo "$REPO 1" >"$T/cap"

reset
"$HERE/card-worktree" "$REPO" OLD3 >/dev/null 2>&1
printf 'L1\t%s\tsonnet\t2026-01-01 00:00:00\t-\n' "$REPO" >"$LIST"
CARD_LEDGER="$T/no-such-ledger.tsv" "$FW" pass >/dev/null 2>&1
rc=$?
ok "unreadable ledger in late(): rc 1, alarm, card kept untold" is "$rc $(count ALARM "$INBOX") $(count '^L1	.*	-$' "$LIST")" "1 1 1"
git -C "$REPO" worktree remove --force "$T/wt/OLD3"

echo "folder-wait: $fails failed"
[ "$fails" = 0 ]
