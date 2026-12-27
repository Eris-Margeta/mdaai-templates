#!/bin/bash
# test-land-card-deadlock.sh
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/lcdead.XXXX")
pass=0 fail=0 holder=""
trap '[ -z "$holder" ] || kill "$holder" 2>/dev/null; rm -rf "$T"' EXIT
ck() {
  if eval "$2"; then
    pass=$((pass + 1))
    echo "PASS $1"
  else
    fail=$((fail + 1))
    echo "FAIL $1"
  fi
}
export MDAAI_ROOT=$T/root CARD_WORKTREE_BASE=$T/wt STEP_GUARD=0 HTIM_STEP=1
mkdir -p "$T/root/state/jobs" "$T/root/state/inbox" "$T/wt"
R=$T/live
git init -q -b main "$R"
cd "$R" || exit 1
git config user.email t@t
git config user.name t
git config core.hooksPath "$R/.git/hooks"
echo x >f
git add -A
git commit -qm base
export LAND_LIVE_ROOT=$R
LC() { bash "$HERE/land-card.sh" "$R" "$1" "msg $1" 2>&1; }
mkcard() {
  git -C "$R" worktree add -q -b "card/$1" "$T/wt/$1" main
  echo "$1" >"$T/wt/$1/f-$1"
}
commitcard() { git -C "$T/wt/$1" add -A && git -C "$T/wt/$1" commit -qm "card $1"; }
il() { echo "$R/.git/worktrees/$1/index.lock"; }
old() { touch -d '10 minutes ago' "$1"; }
has_branch() { git -C "$R" show-ref --verify -q "refs/heads/card/$1"; }
registered() { git -C "$R" worktree list --porcelain | grep -qx "worktree $T/wt/$1"; }

mkcard A
: >"$(il A)"
old "$(il A)"
out=$(LC A)
ck "1) dead lock removed and landed ($out)" '[[ $out == *"INDEXLOCK removed"* && $out == *"PASS landed A"* ]]'
ck "1) card content in base" '[ -f "$R/f-A" ]'

mkcard H
: >"$(il H)"
old "$(il H)"
sleep 300 9<"$(il H)" &
holder=$!
out=$(LC H)
ck "2) held lock stays, no land ($out)" '[ -e "$(il H)" ] && [[ $out != *"INDEXLOCK removed"* && $out != *"PASS landed"* ]]'
kill "$holder" && holder=""
mkcard N
echo data >"$(il N)"
old "$(il N)"
out=$(LC N)
ck "3) non-empty lock stays ($out)" '[ -s "$(il N)" ] && [[ $out != *"PASS landed"* ]]'
mkcard Y
: >"$(il Y)"
out=$(LC Y)
ck "4) young lock stays ($out)" '[ -e "$(il Y)" ] && [[ $out != *"PASS landed"* ]]'

mkcard G
commitcard G
git -C "$R" merge -q --no-ff -m "Merge branch 'card/G'" card/G
rm -rf "$T/wt/G"
out=$(LC G)
ck "5) gone + merged = landed, one warning ($out)" '[[ $out == *"PASS landed G"* ]] && [ "$(grep -c "^WARN G " <<<"$out")" = 1 ]'
ck "5) branch and registration cleaned" '! has_branch G && ! registered G'
ck "5) recorded in LANDED.txt" 'grep -qx G "$T/root/state/jobs/LANDED.txt"'

mkcard S
commitcard S
git -C "$R" merge -q --no-ff -m "Merge branch 'card/S'" card/S
git -C "$R" worktree remove "$T/wt/S" && git -C "$R" branch -qd card/S
out=$(LC S)
ck "6) all gone + merge in base = landed ($out)" '[[ $out == *"PASS landed S"* ]]'

mkcard U
commitcard U
rm -rf "$T/wt/U"
out=$(LC U)
ck "7) gone + unmerged refused ($out)" '[[ $out != *"PASS landed"* ]] && has_branch U'
git -C "$R" worktree add -q -b card/E "$T/wt/E" main~1
rm -rf "$T/wt/E"
out=$(LC E)
ck "8) gone + never merged (old tip) refused ($out)" '[[ $out != *"PASS landed"* ]] && has_branch E'

cat >"$R/.git/hooks/post-merge" <<EOS
#!/bin/sh
[ -d "$T/wt/L" ] || exit 0
git -C "$R" worktree remove --force "$T/wt/L" >/dev/null 2>&1 && echo removed >"$T/swept" || echo refused >"$T/swept"
EOS
chmod +x "$R/.git/hooks/post-merge"
mkcard L
out=$(LC L)
ck "9) sweeper refused mid-land ($out)" '[ "$(cat "$T/swept" 2>/dev/null)" = refused ] && [[ $out == *"PASS landed L"* ]]'
ck "9) own cleanup done" '! has_branch L && ! registered L'

printf '#!/bin/sh\nrm -rf "%s"\n' "$T/wt/M" >"$R/.git/hooks/post-merge"
mkcard M
out=$(LC M)
ck "10) folder gone mid-land = landed ($out)" '[[ $out == *"WARN M "* && $out == *"PASS landed M"* ]] && ! has_branch M && ! registered M'
rm "$R/.git/hooks/post-merge"

mkcard F
echo other >"$R/f-F"
git -C "$R" add f-F && git -C "$R" commit -qm clash
out=$(LC F)
ck "11) failed land leaves worktree unlocked ($out)" '[[ $out != *"PASS landed"* ]] && [ ! -e "$R/.git/worktrees/F/locked" ]'
mkcard K
git -C "$R" worktree lock --reason "land-card pid=1" "$T/wt/K"
out=$(LC K)
ck "12) stale land-card lock taken over ($out)" '[[ $out == *"PASS landed K"* ]]'
mkcard O
git -C "$R" worktree lock --reason "owner keeps it" "$T/wt/O"
out=$(LC O)
ck "13) foreign worktree lock kept" 'grep -q "owner keeps it" "$R/.git/worktrees/O/locked" && [ -d "$T/wt/O" ]'

echo "pass=$pass fail=$fail"
[ "$fail" = 0 ]
