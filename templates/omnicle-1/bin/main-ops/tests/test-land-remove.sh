#!/bin/bash
# test-land-remove.sh
set -u
umask 022
HERE=$(cd "$(dirname "$0")" && pwd)
BIN=${LANDRM_BIN:-$(cd "$HERE/../.." && pwd)}
T=$(mktemp -d "${TMPDIR:-/tmp}/test-land-remove.XXXXXX")
T=$(cd "$T" && pwd -P)
REALGIT=$(command -v git) REALRM=$(command -v rm) REALSDR=$(command -v systemd-run)
trap '"$REALRM" -f "$T/slow"; wait; chmod -R u+w "$T" 2>/dev/null; "$REALRM" -rf "$T"' EXIT
fail=0
ok() { echo "PASS $1"; }
bad() {
  echo "FAIL $1"
  fail=1
}
ck() { if eval "$2"; then ok "$1"; else
  bad "$1 :: ${out:-}" | cut -c1-600
  fail=1
fi; }
until_true() {
  local i
  for ((i = 0; i < $1 * 10; i++)); do
    eval "$2" && return 0
    sleep 0.1
  done
  return 1
}

cp -a "$BIN" "$T/bin"
W=$T/wt TR=$T/wt/.land-trash
sed -i "s#/opt/mdaai/work/worktrees/\.land-trash#$TR#g" "$T/bin/main-ops/land-card.sh"
mkdir -p "$T/stub" "$T/home" "$T/root/state/jobs" "$T/root/state/inbox" "$W"
export HOME=$T/home MDAAI_ROOT=$T/root CARD_WORKTREE_BASE=$W STEP_GUARD=0 HTIM_STEP=1
export T REALGIT REALRM
cat >"$T/stub/hold" <<'EOF'
#!/bin/bash
touch "$T/removing"
for ((i = 0; i < 300; i++)); do [ -e "$T/slow" ] || exit 0; sleep 0.1; done
EOF
cat >"$T/stub/rm" <<'EOF'
#!/bin/bash
[ -e "$T/slow" ] && [[ "$*" == *.land-trash* ]] && "$T/stub/hold"
exec "$REALRM" "$@"
EOF
cat >"$T/stub/git" <<'EOF'
#!/bin/bash
[ -e "$T/slow" ] && [[ "$*" == *"worktree remove"* ]] && [ -d "${@: -1}" ] && "$T/stub/hold"
[ -e "$T/kill-prune" ] && [[ "$*" == *"worktree prune"* ]] && { "$REALRM" "$T/kill-prune"; kill -9 "$PPID"; exit 1; }
exec "$REALGIT" "$@"
EOF
cat >"$T/stub/systemd-run" <<'EOF'
#!/usr/bin/env python3
import os, re, signal, subprocess, sys
t = os.environ["T"]
if os.path.exists(t + "/kill-unit"):
    os.remove(t + "/kill-unit")
    os.kill(os.getppid(), signal.SIGKILL)
    sys.exit(1)
a = sys.argv[1:]
a = a[a.index("nice") :]
a = [re.sub(r"\$\{([^}]*)\}", lambda m: os.environ.get(m.group(1), ""), x) for x in a]
log = open(t + "/unit.log", "a")
subprocess.Popen(a, stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True)
EOF
chmod +x "$T/stub/"*
export PATH="$T/stub:$PATH"

R=$T/live
git init -q -b main "$R"
git -C "$R" config user.email t@t
git -C "$R" config user.name t
printf 'ignored-state/\n' >"$R/.gitignore"
echo x >"$R/f"
git -C "$R" add -A
git -C "$R" commit -qm base
export LAND_LIVE_ROOT=$R
LOCK=$T/root/state/jobs/.land-live.lock
LC() { bash "$T/bin/main-ops/land-card.sh" "$R" "$1" "msg $1" 2>&1; }
mkcard() {
  git -C "$R" worktree add -q -b "card/$1" "$W/$1" main
  echo "$1" >"$W/$1/f-$1"
  git -C "$W/$1" add -A
  git -C "$W/$1" commit -qm "card $1"
  mkdir -p "$W/$1/ignored-state/deep"
  echo s >"$W/$1/ignored-state/deep/s"
}
in_main() { [ "$(git -C "$R" show "main:f-$1" 2>/dev/null)" = "$1" ]; }
known() { git -C "$R" worktree list --porcelain | grep -qx "worktree $W/$1"; }
branch() { git -C "$R" show-ref --verify -q "refs/heads/card/$1"; }
landed() { grep -qxF "$1" "$T/root/state/jobs/LANDED.txt" 2>/dev/null; }
trashed() { compgen -G "$TR/$1.*" >/dev/null; }

