#!/usr/bin/env bash
# test-work.sh: stops, parks and starts three made-up projects on two made-up machines.
# Run by hand after a change to bin/main-ops/work; nothing real is asked.
HERE=$(cd "$(dirname "$0")" && pwd)
export PYTHONDONTWRITEBYTECODE=1 GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_NOSYSTEM=1
export GIT_AUTHOR_DATE='2026-01-20T10:00:00Z' GIT_COMMITTER_DATE='2026-01-20T10:00:00Z' WORK_NOW=1769442400
export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=core.fsync GIT_CONFIG_VALUE_0=none GIT_CONFIG_KEY_1=gc.auto GIT_CONFIG_VALUE_1=0
export GIT_AUTHOR_NAME=T GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=T GIT_COMMITTER_EMAIL=t@example.com
unset MDAAI_STATE_DIR MDAAI_ROOT WORK_DIE_AFTER
g() { git -c user.name=T -c user.email=t@example.com -c init.defaultBranch=main -c protocol.file.allow=always "$@"; }
put() {
  printf '%s\n' "$3" >"$1/$2" && g -C "$1" add "$2" && g -C "$1" commit -qm "$2 $3"
}
state() {
  printf '{"id":"%s","step":"%s","repo":"x"}' "$1" "$2" >"$R/state/autoland/$1.json" && touch -d @$WORK_NOW "$R/state/autoland/$1.json"
}

project() {
  local p=$1 a=$T/$1/repo c b
  mkdir -p "$T/$p" && g init -q --bare "$T/$p/hub.git" && g init -q "$a" && g -C "$a" remote add origin "$T/$p/hub.git"
  printf '.env.local\nnode_modules/\n' >"$a/.gitignore" && g -C "$a" add . && g -C "$a" commit -qm base
  tree() { g -C "$a" worktree add -q -b "card/$1" "$T/$p/wt/$1" main; }
  for c in DONE HALF DIRTY LOCAL CHERRY FIN KEEP; do
    b=W9999-${p^^}-$c && tree "$b" && put "$T/$p/wt/$b" "$c.txt" "$c $p"
  done
  g -C "$a" merge -q --no-ff -m "merge done" "card/W9999-${p^^}-DONE"
  g -C "$a" cherry-pick "card/W9999-${p^^}-CHERRY" >/dev/null 2>&1
  put "$T/$p/wt/W9999-${p^^}-CHERRY" more.txt x && g -C "$a" cherry-pick "card/W9999-${p^^}-CHERRY" >/dev/null 2>&1
  g -C "$a" push -q origin main "card/W9999-${p^^}-DONE" "card/W9999-${p^^}-HALF"
  g -C "$a" push -q origin main:refs/heads/old-release main:refs/heads/wanted
  echo "wanted $(g -C "$a" rev-parse main | cut -c1-9) a page points at it" >>"$R/state/rules/WT-KEEP"
  put "$a" later.txt "not pushed"
  g -C "$a" worktree add -q -b "card/W9999-${p^^}-HALF-R0" "$T/$p/wt/W9999-${p^^}-HALF-R0" "card/W9999-${p^^}-HALF"
  g -C "$a" push -q origin "card/W9999-${p^^}-HALF-R0"
  put "$T/$p/wt/W9999-${p^^}-HALF" half2.txt "second, not pushed"
  g -C "$a" worktree remove "$T/$p/wt/W9999-${p^^}-LOCAL"
  echo open >"$T/$p/wt/W9999-${p^^}-DIRTY/new.txt" && echo changed >>"$T/$p/wt/W9999-${p^^}-DIRTY/DIRTY.txt"
  g -C "$a" worktree add -q --detach "$T/$p/wt/J9999-${p^^}-DET" main && put "$T/$p/wt/J9999-${p^^}-DET" det.txt "on no branch"
  tree "W9999-${p^^}-RUN" && echo begun >"$T/$p/wt/W9999-${p^^}-RUN/run.txt"
  tree "W9999-${p^^}-IDLE"
  for c in RUN IDLE; do
    printf 'x\nREPO: %s\n' "$a" >"$R/state/workers/W9999-${p^^}-$c.brief.md"
    printf 'cd "%s" || exit\n' "$T/$p/wt/W9999-${p^^}-$c" >"$R/state/workers/W9999-${p^^}-$c.run.sh"
    echo "mdaai-w-W9999-${p^^}-$c.service" >>"$T/units"
  done
  echo "DID W9999-${p^^}-FIN sha=x" >"$R/state/workers/W9999-${p^^}-FIN.result" && state "W9999-${p^^}-FIN" ci
  echo "card/W9999-${p^^}-KEEP $(g -C "$a" rev-parse "card/W9999-${p^^}-KEEP" | cut -c1-9) the owner wants it so" >>"$R/state/rules/WT-KEEP"
  g clone -q "$T/$p/hub.git" "$T/m1/T9999-${p^^}-FAR" && g -C "$T/m1/T9999-${p^^}-FAR" switch -qc "card/T9999-${p^^}-FAR"
  put "$T/m1/T9999-${p^^}-FAR" far.txt "far $p" && echo open >"$T/m1/T9999-${p^^}-FAR/far-open.txt"
  g clone -q "$T/$p/hub.git" "$T/m2/$p-main" && g -C "$T/m2/$p-main" branch -q "card/W9999-${p^^}-DONE" "origin/card/W9999-${p^^}-DONE" --no-track
  g -C "$T/m2/$p-main" worktree add -q -b "card/S9999-${p^^}-SIDE" "$T/m2/wt/S9999-${p^^}-SIDE" main && put "$T/m2/wt/S9999-${p^^}-SIDE" side.txt "side $p"
}

place() {
  R=$T/dev
  export T R WORK_ROOT=$R WORK_SSH=$T/bin/ssh-stub WORK_MACS="" WORK_LEFTOVERS=true WORK_POLL=0.2 AUTOLAND_BATCH_TMP=$T/batch-tmp PATH="$T/bin:$PATH"
}
world() {
  place && mkdir -p "$R"/state/{rules,workers,autoland,main,inbox,cards,fleet,out/v1} "$R/private/orders" "$T"/{m1,m2,bin}
  : >"$T/units" && : >"$R/state/inbox/inbox.tsv" && : >"$R/state/cards/LEDGER.tsv" && echo order >"$R/private/orders/o.md"
  printf 'HOST m1 %s\nHOST m2 %s\n' "$T/m1" "$T/m2" >"$R/state/rules/MACHINES.md"
  printf 'L9999-X\n' >"$R/state/main/AUTOLAND-HOLD-CARDS"
  {
    printf 'project\tstate\tsince\torder\treason\trepos\tpush\tunits\n'
    for p in alpha beta gamma; do
      push=git && [ $p = beta ] && push='none:after its gate'
      printf '%s\trunning\t2026-01-01 10:00\t-\t-\t%s:main:origin\t%s\t%s-*.timer\n' $p "$T/$p/repo" "$push" $p
    done
    printf 'other\trunning\t2026-01-01 10:00\t-\t-\t-\tnone:x\t-\n'
  } >"$R/state/rules/WORK-STATE.tsv"
  for p in alpha beta gamma; do printf 'Q9999-%s\topus\t-\t%s\t-\n' ${p^^} "$T/$p/repo"; done >"$R/state/out/v1/feed.tsv"
  printf 'gamma-night.timer enabled active\ngamma-old.timer disabled inactive\nbeta-day.timer enabled active\n' >"$T/timers"
  cat >"$T/bin/systemctl" <<'E'
#!/usr/bin/env bash
shift
case $1 in
list-units) awk '{print $1}' "$T/units"; awk '$3=="active"{print $1}' "$T/timers" ;;
list-unit-files) cat "$T/timers" ;;
is-enabled) awk -v u="$2" '$1==u{print $2}' "$T/timers" ;;
is-active) awk -v u="$2" '$1==u{print $3}' "$T/timers" ;;
enable) sed -i "s/^\($2\) [a-z]*/\1 enabled/" "$T/timers" ;;
disable) sed -i "s/^\($2\) [a-z]*/\1 disabled/" "$T/timers" ;;
stop) sed -i "/^$2\$/d" "$T/units"; sed -i "s/^\($2\) \([a-z]*\) .*/\1 \2 inactive/" "$T/timers" ;;
start)
  [ "$2" = --no-block ] || { sed -i "s/^\($2\) \([a-z]*\) .*/\1 \2 active/" "$T/timers"; exit 0; }
  for f in "$T"/dev/state/autoland/*-FIN.json; do
    grep -q '"ci"' "$f" || continue
    c=$(basename "$f" .json) && p=$(cut -d- -f2 <<<"${c,,}")
    grep -qP "^$p\trunning" "$T/dev/state/rules/WORK-STATE.tsv" && continue
    git -C "$T/$p/repo" -c user.name=T -c user.email=t@example.com merge -q --no-ff -m "land $c" "card/$c" && sed -i 's/"ci"/"done","end":"LANDED"/' "$f"
  done ;;
esac
exit 0
E
  printf '#!/usr/bin/env bash\n[ -e "%s/$1.down" ] && exit 255\nexec bash -s\n' "$T" >"$T/bin/ssh-stub"
  chmod +x "$T/bin/"*
  for p in ${ONLY:-alpha beta gamma}; do project $p; done
}
work() { python3 "${WORK_PROG:-$HERE/work}" "$@" >>"$T/log" 2>&1; }
stop() { work stop "$1" --order o.md --limit 0 --merge-limit 1; }
park() { work park "$1" --order o.md --reason "long pause" --limit 0 --merge-limit 1; }
start() { work start "$1" --order o2.md; }

look() {
  for p in alpha beta gamma; do
    for d in "$T/$p/repo" "$T/$p/hub.git" "$T/m2/$p-main"; do
      [ -d "$d" ] && git -C "$d" for-each-ref --format="$p ${d##*/} %(refname) %(objectname)" refs/heads refs/archive
      [ -d "$d" ] && git -C "$d" worktree list --porcelain | sed -n "s/^worktree /$p tree /p"
    done
  done
  (cd "$T" && ls -d m1/* m2/* m2/wt/* 2>/dev/null)
  cat "$T/units" "$T/timers" "$R/state/main/AUTOLAND-HOLD-CARDS" "$R/state/rules/WORK-STATE.tsv" "$R/state/out/v1/feed.tsv"
}
seen() { look | sed "s#$T#T#g"; }
commits() {
  for d in "$T"/*/repo "$T"/*/hub.git "$T"/*/wt/* "$T"/m1/* "$T"/m2/*-main "$T"/m2/wt/*; do
    [ -d "$d" ] && git -C "$d" rev-list --all HEAD 2>/dev/null
  done | sort -u
}
texts() {
  git -C "$T/$1/repo" log --all --format= -p -- "$2" | grep -q "^+$3"
}

fails=0
ok() { if eval "$2"; then echo "ok   $1"; else
  echo "FAIL $1"
  fails=$((fails + 1))
fi; }
halfway() {
  for d in $rebs; do
    git -C "$d" rev-parse HEAD && git -C "$d" status && git -C "$d" diff
  done 2>&1
}
has() { git -C "$1" rev-parse -q --verify "$2" >/dev/null; }

story() {
  world
  commits >"$T/c0"
  look >"$T/s0"
  work stop all --plan
  ok "plan changes nothing" 'look | cmp -s - "$T/s0" && [ ! -e "$R/state/work" ]'
  ok "plan names worker, push, folder and branch" 'grep -q "PLAN alpha: end worker W9999-ALPHA-RUN" "$T/log" && grep -q "PLAN alpha: remove folder .*ALPHA-DONE" "$T/log" && grep -q "PLAN alpha: delete branch card/W9999-ALPHA-DONE" "$T/log"'
  ok "no order, no stop" '! work stop alpha && look | cmp -s - "$T/s0"'
  ok "no word or unknown word prints usage and exits 2" 'out1=$(python3 "${WORK_PROG:-$HERE/work}" 2>&1); rc1=$?; out2=$(python3 "${WORK_PROG:-$HERE/work}" bogus 2>&1); rc2=$?; [ $rc1 = 2 ] && [ $rc2 = 2 ] && grep -q "work stop" <<<"$out1" && grep -q "work stop" <<<"$out2" && ! grep -q "Traceback" <<<"$out1$out2"'
  g -C "$T/alpha/repo" worktree add -q --detach "$T/batch-tmp/AB-1/0" main
  touch "$T/m1.down"
  stop alpha
  rc=$?
  ok "a machine that is down keeps the stop open (75)" '[ $rc = 75 ] && grep -q "OPEN alpha machine m1" "$T/log"'
  ok "the other projects are untouched" '[ "$(look | grep -E "^(beta|gamma) ")" = "$(grep -E "^(beta|gamma) " "$T/s0")" ]'
  rm "$T/m1.down"
  stop alpha
  rc=$?
  ok "stop again ends with 0" '[ $rc = 0 ]'
  a=$T/alpha/repo h=$T/alpha/hub.git
  ok "autoland's own folder is untouched" '[ -f "$T/batch-tmp/AB-1/0/.gitignore" ] && ! grep -q "alpha.*batch-tmp" "$T/log"'
  ok "merged work is gone here, on the remote and on m2" '! has $a card/W9999-ALPHA-DONE && ! has $h card/W9999-ALPHA-DONE && ! has $T/m2/alpha-main card/W9999-ALPHA-DONE && [ ! -e $T/alpha/wt/W9999-ALPHA-DONE ]'
  ok "the finished card went through autoland, base pushed" '! has $a card/W9999-ALPHA-FIN && [ "$(git -C $a rev-parse main)" = "$(git -C $h rev-parse main)" ] && git -C $a cat-file -e main:FIN.txt'
  ok "no folder but the kept one, no worker" '[ "$(ls $T/alpha/wt)" = W9999-ALPHA-KEEP ] && ! grep -q ALPHA "$T/units" && [ -z "$(ls "$T"/m1 "$T"/m2/wt | grep ALPHA)" ]'
  for c in HALF DIRTY LOCAL CHERRY RUN IDLE; do
    ok "unfinished $c is one pushed branch" 'has $a card/W9999-ALPHA-$c && [ "$(git -C $a rev-parse card/W9999-ALPHA-$c)" = "$(git -C $h rev-parse card/W9999-ALPHA-$c)" ]'
  done
  ok "the contained branch is gone, here and on the remote, with its folder" '! has $a card/W9999-ALPHA-HALF-R0 && ! has $h card/W9999-ALPHA-HALF-R0 && [ ! -e $T/alpha/wt/W9999-ALPHA-HALF-R0 ]'
  ok "work of the machines is here and pushed" 'has $h card/T9999-ALPHA-FAR && has $h card/S9999-ALPHA-SIDE && git -C $h cat-file -e card/T9999-ALPHA-FAR:far-open.txt'
  ok "commits on no branch got one" '[ "$(git -C $h for-each-ref refs/heads/work | wc -l)" = 1 ]'
  ok "the branch with a written reason is untouched" 'has $a card/W9999-ALPHA-KEEP && ! has $h card/W9999-ALPHA-KEEP'
  ok "a merged branch only on the remote goes, one with a reason stays" '! has $h old-release && has $h wanted'
  ok "open changes are committed" 'texts alpha new.txt open && texts alpha DIRTY.txt changed && texts alpha run.txt begun'
  commits >"$T/c1"
  ok "no commit is lost ($(wc -l <"$T/c0") before, $(wc -l <"$T/c1") after)" '[ -z "$(comm -23 "$T/c0" "$T/c1")" ]'
  ok "each deletion is written down with its sha" 'awk -F"\t" "NF!=7||length(\$6)!=40{bad=1} END{exit bad||NR<9}" "$R/state/work/DELETED.tsv"'
  ok "autoland holds the unfinished cards" 'grep -q "^W9999-ALPHA-HALF stopped" "$R/state/main/AUTOLAND-HOLD-CARDS"'
  ok "gate: 75 for the stopped project, 0 for another" '! work gate $a && work gate $T/beta/repo && work gate $T/beta/wt/W9999-BETA-HALF'

  brief=$T/b.md && printf 'x\nREPO: %s\nDID N9999-X\n' "$a" >"$brief"
  guard() { MDAAI_STATE_DIR=$R/state bash -c 'source <(sed -n "/^stopped_guard()/,/^}/p" "$1" | sed "s#\$(dirname \"\$(readlink -f \"\${BASH_SOURCE\[0\]}\")\")#$2#"); stopped_guard "$3" "$4" /' _ "$HERE/claude-worker.sh" "$HERE" "$1" "$brief"; }
  ok "launcher refuses by name" 'guard N9999-X | grep -q "^REFUSED N9999-X WHY:STOPPED project alpha is stopped"'
  ok "launcher lets a judge of a finished card start" 'guard J9999-ALPHA-FIN-AJ1 >/dev/null'
  ok "launcher refuses a fix round" '! guard W9999-ALPHA-FIN-AF1 >/dev/null'
  sed -i '2a WORK-OK: private/orders/o.md' "$brief"
  ok "launcher takes the owner's word" 'guard N9999-X >/dev/null'
  sed -i 's#orders/o.md#orders/none.md#' "$brief"
  ok "launcher refuses a word that is not there" '! guard N9999-X >/dev/null'
  printf '%s\n' 'import sys, time, runpy' 'n, real = [0], time.sleep' 'def nap(s):' '    if sys._getframe(1).f_globals.get("__name__") == "subprocess": return real(s)' '    n[0] += 1' '    if n[0] > 1: raise SystemExit' 'time.sleep = nap' 'sys.argv = sys.argv[1:]' 'runpy.run_path(sys.argv[0], run_name="__main__")' >"$T/once.py"
  FEED_ROOT=$R FEED_APP=$T/none FEED_WORK=$T/none python3 "$T/once.py" "$HERE/feed" state/out/v1 >"$T/feed.log" 2>&1
  ok "feed names the stopped project and starts nothing of it" 'grep -q "FEED starts no card of alpha, first waiting: Q9999-ALPHA" "$R/state/inbox/inbox.tsv" && ! grep -q "^Q9999-ALPHA" "$R/state/out/v1/feed.wait"'
  rm -f "$R"/state/out/v1/feed.[wd]* "$R"/state/out/v1/auto.told

  ok "doctor is quiet in the first two hours" 'g -C $a branch card/M9999-NEW main && work doctor'
  ok "doctor is red two hours later" '! WORK_NOW=$((WORK_NOW + 7300)) work doctor && grep -q "alpha is stopped .* merged branch card/M9999-NEW -> bin/main-ops/work stop alpha" "$T/log"'
  mkdir -p "$T/doc/bin" && ln -s "$HERE" "$T/doc/bin/main-ops" && ln -s "$R/state" "$T/doc/state"
  ok "enforce-doctor w1 is red with it" 'WORK_NOW=$((WORK_NOW + 7300)) python3 "$HERE/enforce-doctor" --root "$T/doc" --no-activity --only w1 | grep -q "^FAIL w1 *WHY:WORK-LEFT alpha"'
  stop alpha
  ok "after the next stop it is green" 'WORK_NOW=$((WORK_NOW + 7300)) work doctor'

  look >"$T/s1"
  start alpha
  rc=$?
  ok "start brings back branches, folders and holds, and says who worked" '[ $rc = 0 ] && [ -f $T/alpha/wt/W9999-ALPHA-HALF/half2.txt ] && [ -f $T/alpha/wt/W9999-ALPHA-RUN/run.txt ] && [ "$(cat "$R/state/main/AUTOLAND-HOLD-CARDS")" = L9999-X ] && grep -q "WAS-RUNNING alpha W9999-ALPHA-RUN" "$T/log" && work gate $a'
  ok "start brings back the contained branch, its folder and its remote copy" '[ "$(git -C $T/alpha/wt/W9999-ALPHA-HALF-R0 symbolic-ref --short HEAD)" = card/W9999-ALPHA-HALF-R0 ] && [ "$(git -C $a rev-parse card/W9999-ALPHA-HALF-R0)" = "$(git -C $a rev-parse card/W9999-ALPHA-HALF~1)" ] && has $h card/W9999-ALPHA-HALF-R0'
  ok "merged work stays gone" '! has $a card/W9999-ALPHA-DONE'

  b=$T/beta/repo
  printf '#!/bin/sh\ngrep -q card/W9999-BETA-HALF && exit 1\nexit 0\n' >"$T/beta/hub.git/hooks/pre-receive" && chmod +x "$T/beta/hub.git/hooks/pre-receive"
  echo secret >"$T/beta/wt/W9999-BETA-DONE/.env.local"
  echo far >"$T/m1/T9999-BETA-FAR/.env.local" && echo side >"$T/m2/wt/S9999-BETA-SIDE/.env.local"
  rebs="$T/beta/wt/P9999-BETA-REB $T/beta/wt/P9999-BETA-EXEC $T/beta/wt/P9999-BETA-MERGE $T/m1/P9999-BETA-FREB"
  for c in REB EXEC MERGE; do
    g -C "$b" worktree add -q -b "card/P9999-BETA-$c" "$T/beta/wt/P9999-BETA-$c" main && put "$T/beta/wt/P9999-BETA-$c" clash.txt "mine $c"
  done
  put "$T/beta/wt/P9999-BETA-EXEC" exec.txt x && g -C "$b" branch card/P9999-BETA-TIP main
  g clone -q "$b" "$T/m1/P9999-BETA-FREB" && g -C "$T/m1/P9999-BETA-FREB" switch -qc card/P9999-BETA-FREB && put "$T/m1/P9999-BETA-FREB" clash.txt "mine far"
  put "$b" clash.txt theirs && g -C "$T/m1/P9999-BETA-FREB" fetch -q
  g -C "$T/beta/wt/P9999-BETA-REB" rebase main >/dev/null 2>&1
  g -C "$T/beta/wt/P9999-BETA-EXEC" rebase --force-rebase -x false card/P9999-BETA-TIP >/dev/null 2>&1
  g -C "$T/beta/wt/P9999-BETA-MERGE" merge main >/dev/null 2>&1
  g -C "$T/m1/P9999-BETA-FREB" rebase origin/main >/dev/null 2>&1
  halfway >"$T/h0"
  ok "the four folders are in the middle of a step" '[ "$(grep -cE "rebase in progress|unmerged paths|currently (rebasing|editing)" "$T/h0")" -ge 4 ] && ! git -C $T/beta/wt/P9999-BETA-REB symbolic-ref -q HEAD && [ -z "$(git -C $T/beta/wt/P9999-BETA-EXEC status --porcelain)" ]'
  (cd "$T/beta/wt/W9999-BETA-CHERRY" && exec sleep 300) &
  sitter=$!
  g -C "$b" worktree add -q --detach "$T/beta/wt/R9999-BETA-OTHER/copy" main
  echo mdaai-w-R9999-BETA-OTHER.service >>"$T/units"
  stop beta
  rc=$?
  ok "the copy of a running card of another project stays, named" '[ -d "$T/beta/wt/R9999-BETA-OTHER/copy" ] && grep -q "KEPT beta .*running card R9999-BETA-OTHER" "$T/log"'
  ok "doubt ends with 3 or 75, never 0" '[ $rc = 3 ]'
  ok "push refused: branch and folder stay, named" '[ -d $T/beta/wt/W9999-BETA-HALF ] && has $b card/W9999-BETA-HALF && grep -q "KEPT beta .*BETA-HALF: push refused" "$T/log"'
  ok "a file only there: the folder stays, named" '[ -f $T/beta/wt/W9999-BETA-DONE/.env.local ] && has $b card/W9999-BETA-DONE && grep -q "KEPT beta .*env.local" "$T/log"'
  ok "a file only on another machine: the folder stays there, named" '[ -f $T/m1/T9999-BETA-FAR/.env.local ] && [ -f $T/m2/wt/S9999-BETA-SIDE/.env.local ] && grep -q "KEPT beta m1:.*BETA-FAR: files git does not know: .env.local" "$T/log" && grep -q "KEPT beta m2:.*BETA-SIDE: files git does not know: .env.local" "$T/log"'
  ok "a folder in the middle of a git step is untouched" 'halfway | cmp -s - "$T/h0"'
  for c in beta/wt/P9999-BETA-REB beta/wt/P9999-BETA-EXEC beta/wt/P9999-BETA-MERGE m1:$T/m1/P9999-BETA-FREB; do
    ok "it is named: ${c##*/}" 'grep -q "KEPT beta .*$c: .*in the middle of a" "$T/log"'
  done
  ok "the branch under an open rebase stays" 'has $b card/P9999-BETA-REB && has $b card/P9999-BETA-EXEC && has $T/m1/P9999-BETA-FREB card/P9999-BETA-FREB'
  ok "a folder in use stays, named" '[ -d $T/beta/wt/W9999-BETA-CHERRY ] && grep -q "KEPT beta .*in use by pid" "$T/log"'
  ok "push none: the base is not pushed, merged branches stay on the remote" '! [ "$(git -C $b rev-parse main)" = "$(git -C $T/beta/hub.git rev-parse main)" ]'
  kill $sitter

  g -C "$T/gamma/repo" rev-parse card/W9999-GAMMA-HALF >"$T/half"
  look | grep "^gamma" >"$T/g0"
  park gamma
  rc=$?
  m=$T/gamma/repo h=$T/gamma/hub.git
  ok "park ends with 0" '[ $rc = 0 ]'
  ok "one archive ref, no card branch but the kept one" '[ "$(git -C $h for-each-ref refs/archive | wc -l)" = 1 ] && [ "$(git -C $m for-each-ref --format="%(refname:short)" refs/heads | tr "\n" " ")" = "card/W9999-GAMMA-KEEP main " ] && [ "$(git -C $h for-each-ref refs/heads | wc -l)" = 2 ]'
  ok "the index says what it was and how to go on" 'git -C $h show refs/archive/gamma:INDEX.tsv | grep -q "^card/W9999-GAMMA-HALF.*git branch card/W9999-GAMMA-HALF $(cat "$T/half").*long pause"'
  ok "the index has the contained branch too" 'git -C $h show refs/archive/gamma:INDEX.tsv | grep -q "^card/W9999-GAMMA-HALF-R0"'
  ok "feeder rows and timers are off, others not" 'grep -q "^#PARKED gamma Q9999-GAMMA" "$R/state/out/v1/feed.tsv" && grep -q "^Q9999-BETA" "$R/state/out/v1/feed.tsv" && grep -q "gamma-night.timer disabled inactive" "$T/timers" && grep -q "beta-day.timer enabled active" "$T/timers"'
  ok "the state has date and reason" 'grep -qP "^gamma\tparked\t2026-01-2\d \d\d:\d\d\to.md\tlong pause\t" "$R/state/rules/WORK-STATE.tsv"'
  ok "no judge starts in a parked project" 'printf "REPO: %s\n" "$m" >"$brief"; ! guard J9999-GAMMA-X-AJ1 >/dev/null'
  ok "a parked project is not stopped" '! work stop gamma --order o.md'
  start gamma
  rc=$?
  ok "start of a parked project: branches, folders, rows and timers are back, archive gone" '[ $rc = 0 ] && [ "$(git -C $m rev-parse card/W9999-GAMMA-HALF)" = "$(cat "$T/half")" ] && has $h card/W9999-GAMMA-HALF && [ -d $T/gamma/wt/W9999-GAMMA-HALF ] && grep -q "^Q9999-GAMMA" "$R/state/out/v1/feed.tsv" && grep -q "gamma-night.timer enabled active" "$T/timers" && grep -q "gamma-old.timer disabled inactive" "$T/timers" && ! has $h refs/archive/gamma'
  ok "the contained branch is back after a park, too" '[ "$(git -C $T/gamma/wt/W9999-GAMMA-HALF-R0 symbolic-ref --short HEAD)" = card/W9999-GAMMA-HALF-R0 ] && has $h card/W9999-GAMMA-HALF-R0'
  commits >"$T/c1"
  ok "no commit is lost at the end either" '[ -z "$(comm -23 "$T/c0" "$T/c1")" ]'

  echo broken >>"$R/state/rules/WORK-STATE.tsv"
  ok "a table that cannot be read stops everything" '! work gate $a'

  note() { python3 -c "import sys, importlib.util as u; s=u.spec_from_file_location('o', sys.argv[1]); m=u.module_from_spec(s); s.loader.exec_module(m); print(m.halt_note(sys.argv[2]))" "$HERE/../gate/owner-activity.py" "$1"; }
  for t in "stop all work" "park the project for now" "pause all jobs" "stop the workers" "pause the project"; do
    ok "owner: '$t' -> reminder" 'note "$t" | grep -q "bin/main-ops/work"'
  done
  for t in "don't stop the work" "where can I park my car" "the build is red, fix all of it" "never stop working"; do
    ok "owner: '$t' -> nothing" '[ -z "$(note "$t")" ]'
  done
}