mkcard S1
mkcard S2
touch "$T/slow"
LC S1 >"$T/s1.log" &
s1=$!
if until_true 60 '[ -e "$T/removing" ]'; then
  t0=$(date +%s%N)
  flock -w 40 "$LOCK" true
  ms=$((($(date +%s%N) - t0) / 1000000))
  ck "1 lock free while the folder is being removed (${ms} ms)" '[ "$ms" -le 2000 ]'
  ck "1 land-card ends before the removal does (lander lock)" 'until_true 5 "! kill -0 $s1 2>/dev/null"'
  out=$(timeout 25 bash "$T/bin/main-ops/land-card.sh" "$R" S2 "msg S2" 2>&1)
  ck "1 the second card lands meanwhile" 'in_main S2 && [[ $out == *"PASS landed S2"* ]] && [ -e "$T/slow" ]'
else
  bad "1 no removal started: $(tail -c 300 "$T/s1.log")"
fi
"$REALRM" -f "$T/slow"
wait "$s1"
out=$(cat "$T/s1.log")
ck "1 first card: main, ledger, no folder, no registration, no branch" 'in_main S1 && landed S1 && [ ! -e "$W/S1" ] && ! known S1 && ! branch S1'
ck "1 the unit deletes the moved folders" 'until_true 30 "! trashed S1 && ! trashed S2"'

mkcard U1
echo ds >"$W/U1/.DS_Store"
out=$(LC U1)
ck "2 untracked file: kept and named" '[[ $out == *"FAIL worktree remove"*"$W/U1"*".DS_Store"* ]] && [ -f "$W/U1/.DS_Store" ] && ! trashed U1'
ck "2 the land itself stands" 'in_main U1 && landed U1'
mkcard U2
printf '#!/bin/sh\necho late >"%s/U2/late.txt"\necho late >>"%s/U2/f-U2"\n' "$W" "$W" >"$R/.git/hooks/post-merge"
chmod +x "$R/.git/hooks/post-merge"
out=$(LC U2)
"$REALRM" "$R/.git/hooks/post-merge"
ck "2 work written after the commit: kept and named" '[[ $out == *"FAIL worktree remove"*late.txt* ]] && [ -f "$W/U2/late.txt" ] && [ "$(wc -l <"$W/U2/f-U2")" = 2 ] && known U2'

mkcard K1
touch "$T/kill-unit"
out=$(LC K1)
ck "3 killed before the delete: in main, folder left in the trash" 'in_main K1 && landed K1 && [ ! -e "$W/K1" ] && trashed K1'
mkcard K2
out=$(LC K2)
ck "3 the next landing passes and sweeps it" '[[ $out == *"PASS landed K2"* ]] && until_true 30 "! trashed K1" && ! known K1'
out=$(LC K1)
ck "3 rerun of the killed card drops its branch" '[[ $out == *"PASS landed K1"* ]] && ! branch K1'

mkcard K3
touch "$T/kill-prune"
out=$(LC K3)
ck "4 killed before the prune: in main, folder gone, git still knows it" 'in_main K3 && [ ! -e "$W/K3" ] && trashed K3 && known K3'
mkcard K4
out=$(LC K4)
ck "4 the next landing passes, sweeps and prunes" '[[ $out == *"PASS landed K4"* ]] && ! known K3 && until_true 30 "! trashed K3"'
out=$(LC K3)
ck "4 rerun of the killed card drops its branch" '[[ $out == *"PASS landed K3"* ]] && ! branch K3'

mkcard L1
git -C "$R" worktree lock --reason "owner keeps it" "$W/L1"
out=$(LC L1)
ck "5 somebody else's lock: folder stays" '[[ $out == *"FAIL worktree remove"* ]] && [ -d "$W/L1" ] && known L1'

[ -z "$REALSDR" ] || echo "note: systemd-run here is $REALSDR; the test uses its stand-in"
[ $fail = 0 ] && echo "ALL PASS" || echo "RED"
exit $fail