broken() {
  local p=gamma v=$1 n=$2 rc
  [ "$v" = stop ] && p=alpha
  T=$OUT/w.$v.${SLOT:-0}/t
  if [ -d "$T.new" ]; then
    rm -rf "$T" && cp -a "$T.new" "$T" && place
  else
    mkdir -p "$T" && ONLY=$p world && commits >"$T/c0"
    [ "$v" = start ] && park gamma
    cp -a "$T" "$T.new"
  fi
  : >"$T/log"
  WORK_DIE_AFTER=$n $v $p
  rc=$?
  [ $rc = 99 ] || {
    seen >"$OUT/$v.end"
    echo "END $v $(grep -c '^DO ' "$T/log") rc=$rc"; return
  }
  commits >"$T/c1"
  $v $p
  rc=$?
  commits >"$T/c2"
  seen >"$OUT/$v.$n"
  [ $rc = 0 ] && [ -z "$(comm -23 "$T/c0" "$T/c1")$(comm -23 "$T/c0" "$T/c2")" ] && echo "RAN $v $n" || { echo "BAD $v $n rc=$rc $(tail -3 "$T/log" | tr '\n' ' ')"; }
}

new() {
  [ -n "${WORK_KEEP:-}" ] && {
    T=$WORK_KEEP && mkdir "$T"; return
  }
  T=$(mktemp -d "${TMPDIR:-/tmp}/test-work.XXXXXX") && trap 'rm -rf "$T"' EXIT
}
mutant() {
  T=$(mktemp -d "${TMPDIR:-/tmp}/test-work-mut.XXXXXX") && trap 'rm -rf "$T"' EXIT
  ln -s "$HERE"/* "$T/" && rm "$T/work"
  python3 -c 'import sys; a = sys.argv; s = open(a[1]).read(); assert s.count(a[3]) == 1; open(a[2], "w").write(s.replace(a[3], a[4]))' \
    "$HERE/work" "$T/work" "$2" "$3" || {
      echo "FAIL mutant $1 does not fit the program any more"; return
    }
  if WORK_PROG=$T/work bash "$0" --story >"$T/out" 2>&1; then echo "FAIL mutant $1 is not seen"; else
    echo "ok   mutant $1 is seen by: $(grep -m1 '^FAIL' "$T/out" | cut -c6-90)"
  fi
}

case ${1:-} in
--mutant)
  case $2 in
  no-proof) mutant $2 'if inside(self.path, sha, "refs/heads/" + self.base):' 'if sha:' ;;
  push-believed) mutant $2 '        if r.on(r.remote, ref) == sha:
            return True' '        return True' ;;
  users-ignored) mutant $2 'use = in_use(path) or self.cards.owner(path)' 'use = ""' ;;
  files-ignored) mutant $2 'mine = only_here(path, r.path)' 'mine = []' ;;
  open-ignored) mutant $2 'elif int(n) and run.act("%s: commit' 'elif False and run.act("%s: commit' ;;
  far-files-ignored) mutant $2 'f=$(only "$1" "$3" |' 'f=$(true |' ;;
  mid-step-ignored) mutant $2 'return rc != 0 or any(os.path.lexists(x) for x in out.splitlines())' 'return False' ;;
  stacked-forgotten) mutant $2 '                    self.note(r, j, b, sha, trees.get(b, []), by[0])
' '' ;;
  esac
  exit 0
  ;;
--story)
  new
  story
  [ $fails = 0 ] || tail -40 "$T/log" >&2
  exit $((fails > 0))
  ;;
--lane)
  broken "$2" "$3"; exit 0
  ;;
esac

export OUT LANES=${LANES:-8}
OUT=$(mktemp -d "${TMPDIR:-/tmp}/test-work-out.XXXXXX")
trap 'rm -rf "$OUT"' EXIT
bash "$0" --story >"$OUT/story" 2>&1 &
story=$!
printf '%s\n' no-proof push-believed users-ignored files-ignored open-ignored far-files-ignored mid-step-ignored stacked-forgotten | xargs -P 8 -I{} bash "$0" --mutant {} >"$OUT/mutants" 2>&1 &
mutants=$!
printf '%s\n' stop park start | xargs -P 3 -I{} bash "$0" --lane {} 9999 >"$OUT/ends"
common=$(awk '$2=="stop"{print $3 - 10}' "$OUT/ends")
while read -r _ v n _; do
  for i in $(seq $([ "$v" = park ] && echo "$common" || echo 1) "$n"); do echo "$v $i"; done
done <"$OUT/ends" | xargs -P "$LANES" --process-slot-var=SLOT -L 1 bash "$0" --lane >"$OUT/lanes" 2>&1
wait $story
rc=$?
cat "$OUT/story"
grep -q FAIL "$OUT/story" && rc=1
wait $mutants
cat "$OUT/mutants"
[ "$(grep -c '^ok ' "$OUT/mutants")" = 8 ] || rc=1
for v in stop park start; do
  n=$(awk -v v=$v '$1=="END" && $2==v && $4=="rc=0"{print $3}' "$OUT/ends")
  good=$(grep -c "^RAN $v " "$OUT/lanes") same=0
  for f in "$OUT/$v".[0-9]*; do cmp -s "$f" "$OUT/$v.end" && same=$((same + 1)); done
  [ $v = park ] && n=$((n - common + 1))
  if [ "${n:-0}" -ge 8 ] && [ "$good" = "$n" ] && [ "$same" = "$n" ]; then
    echo "ok   $v broken off at $n steps and begun again: same end, no commit lost"
  else
    echo "FAIL $v: ${n:-no} steps, $good went on, $same with the same end: $(grep "BAD $v" "$OUT/lanes" | head -3)"
    for f in "$OUT/$v".[0-9]*; do cmp -s "$f" "$OUT/$v.end" || {
      diff "$OUT/$v.end" "$f" | head -8; break
    }; done
    rc=1
  fi
done
[ $rc = 0 ] && echo "test-work: ALL PASS" || echo "test-work: SOME FAIL"
exit $rc
