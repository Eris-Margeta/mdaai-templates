#!/bin/bash
# land-card.sh: merges a finished card into the main branch after a series of safety checks.
# Called by the lander, or by hand.
# Without it, broken, out-of-scope or private changes can slip into the main branch.
[ -z "${HTIM_STEP:-}" ] && HTIM_STEP=1 STEP_GUARD=${STEP_GUARD:-1} exec /opt/mdaai/hq/bin/main-ops/step-time land-card -- "$0" "$@"
main() {
  {
    set -u
    UK_N=0 UK_BD="" UK_FD=()
    untrack_keep() {
      local w=$1 prev=$2 cand=$3 p lk fd i=0
      UK_N=0 UK_BD="" UK_FD=()
      while IFS= read -r -d '' p; do
        [ -f "$R/$p" ] && [ ! -L "$R/$p" ] || continue
        git -C "$w" check-ignore -q --no-index -- "$p" 2>/dev/null || continue
        if [ -z "$UK_BD" ]; then UK_BD=$(mktemp -d "${TMPDIR:-/tmp}/untrack.XXXXXX") || return 1; fi
        fd=""
        lk="$R/$p.lock"
        if [ -f "$lk" ]; then
          exec {fd}>>"$lk" && flock -w 120 "$fd" || {
            untrack_restore
            echo "FAIL $ID untracked file lock busy: $p.lock"; return 1
          }
        fi
        mkdir -p "$UK_BD/$i" && cp -p "$R/$p" "$UK_BD/$i/f" || {
          untrack_restore
          echo "FAIL $ID cannot back up $p"; return 1
        }
        printf '%s' "$p" >"$UK_BD/$i/path"
        UK_FD[$i]=$fd
        i=$((i + 1))
        UK_N=$i
        if ! git -C "$R" diff --quiet HEAD -- "$p" 2>/dev/null; then
          git -C "$R" checkout -q HEAD -- "$p" || {
            untrack_restore
            echo "FAIL $ID cannot reset $p"; return 1
          }
        fi
      done < <(git -C "$w" diff --name-only -z --diff-filter=D "$prev" "$cand" 2>/dev/null)
      [ "$UK_N" -eq 0 ] || echo "NOTE $ID untracked kept on disk: $UK_N path(s)"
      return 0
    }
    untrack_restore() {
      local i p fd
      [ -n "$UK_BD" ] || return 0
      for ((i = 0; i < UK_N; i++)); do
        p=$(cat "$UK_BD/$i/path")
        mkdir -p "$(dirname "$R/$p")" && mv -f "$UK_BD/$i/f" "$R/$p"
        fd=${UK_FD[$i]:-}
        [ -z "$fd" ] || exec {fd}>&-
      done
      rm -rf "$UK_BD"
      UK_N=0 UK_BD="" UK_FD=()
    }
    company_smoke() {
      local w=$1 prev=$2 cand=$3 id=$4 log rc t
      log=${OUT:-/tmp}/$id.smoke.log
      if [ -n "${SITE_SMOKE_CMD:-}" ]; then
        (cd "$w" && bash -c "$SITE_SMOKE_CMD") >"$log" 2>&1
        rc=$?
      else
        [ -d "$HOME/.bun/bin" ] && PATH="$HOME/.bun/bin:$PATH"
        command -v bun >/dev/null 2>&1 || {
          echo "FAIL $id company-site smoke: bun missing (not on PATH, no \$HOME/.bun/bin)"; return 1
        }
        local mlink=""
        if [ ! -e "$w/node_modules" ] && [ -d "$R/node_modules" ]; then
          if cmp -s "$R/pnpm-lock.yaml" "$w/pnpm-lock.yaml"; then
            ln -s "$R/node_modules" "$w/node_modules" && mlink=$w/node_modules
          else
            echo "FAIL $id company-site smoke: deps differ from main (pnpm-lock.yaml): run bun install in $w"; return 1
          fi
        fi
        t=$(git -C "$w" diff --name-only "$prev" "$cand" -- 'scripts/*.test.mjs' 'tests/*.test.mjs' 'tests/**/*.test.mjs' 2>/dev/null | while read -r f; do [ -f "$w/$f" ] && printf '%s ' "$f"; done)
        (cd "$w" && bun run check && { [ -z "$t" ] || bun test $t; }) >"$log" 2>&1
        rc=$?
        [ -n "$mlink" ] && [ -L "$mlink" ] && rm -f "$mlink"
      fi
      [ $rc -eq 0 ] || {
        echo "FAIL $id company-site smoke exit $rc (typecheck + own tests) log=$log"; return 1
      }
      echo "PASS $id company-site smoke (full verify deferred to the land group)"
    }
    cglane_touched() {
      local r=$1 b=$2 t=$3 lanes=$4 set f
      set="bin/main-ops/cardgate.py bin/main-ops/cardgate_lane.py bin/main-ops/claude-worker.sh bin/main-ops/files_spec.py bin/main-ops/testfiles_gate.py"
      [ -f "$lanes" ] && set="$set $(grep -v '^#' "$lanes" | awk -F'\t' '{n=split($3,a,","); for(i=1;i<=n;i++) if(a[i]!="") print "bin/main-ops/" a[i]}' | tr '\n' ' ')"
      git -C "$r" diff --name-only "$b" "$t" 2>/dev/null | while read -r f; do
        for s in $set; do [ "$f" = "$s" ] && {
          echo hit; break
        }; done
      done | grep -q hit
    }
    cgstamp() {
      local l=$1
      if [ -n "$cgpfp" ] && python3 -I "$HERE/cardgate.py" lanegreen check "$l" "$cgpfp"; then
        echo "REUSE $ID cardgate lane $l post-merge stamp only, tree fp=${cgpfp:0:12} already green"
        if [ -n "${LAND_CGLANE_CMD:-}" ]; then
          bash "$LAND_CGLANE_CMD" "$l" stamp >>"$OUT/$ID.cglane-$l.log" 2>&1
        else CARDGATE_ROOT="$R/state/cards" python3 -I "$R/bin/main-ops/cardgate.py" stamp "$l" >>"$OUT/$ID.cglane-$l.log" 2>&1; fi ||
          echo "WARN $ID lane $l stamp failed: run bin/main-ops/test-cardgate-lane.sh $l"
        return 0
      fi
      if [ -n "${LAND_CGLANE_CMD:-}" ]; then
        bash "$LAND_CGLANE_CMD" "$l" post >>"$OUT/$ID.cglane-$l.log" 2>&1
      else
        LANE_CHECK_INBOX=$R/state/inbox/inbox.tsv bash "$R/bin/main-ops/test-cardgate-lane.sh" "$l" >>"$OUT/$ID.cglane-$l.log" 2>&1
      fi && { [ -z "$cgpfp" ] || python3 -I "$HERE/cardgate.py" lanegreen record "$l" "$cgpfp"; } || echo "WARN $ID lane $l stamp failed: run bin/main-ops/test-cardgate-lane.sh $l"
    }
    cglane_names() { grep -v '^#' "$1" 2>/dev/null | awk -F'\t' 'NF>=2 && $1!="" {print $1}'; }
    group_cmd() { printf '%s' "${SITE_VERIFY_CMD:-node scripts/verify.mjs}"; }
    group_verify() {
      local repo grp gdir tsv head first base tmp bad card rc
      repo=$(cd -- "$1" && pwd -P) || return 1
      grp=$2
      gdir=${MDAAI_ROOT:-$HERE/../..}/state/jobs/groups
      tsv=$gdir/$grp.tsv
      [ -s "$tsv" ] || {
        echo "FAIL group $grp: no landed cards recorded ($tsv)"; return 1
      }
      git -C "$repo" diff --quiet HEAD 2>/dev/null || {
        echo "FAIL group $grp: $repo has uncommitted changes"; return 1
      }
      head=$(git -C "$repo" rev-parse HEAD) || return 1
      rm -f "$gdir/$grp.verified"
      local stamp="" sg=${SITE_GATE_BIN:-$HERE/site-gate}
      if [ "${repo##*/}" = company-site ] && [ -z "${SITE_VERIFY_CMD:-}" ]; then
        stamp=${MDAAI_ROOT:-$HERE/../..}/state/release/stamps/company-site/$head.json
        SITE_DETACHED=1 "$sg" company-site "$head" --here >"$gdir/$grp.verify.log" 2>&1
        rc=$?
        if [ $rc -eq 0 ] && ! python3 -I -c 'import json,sys;j=json.load(open(sys.argv[1]));sys.exit(0 if j.get("result")=="pass" and j.get("sha")==sys.argv[2] else 1)' "$stamp" "$head" 2>/dev/null; then
          echo "RED group $grp: site-gate rc 0 but no pass stamp for ${head:0:12} ($stamp)" >>"$gdir/$grp.verify.log"
          rc=3
        fi
      else
        (cd "$repo" && bash -c "$(group_cmd)") >"$gdir/$grp.verify.log" 2>&1
        rc=$?
      fi
      if [ $rc -eq 0 ]; then
        printf '%s\n' "$head" >"$gdir/$grp.verified"
        echo "PASS group $grp verify green at ${head:0:12}; push allowed (MAIN pushes)${stamp:+; site-gate stamp=$stamp}"; return 0
      fi
      echo "RED group $grp verify exit $rc at ${head:0:12}; bisecting (log=$gdir/$grp.verify.log)"
      first=$(head -1 "$tsv" | cut -f2)
      base=$(git -C "$repo" rev-parse "$first^1" 2>/dev/null) || {
        echo "FAIL group $grp: cannot find the commit before the group"; return 1
      }
      tmp=$(mktemp -d "${TMPDIR:-/tmp}/gverify.XXXX") || return 1
      git -C "$repo" worktree add -q --detach "$tmp/wt" "$head" || {
        rm -rf "$tmp"; return 1
      }
      git -C "$tmp/wt" bisect start --first-parent "$head" "$base" >/dev/null 2>&1
      git -C "$tmp/wt" bisect run bash -c "$(group_cmd)" >"$tmp/bisect.log" 2>&1
      bad=$(git -C "$tmp/wt" rev-parse refs/bisect/bad 2>/dev/null)
      git -C "$tmp/wt" bisect reset >/dev/null 2>&1
      git -C "$repo" worktree remove --force "$tmp/wt" 2>/dev/null
      rm -rf "$tmp"
      card=$(awk -F'\t' -v b="$bad" '$2==b{print $1; exit}' "$tsv")
      echo "BAD group $grp first bad card: ${card:-unknown} (commit ${bad:0:12}); push NOT allowed"
      return 1
    }
    push_allowed() {
      local repo=$1 grp=$2 f
      f=${MDAAI_ROOT:-$HERE/../..}/state/jobs/groups/$grp.verified
      [ -f "$f" ] && [ "$(cat "$f")" = "$(git -C "$repo" rev-parse HEAD)" ] && {
        echo "PUSH-OK group $grp"; return 0
      }
      echo "PUSH-REFUSED group $grp: no green group verify for HEAD"; return 1
    }
    HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
    case "${1:-}" in
    --group-verify)
      group_verify "${2:?repo}" "${3:?group}"; exit $?
      ;;
    --push-allowed)
      push_allowed "${2:?repo}" "${3:?group}"; exit $?
      ;;
    esac
    export PATH="$HOME/.cargo/bin:$HOME/.local/bin:$HOME/go/bin:/usr/local/go/bin:$PATH"
    R=$(cd -- "$1" && pwd -P) || exit 1
    ID=$2
    MSG=${3:-"land $2 (no message given; see state/workers/$2.result)"}
    HERE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd) || exit 1
    [ -e "$R/.git" ] || python3 -I -c 'import sys; sys.path.insert(0, sys.argv[2]); import examplelib_land as g
try: p = g.place_for(sys.argv[1])
except g.Refusal as e: sys.exit(str(e))
sys.exit(0 if p else 1)' "$R" "$HERE" || {
      echo "FAIL $ID: $(basename "$R") is no git checkout and not a place in ops/examplelib-places.json"; exit 1
    }
    gitlock_retry() {
      local out rc
      out=$(python3 -I "$HERE/githyg.py" gitlock "$R" "$ID" 2>&1)
      rc=$?
      case "$out" in
      REMOVED*)
        echo "GITLOCK removed ${out#REMOVED }"
        "$@" >/dev/null 2>&1; return $?
        ;;
      NONE*) return 1 ;;
      *)
        git -C "$R" merge --abort 2>/dev/null
        echo "FAIL $ID WHY:GITLOCK ${out%% age=*}"; exit 1
        ;;
      esac
    }
    python3 -I "$HERE/land-guard" "$ID" || exit 3
    W=${CARD_WORKTREE_BASE:-$(python3 "$HERE/card-worktree" --base)}
    [ -n "$W" ] || exit 1
    W=$W/$ID
    found=$(git -C "$R" worktree list --porcelain 2>/dev/null | awk -v b="branch refs/heads/card/$ID" '/^worktree /{w=substr($0,10)} $0==b{print w; exit}')
    [ -n "$found" ] && [ -d "$found" ] && W=$found
    merged_proof() {
      local tip
      if tip=$(git -C "$R" rev-parse -q --verify "refs/heads/card/$ID"); then
        git -C "$R" rev-list --merges --parents HEAD | awk -v t="$tip" '{for (i = 3; i <= NF; i++) if ($i == t) f = 1} END {exit !f}'
      else
        git -C "$R" log --merges --first-parent --format=%s HEAD | grep -xE "Merge branch '(refs/heads/)?card/${ID//./[.]}'( into .*)?" >/dev/null
      fi
    }
    GONE=0
    [ ! -d "$W" ] && merged_proof && GONE=1
    uib=$R
    [ -e "$R/.git" ] || [ "$GONE" = 1 ] || uib=$(git -C "$W" rev-parse --path-format=absolute --git-common-dir)
    [ "$GONE" = 1 ] || uig=$(python3 -I "$HERE/ui-gate" "$ID" "$R" "$W" "$(git -C "$uib" rev-parse HEAD)" 2>&1) || {
      echo "$uig"; exit 5
    }
    [ "$R" = /opt/mdaai/hq ] && ! git -C "$R" diff --quiet HEAD -- private/orders/INDEX.md 2>/dev/null && git -C "$R" commit -q -m "orders: index refresh (pre-land $ID)" -- private/orders/INDEX.md
    OUT=${MDAAI_ROOT:-$HERE/../..}/state/jobs
    umask 022
    hp=$(git -C "$R" config --local core.hooksPath 2>/dev/null)
    [ "${hp#./}" = .husky/_ ] && git -C "$R" config --local --unset core.hooksPath
    mkdir -p "$OUT"
    T0=$(date +%s)
    T1=$T0
    REG_ATTR="" T2=""
    PH_LIST="" PH_LAST=$T0
    phase() {
      local n
      n=$(date +%s)
      PH_LIST="${PH_LIST:+$PH_LIST,}$1:$((n - PH_LAST))"
      PH_LAST=$n
    }
    land_log() {
      [ -n "${REG_ATTR:-}" ] && rm -f "$REG_ATTR"
      printf '%s %q repo=%q rc=%d wait=%ds hold=%ds phases=%s\n' "$(date -Iseconds)" "$ID" "${R##*/}" \
        "$1" "$((T1 - T0))" "$((${T2:-$(date +%s)} - T1))" "${PH_LIST:--}" >>"$OUT/land-timing.log" 2>/dev/null
    }
    WT_COMMON=""
    wt_unlock() {
      [ -z "$WT_COMMON" ] || git --git-dir="$WT_COMMON" worktree unlock "$W" 2>/dev/null
      WT_COMMON=""
    }
    trap 'rc=$?; wt_unlock; land_log $rc' EXIT
    CLOCK="$OUT/.land-card-${ID//[^A-Za-z0-9._-]/_}.lock"
    exec 8>>"$CLOCK"
    if ! flock -n 8; then
      printf 'FAIL %q WHY:LANDING-ALREADY holder=%s\n' "$ID" "$(tr '\n' ' ' <"$CLOCK" 2>/dev/null | cut -c1-200)"; exit 1
    fi
    old=$(cat "$CLOCK" 2>/dev/null)
    oldpid=$(printf '%s' "$old" | sed -n 's/.*pid=\([0-9]*\).*/\1/p')
    [ -n "$oldpid" ] && ! kill -0 "$oldpid" 2>/dev/null && printf '%s\tland-card\t%s\tWARN\t-\tstale land lock of %s taken over (holder dead: %s)\tbin/main-ops/land-card.sh\n' \
      "$(TZ=${TZ:-UTC} date '+%F %T')" "$ID" "$ID" "$old" >>"${MDAAI_ROOT:-$HERE/../..}/state/inbox/inbox.tsv" 2>/dev/null
    printf 'unit=%s pid=%s since=%s\n' "$(ps -o unit= -p $$ 2>/dev/null | tr -d ' ')" "$$" "$(date -Iseconds)" >"$CLOCK"
    PINNED=$(grep -rl -- "$W/" /run/user/$(id -u)/systemd/user "$HOME/.config/systemd/user" 2>/dev/null | head -3 | tr '\n' ' ')
    [ -n "$PINNED" ] && {
      printf 'FAIL %q: systemd units still run from %q (%q); repoint them to the landed path first\n' "$ID" "$W" "$PINNED"; exit 1
    }
    branch_cleanup() {
      git -C "$R" show-ref --verify -q "refs/heads/card/$ID" || return 0
      if ! git -C "$R" branch -qd "card/$ID" 2>/dev/null; then
        if git -C "$R" merge-base --is-ancestor "card/$ID" HEAD 2>/dev/null; then
          printf '%s\t%s\t%s\n' "$R" "card/$ID" "$ID" >>"$OUT/PENDING-PUSH.tsv"
          echo "PENDING-PUSH card/$ID"
        else
          echo "FAIL branch -d"; exit 1
        fi
      fi
      "$HERE/prune-card-remote" "$R" "card/$ID" || true
    }
    TRASH= TROOT="${CARD_WORKTREE_BASE:-$(python3 "$HERE/card-worktree" --base)}/.land-trash"
    purge() {
      local root=${TRASH:-${TROOT:-}/x}
      root=${root%/*}
      [ -n "$TRASH" ] || [ -d "$root" ] || return 0
      local pcmd='drop() ( exec 7<"$1" && flock -n 7 || exit 0; chmod -R u+w "$1" 2>/dev/null; rm -rf "$1" )
[ -z "$1" ] || drop "$1"
case $2 in
/opt/mdaai/work/worktrees/.land-trash)
for f in "$2"/*/.land-pid; do [ -f "$f" ] && read -r p <"$f" && [ ! -d "/proc/$p" ] && drop "$(dirname "$f")"; done
find "$2" -mindepth 1 -maxdepth 1 -mmin +360 \( -type l -o -exec chmod -R u+w {} + \) -exec rm -rf {} + ;;
*) echo "purge: no sweep outside the land trash: [$2]" ;;
esac'
      if command -v systemd-run >/dev/null 2>&1 &&
        systemd-run --user --collect --quiet --unit "mdaai-trash-${ID}-$$" nice -n 19 ionice -c2 -n7 \
          bash -c "$pcmd" _ "$TRASH" "$root" </dev/null >/dev/null 2>&1 9>&- 8>&-; then
        return 0
      fi
      (
        lfd=${LANDER_LOCK_FD:-}
        [[ $lfd =~ ^[0-9]+$ ]] && exec {lfd}>&-
        setsid nice -n 19 ionice -c2 -n7 bash -c "$pcmd" _ "$TRASH" "$root" </dev/null >/dev/null 2>&1 9>&- 8>&- &
      )
      return 0
    }
    retire() {
      local dev root
      [ -n "$wgd" ] && [ "$wgd" != "$wcd" ] && [ ! -e "$wgd/locked" ] || return 1
      dev=$(stat -c %d "$W") || return 1
      for root in "$TROOT" "${W%/*}/.land-trash"; do
        TRASH="$root/$ID.$$"
        mkdir -p "$TRASH" && [ "$(stat -c %d "$TRASH")" = "$dev" ] && break
        rmdir "$TRASH" 2>/dev/null
        TRASH=
      done
      [ -n "$TRASH" ] || return 1
      echo $$ >"$TRASH/.land-pid"
      chmod u+w "$W" 2>/dev/null
      mv -T "$W" "$TRASH/0" || return 1
      git --git-dir="$wcd" worktree prune
    }
    landed_record() {
      grep -qxF "$ID" "$OUT/LANDED.txt" 2>/dev/null || echo "$ID" >>"$OUT/LANDED.txt"
      python3 -I "$HERE/cardgate.py" release "$ID" LANDED >/dev/null 2>&1 || true
    }
    lock_back() {
      flock -u 9
      exec 9>&-
      T2=$(date +%s)
    }
    gone_cleanup() {
      echo "WARN $ID worktree folder already gone ($W); merge proven in base, landed"
      wt_unlock
      git -C "$R" worktree unlock "$W" 2>/dev/null
      git -C "$R" worktree remove --force "${found:-$W}" 2>/dev/null
      branch_cleanup
    }
    if [ "$GONE" = 1 ]; then
      gone_cleanup
      landed_record
      purge
      echo "PASS landed $ID (already merged)"
      exit 0
    fi
    wgd=$(git -C "$W" rev-parse --path-format=absolute --git-dir 2>/dev/null)
    wcd=$(git -C "$W" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)
    if [ -d "$W" ] && [ -n "$wgd" ] && [ "$wgd" != "$wcd" ]; then
      il=$wgd/index.lock
      if [ -f "$il" ] && [ ! -s "$il" ] && age=$(($(date +%s) - $(stat -c %Y "$il"))) && [ "$age" -gt 120 ] &&
        [ -z "$(find /proc/[0-9]*/fd -lname "$(readlink -f "$il")" -print -quit 2>/dev/null)" ]; then
        rm -f "$il" && echo "INDEXLOCK removed $il (empty, age ${age}s, no holder)"
      fi
      grep -q '^land-card ' "$wgd/locked" 2>/dev/null && git --git-dir="$wcd" worktree unlock "$W" 2>/dev/null
      git --git-dir="$wcd" worktree lock --reason "land-card pid=$$" "$W" 2>/dev/null && WT_COMMON=$wcd
    fi
    ignored() { git -C "$W" ls-files -z --others --ignored --exclude-standard --directory 2>/dev/null; }
    writable() {
      local d args=()
      while IFS= read -r -d '' d; do
        case $d in */) ;; *) continue ;; esac
        case $d in *[][*?\\]*) continue ;; esac
        args+=(-path "$W/${d%/}" -prune -o)
      done < <(ignored)
      find "$W" "${args[@]}" ! -perm -u+w -exec chmod u+w {} + 2>/dev/null
      return 0
    }
    keep_private() {
      [ -d "$W/.private" ] || return 0
      local K="/opt/mdaai/work/outbox/$ID/private"
      mkdir -p "$K" || return 0
      (cd "$W/.private" && find . -name node_modules -prune -o -type f -print0 | cpio -0pdm --quiet "$K" 2>/dev/null) || cp -a "$W/.private/." "$K/" 2>/dev/null
      return 0
    }
    postland_bun() {
      local bun_out="${MDAAI_ROOT:-$HERE/../..}/state/out"
      local bun_id="${ID//[^A-Za-z0-9._-]/_}"
      local bun_log="$bun_out/postland-bun-${bun_id}.log"
      local bun_path=$PATH
      [ -d "$HOME/.bun/bin" ] && bun_path="$bun_path:$HOME/.bun/bin"
      mkdir -p "$bun_out" 2>/dev/null || true
      local bcmd='mkdir -p "$(dirname "$2")" && {
        printf "%s start id=%s repo=%s\n" "$(date -Iseconds)" "$3" "$1"
        cd "$1" && bun install --frozen-lockfile
        rc=$?
        printf "%s done id=%s rc=%d\n" "$(date -Iseconds)" "$3" "$rc"
        exit "$rc"
      } >>"$2" 2>&1'
      if command -v systemd-run >/dev/null 2>&1 &&
        systemd-run --user --collect --quiet --unit "mdaai-bun-${bun_id}-$$" \
          -E PATH="$bun_path" -E HOME="$HOME" nice -n 19 ionice -c2 -n7 \
          bash -c "$bcmd" _ "$R" "$bun_log" "$ID" </dev/null >/dev/null 2>&1 9>&- 8>&-; then
        return 0
      fi
      PATH="$bun_path" setsid nice -n 19 ionice -c2 -n7 bash -c "$bcmd" _ "$R" "$bun_log" "$ID" \
        </dev/null >/dev/null 2>&1 9>&- 8>&- &
      return 0
    }
    # Read-only prewarm of the card tree before queueing (no optional index locks): shortens the locked git add/status.
    [ -d "$W" ] && GIT_OPTIONAL_LOCKS=0 git -C "$W" status --porcelain >/dev/null 2>&1
    cgroot=${LAND_CGLANE_ROOT:-/opt/mdaai/hq}
    cglane_run() {
      local cgrev=$1
      cgcmd=${LAND_CGLANE_CMD:-}
      mkdir -p "$OUT" 2>/dev/null
      cgpids=() cglist=() cgfps=()
      cgreuse=1
      [ -z "$cgcmd" ] || [ -n "${LAND_CGLANE_GREEN_DIR:-}" ] || cgreuse=0
      [ -z "${LAND_CGLANE_GREEN_DIR:-}" ] || export CARDGATE_LANEGREEN_DIR=$LAND_CGLANE_GREEN_DIR
      cgfp=""
      [ "$cgreuse" = 0 ] || cgfp=$(python3 -I "$HERE/cardgate.py" lanegreen fp "$R" "$cgrev" 2>/dev/null) || cgfp=""
      for l in $(cglane_names "$W/state/rules/CARD-LANES.tsv"); do
        if [ -n "$cgfp" ] && python3 -I "$HERE/cardgate.py" lanegreen check "$l" "$cgfp"; then
          echo "REUSE $ID cardgate lane $l conformance green on identical tree fp=${cgfp:0:12} (skipped re-run)"
          continue
        fi
        if [ -n "$cgcmd" ]; then
          CARDGATE_TEST_D=$W TEST_NO_STAMP=1 CARD_LANES=$W/state/rules/CARD-LANES.tsv bash "$cgcmd" "$l" pre >"$OUT/$ID.cglane-$l.log" 2>&1 &
        else
          LANE_CHECK_INBOX=$R/state/inbox/inbox.tsv CARDGATE_TEST_D=$W TEST_NO_STAMP=1 CARD_LANES=$W/state/rules/CARD-LANES.tsv bash "$W/bin/main-ops/test-cardgate-lane.sh" "$l" >"$OUT/$ID.cglane-$l.log" 2>&1 &
        fi
        cgpids+=($!) cglist+=("$l")
      done
      cgbad=0
      for i in "${!cgpids[@]}"; do
        wait "${cgpids[$i]}" && { [ -z "$cgfp" ] || python3 -I "$HERE/cardgate.py" lanegreen record "${cglist[$i]}" "$cgfp"; } || {
          echo "FAIL $ID cardgate lane ${cglist[$i]} conformance red (log $OUT/$ID.cglane-${cglist[$i]}.log)"
          cgbad=1
        }
      done
      [ "$cgbad" = 0 ] || return 1
      return 0
    }
    if [ -d "$W" ] && [ "$R" = "$cgroot" ] && [ "${LAND_CGLANE_SKIP:-0}" != 1 ] && { [ -z "${LAND_CGLANE_CMD:-}" ] || [ -n "${LAND_CGLANE_GREEN_DIR:-}" ]; } && [ -z "$(git -C "$W" status --porcelain --untracked-files=all -- bin/main-ops state/rules/CARD-LANES.tsv 2>/dev/null)" ]; then
      pl_tip=$(git -C "$W" rev-parse --verify HEAD 2>/dev/null) && pl_base=$(git -C "$W" merge-base "$(git -C "$R" rev-parse HEAD)" "$pl_tip" 2>/dev/null) &&
        [ "$pl_tip" != "$pl_base" ] && cglane_touched "$R" "$pl_base" "$pl_tip" "$W/state/rules/CARD-LANES.tsv" &&
        { cglane_run "$pl_tip" || exit 1; }
    fi
    phase prelock-cglane
    exec 9>"$OUT/.land-$(basename "$R").lock"
    "$(dirname "$(readlink -f "$0")")/qwait-flock" 9 "land-lock:$(basename "$R")" || {
      echo "FAIL land-lock wait over QWAIT cap ($(basename "$R"))"
      exit 75
    }
    phase lockwait
    if [ -n "${FREE_EXPECTED_BASE:-}" ] && [ "$(git -C "$R" rev-parse HEAD)" != "$FREE_EXPECTED_BASE" ]; then
      echo "FAIL free card base moved; regenerate and re-gate"; exit 1
    fi
    export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=gc.auto GIT_CONFIG_VALUE_0=0 GIT_CONFIG_KEY_1=maintenance.auto GIT_CONFIG_VALUE_1=false
    regfile=${CARDGATE_ROOT:-${MDAAI_ROOT:-$HERE/../..}/state/cards}/APPEND-ONLY.tsv
    if [ -f "$regfile" ]; then
      reg_paths=$(CARDGATE_ROOT="$(dirname "$regfile")" python3 -I -c '
import sys; sys.path.insert(0, sys.argv[1]); import cardgate
k = cardgate.repo_key(sys.argv[2])
for p in sorted(cardgate.append_only_paths(k)):
    print(p)
' "$HERE" "$R" 2>/dev/null || true)
      if [ -n "$reg_paths" ]; then
        existing_attr=$(git -C "$R" config --get core.attributesFile 2>/dev/null || true)
        if [ -n "$existing_attr" ]; then
          echo "NOTE $ID regunion skipped: core.attributesFile already set ($existing_attr)"
        else
          REG_ATTR=$(mktemp "${TMPDIR:-/tmp}/land-regattr-${ID//[^A-Za-z0-9._-]/_}.XXXXXX") || exit 1
          while IFS= read -r rp; do
            [ -n "$rp" ] && printf '/%s merge=regunion\n' "$rp"
          done <<<"$reg_paths" >"$REG_ATTR"
          export GIT_CONFIG_COUNT=4 \
            GIT_CONFIG_KEY_2=merge.regunion.driver GIT_CONFIG_VALUE_2="python3 -I '$HERE/regmerge.py' %O %A %B %P" \
            GIT_CONFIG_KEY_3=core.attributesFile GIT_CONFIG_VALUE_3="$REG_ATTR"
        fi
      fi
    fi
    T1=$(date +%s)
    [ -d "$W" ] || {
      echo "FAIL no worktree $W"; exit 1
    }
    if up=$(git -C "$R" rev-parse --abbrev-ref --symbolic-full-name '@{u}' 2>/dev/null); then
      timeout 60 git -C "$R" fetch -q "${up%%/*}" 2>/dev/null
      behind=$(git -C "$R" rev-list --count "HEAD..$up" 2>/dev/null || echo 0)
      if [ "${behind:-0}" -gt 0 ]; then
        if [ -n "$(git -C "$R" status --porcelain --untracked-files=no)" ]; then
          echo "FAIL $ID: $R behind $up by $behind and has tracked changes"; exit 1
        fi
        git -C "$R" merge -q --ff-only "$up" 2>/dev/null || git -C "$R" merge -q --no-edit "$up" >/dev/null 2>&1 || gitlock_retry git -C "$R" merge -q --no-edit "$up" || {
          git -C "$R" merge --abort 2>/dev/null
          echo "FAIL $ID: $R is $behind behind $up and the catch-up merge conflicts (resolve by hand)"; exit 1
        }
        echo "NOTE $ID: caught up $R with $up ($behind commits)"
      fi
    fi
    card_branch="refs/heads/card/$ID"
    [ "$(git -C "$W" rev-parse --show-toplevel 2>/dev/null)" -ef "$W" ] && [ ! "$W" -ef "$R" ] &&
      [ "$(git -C "$W" rev-parse --path-format=absolute --git-common-dir)" -ef "$(git -C "$R" rev-parse --path-format=absolute --git-common-dir)" ] || {
      echo "FAIL $ID: $W is not a separate worktree of $R"; exit 1
    }
    [ "$(git -C "$W" symbolic-ref -q HEAD)" = "$card_branch" ] || {
      echo "FAIL $ID: worktree is not on $card_branch"; exit 1
    }
    writable
    git -C "$W" add -A || {
      echo "FAIL develop card changes"; exit 1
    }
    while IFS= read -r -d '' rf; do
      git -C "$W" reset -q -- "$rf"
    done < <(git -C "$W" diff --cached --name-only -z --diff-filter=d | grep -zE '(^|/)__pycache__/|\.py[co]$|(^|/)\.DS_Store$|(^|/)[^/]+_TTrace_[0-9]+\.(tla|bin)$')
    bad=$(
      git -C "$W" diff --cached --raw | awk '$2=="160000"{print $6}'
      git -C "$W" diff --cached --name-only | grep -E '(^|/)\.exp-test-|(^|/)\.scratch/|^\.card-inputs/'
    )
    if [ "$R" != /opt/mdaai/hq ]; then ma=$(git -C "$W" diff --cached --name-only | grep -E '^bin/main-ops(/|$)' | head -3 | tr '\n' ' '); else ma=$(git -C "$W" diff --cached --raw | awk '$2=="120000" && $6=="bin/main-ops"{print $6}'); fi
    [ -n "$ma" ] && bad="$bad $ma"
    if [ "$R" = "${LAND_LIVE_ROOT:-/opt/mdaai/hq}" ]; then
      own=$(git -C "$W" diff --name-only "$(git -C "$W" merge-base HEAD "$(git -C "$R" rev-parse HEAD)" 2>/dev/null || git -C "$R" rev-parse HEAD)" HEAD 2>/dev/null)
      der=$(git -C "$W" diff --cached --name-only | grep -E '^(state/cards/[^/]*\.(tsv|json)|private/main/ENTRY[^/]*\.md|state/out/|state/inbox/|\.htim/)' | grep -vxF -f <(printf '%s\n' "$own" | sed '/^$/d') 2>/dev/null)
      [ -n "$der" ] && bad="$bad $der"
    fi
    if [ -n "$bad" ]; then
      git -C "$W" reset -q
      echo "FAIL residue staged: $(echo "$bad" | head -3 | tr '\n' ' ')(delete it in $W, rerun)"; exit 1
    fi
    bash "$HERE/target-guard.sh" "$W" "$R" || {
      git -C "$W" reset -q; exit 1
    }
    mig=$(git -C "$W" diff --cached --name-status -M "$(git -C "$W" merge-base HEAD "$(git -C "$R" rev-parse HEAD)" 2>/dev/null || git -C "$R" rev-parse HEAD)" 2>/dev/null | awk '$1!="A" && $0 ~ /migrations\/[0-9]+_[^\/]*\.sql/' | head -3 | tr '\n' ' ')
    if [ -n "$mig" ] && [ "${LAND_MIGRATIONS_OK:-}" != "$ID" ]; then
      git -C "$W" reset -q
      echo "FAIL $ID renames/edits released migrations: $mig(append-only; rerun with LAND_MIGRATIONS_OK=$ID only for a deliberate repair)"; exit 1
    fi
    rules=$({
      git -C "$W" diff --cached --name-only
      git -C "$W" diff --name-only "$(git -C "$R" rev-parse HEAD)...HEAD" 2>/dev/null
    } | grep -E '^state/rules/|^state/jobs/prompts/src/_PREFIX\.md$' | sort -u)
    if [ -n "$rules" ] && [ "$R" = "${LAND_LIVE_ROOT:-/opt/mdaai/hq}" ]; then
      fcb="$R/state/workers/$ID.brief.md"
      [ -f "$fcb" ] || fcb="$R/state/jobs/prompts/src/$ID.md"
      [ -f "$fcb" ] && rules=$(printf '%s\n' "$rules" | python3 -I -c '
import sys,re
ents=set()
for l in open(sys.argv[1],errors="replace"):
    m=re.match(r"(FILES|NEW):(.*)",l)
    if m:
        ents.update(t.strip() for t in re.split(r"[,\s]+",m.group(2).replace("`","")) if t.strip())
print(" ".join(p for p in sys.stdin.read().split() if p not in ents))' "$fcb")
    fi
    if [ -n "${rules// /}" ] && [ "${LAND_RULES_OK:-}" != "$ID" ]; then
      git -C "$W" reset -q
      echo "FAIL $ID changes MAIN rules: $(echo $rules | cut -c1-160) (review, then rerun with LAND_RULES_OK=$ID)"; exit 1
    fi
    if [ "$R" = "${LAND_LIVE_ROOT:-/opt/mdaai/hq}" ]; then
      ownp=$({
        git -C "$W" diff --cached --name-only
        git -C "$W" diff --name-only "$(git -C "$R" rev-parse HEAD)...HEAD" 2>/dev/null
      } | sed '/^$/d' | sort -u)
      lst=$(printf '%s\n' "$ownp" | grep -E '^(state/cards/|state/main/|state/owner/|state/inbox/|private/)' | head -3 | tr '\n' ' ')
      if [ -n "$lst" ] && [ "${LAND_STATE_OK:-}" != "$ID" ]; then
        git -C "$W" reset -q
        echo "FAIL $ID WHY:OUTOFSCOPE live-state ${lst}(generated/live state is never landed from a card; deliberate repair: rerun with LAND_STATE_OK=$ID)"; exit 1
      fi
      brief="$R/state/workers/$ID.brief.md"
      [ -f "$brief" ] || brief="$R/state/jobs/prompts/src/$ID.md"
      if [ -f "$brief" ] && grep -qE '^(FILES):' "$brief" && [ "${LAND_SCOPE_OK:-}" != "$ID" ]; then
        oos=$(printf '%s\n' "$ownp" | python3 -I -c '
import sys,re,fnmatch
ents=[]
for l in open(sys.argv[1],errors="replace"):
    m=re.match(r"(FILES|NEW|TESTFILES|OUT):(.*)",l)
    if m:
        for t in re.split(r"[,\s]+",m.group(2).replace("`","")):
            t=t.strip().rstrip("/")
            if t: ents.append(t)
def ok(p):
    return any(p==e or p.startswith(e+"/") or fnmatch.fnmatch(p,e) for e in ents)
print(" ".join([p for p in sys.stdin.read().split("\n") if p and not ok(p)][:3]))' "$brief")
        if [ -n "$oos" ]; then
          git -C "$W" reset -q
          echo "FAIL $ID WHY:OUTOFSCOPE $oos not in FILES/NEW/TESTFILES (rerun with LAND_SCOPE_OK=$ID after review)"; exit 1
        fi
      fi
    fi
    if ! git -C "$W" diff --cached --quiet; then
      git -C "$W" commit -qm "$MSG" || {
        echo "FAIL commit"; exit 1
      }
    fi
    if [ "${R##*/}" = exampletool-public ] && [ -f "$W/Cargo.toml" ]; then
      command -v cargo >/dev/null || {
        echo "FAIL $ID cargo not on PATH (env, not the card)"; exit 1
      }
      (cd "$W" && cargo fmt --all --check >/dev/null 2>&1) || {
        echo "FAIL $ID cargo fmt --check (run cargo fmt in $W, commit, rerun)"; exit 1
      }
      (cd "$W" && CARGO_TARGET_DIR="${EXAMPLETOOL_LAND_TARGET:-$R/target}" cargo clippy -q --workspace --locked --exclude exampletool-desktop --exclude exampletool-desktop-api --all-targets -- -D warnings >/dev/null 2>&1) || {
        echo "FAIL $ID clippy -D warnings (fix in $W, commit, rerun)"; exit 1
      }
    fi
    previous=$(git -C "$R" rev-parse --verify HEAD) || exit 1
    if [ -n "${FREE_EXPECTED_BASE:-}" ] && [ "$previous" != "$FREE_EXPECTED_BASE" ]; then
      echo "FAIL free card base moved; regenerate and re-gate"; exit 1
    fi
    card_tip=$(git -C "$W" rev-parse --verify HEAD) || exit 1
    base=$(git -C "$W" merge-base "$previous" "$card_tip") || {
      echo "FAIL $ID: cannot find merge base"; exit 1
    }
    [ "$card_tip" != "$base" ] || {
      echo "FAIL $ID: card has no commits to land and no changes to commit"; exit 1
    }
    if [ "${R##*/}" = shopapp ]; then
      python3 "$HERE/ci_local_core.py" gate --state "${MDAAI_ROOT:-$HERE/../..}/state" --repo "$W" --id "$ID" --tip "$card_tip" --base "$base" || exit 1
    fi
    candidate=$(git -C "$W" rev-parse --verify HEAD) || exit 1
    phase guards
    landed=$(git -C "$W" rev-parse --short=12 "$candidate") || exit 1
    if [ "${R##*/}" = company-site ]; then
      company_smoke "$W" "$previous" "$candidate" "$ID" || exit 1
      mkdir -p "${MDAAI_ROOT:-$HERE/../..}/state/out/ci-local" 2>/dev/null
      printf '%s %s tip=%s reason=per-card full verify skipped, group %s\n' "$(date -Iseconds)" "$ID" "${candidate:0:12}" "${LAND_GROUP:-default}" \
        >>"${MDAAI_ROOT:-$HERE/../..}/state/out/ci-local/skips.log" 2>/dev/null
    fi
    "$HERE/land-unit" pre "$ID" "$R" "$W" "$previous" "$candidate" || exit 1
    [ "$(git -C "$R" rev-parse --verify HEAD)" = "$previous" ] || {
      echo "FAIL main moved; rebase and re-gate"; exit 1
    }
    [ "$(git -C "$R" rev-parse --verify "$card_branch")" = "$candidate" ] || {
      echo "FAIL $ID: card branch moved; re-gate"; exit 1
    }
    [ "$R" != /opt/mdaai/hq ] && stray=$(git -C "$R" diff --name-only --diff-filter=A "HEAD...$card_branch" -- state/jobs state/workers 2>/dev/null | head -3) && [ -n "$stray" ] && {
      echo "FAIL runner state files in card branch: $stray (git rm them in $W)"; exit 1
    }
    if [ "$R" = "${LAND_TIMEOUT_ROOT:-/opt/mdaai/hq}" ]; then
      tllint=${LAND_TIMEOUT_LINT:-$R/bin/main-ops/timeout-lint}
      tldir=$(mktemp -d "${TMPDIR:-/tmp}/tl.XXXXXX") || exit 1
      mkdir -p "$tldir/new" "$tldir/old"
      tlfiles=$(git -C "$R" diff --name-only --diff-filter=AM "$base" "$candidate" 2>/dev/null)
      tlnew="" tlold=""
      while IFS= read -r tlf; do
        [ -n "$tlf" ] || continue
        mkdir -p "$tldir/new/$(dirname "$tlf")" "$tldir/old/$(dirname "$tlf")"
        git -C "$R" show "$candidate:$tlf" >"$tldir/new/$tlf" 2>/dev/null || continue
        git -C "$R" show "$base:$tlf" >"$tldir/old/$tlf" 2>/dev/null || rm -f "$tldir/old/$tlf"
        tlnew="$tlnew $tldir/new/$tlf"
        [ -f "$tldir/old/$tlf" ] && tlold="$tlold $tldir/old/$tlf"
      done <<<"$tlfiles"
      [ -z "$tlnew" ] || python3 -I "$tllint" --root "$tldir/new" $tlnew 2>/dev/null | grep '^FIXED-TIMEOUT ' >"$tldir/new.out"
      [ -z "$tlold" ] || python3 -I "$tllint" --root "$tldir/old" $tlold 2>/dev/null | grep '^FIXED-TIMEOUT ' >"$tldir/old.out"
      touch "$tldir/new.out" "$tldir/old.out"
      tlhit=$(awk 'FILENAME==ARGV[1]{split($2,a,":"); t=$0; sub(/^[^ ]+ [^ ]+ /,"",t); old[a[1] SUBSEP t]=1; next}
        {split($2,a,":"); t=$0; sub(/^[^ ]+ [^ ]+ /,"",t); if(!((a[1] SUBSEP t) in old)){print $2; exit}}' "$tldir/old.out" "$tldir/new.out")
      rm -rf "$tldir"
      [ -z "$tlhit" ] || {
        echo "FAIL $ID WHY:TIMEOUT $tlhit (fixed long timeout added to a gate: run the step via lib/wait_active.py / htim wait-active, or mark a deliberate cap '# hard-cap: <why>')"; exit 1
      }
    fi
    phase gates
    cglane_do=0
    if [ "$R" = "$cgroot" ] && [ "${LAND_CGLANE_SKIP:-0}" != 1 ] && cglane_touched "$R" "$base" "$candidate" "$W/state/rules/CARD-LANES.tsv"; then
      cglane_do=1
      cglane_run "$candidate" || exit 1
    fi
    phase cglane
    pub_tsv=${PUBLIC_REPOS_TSV:-${MDAAI_ROOT:-$HERE/../..}/state/rules/PUBLIC-REPOS.tsv}
    if [ ! -r "$pub_tsv" ]; then
      if [ -n "${PUBLIC_REPOS_TSV:-}" ] || [ -z "${MDAAI_ROOT:-}" ]; then
        echo "FAIL $ID WHY:PRIVACY public repo check error: cannot read $pub_tsv"; exit 1
      fi
    else
      pub_name=$(python3 -I -c '
import os, re, subprocess, sys
repo, tsv = sys.argv[1], sys.argv[2]
rp = os.path.realpath(repo)
names = set()
try:
    rem = subprocess.run(["git", "-C", repo, "remote"], capture_output=True, text=True).stdout.splitlines()
except OSError:
    rem = []
for r in rem:
    r = r.strip()
    if not r:
        continue
    url = subprocess.run(["git", "-C", repo, "remote", "get-url", r], capture_output=True, text=True).stdout.strip()
    if url:
        n = re.sub(r"\.git$", "", url.rstrip("/").rsplit("/", 1)[-1].rsplit(":", 1)[-1])
        if n:
            names.add(n)
with open(tsv, encoding="utf-8") as f:
    for ln in f:
        if ln.startswith("#") or not ln.strip():
            continue
        p = ln.rstrip("\n").split("\t")
        if len(p) < 2:
            continue
        if (p[1] != "-" and os.path.realpath(p[1]) == rp) or (p[0] in names):
            print(p[0])
            sys.exit(0)
' "$R" "$pub_tsv") || {
        echo "FAIL $ID WHY:PRIVACY public repo lookup error ($pub_tsv)"; exit 1
      }
      if [ -n "$pub_name" ]; then
        ppg_bin=${PUBLIC_PUSH_GUARD_BIN:-$HERE/public-push-guard}
        ppg_out=$("$ppg_bin" --range "$base..$card_branch" --repo "$R" 2>&1)
        ppg_rc=$?
        if [ "$ppg_rc" -ne 0 ]; then
          ppg_hits=$(printf '%s\n' "$ppg_out" | python3 -I -c '
import sys
lines = [ln.strip() for ln in sys.stdin.read().splitlines() if ln.strip()]
hits = [ln for ln in lines if "rule=" in ln][:5]
if not hits:
    hits = lines[:5]
print("; ".join(hits)[:500])
' 2>/dev/null)
          [ -n "$ppg_hits" ] || ppg_hits="guard exit $ppg_rc"
          if [ -n "${PRIVACY_OK:-}" ] && [ -n "${PRIVACY_OK// /}" ]; then
            echo "WARN $ID public repo $pub_name privacy override (PRIVACY_OK=$PRIVACY_OK, rc=$ppg_rc): $ppg_hits"
          else
            echo "FAIL $ID WHY:PRIVACY public repo $pub_name: $ppg_hits"; exit 1
          fi
        elif [ -n "${PRIVACY_OK:-}" ] && [ -n "${PRIVACY_OK// /}" ]; then
          echo "WARN $ID public repo $pub_name privacy override set (PRIVACY_OK=$PRIVACY_OK)"
        fi
      fi
    fi
    if [ "$R" = "${LAND_SNAPSHOT_ROOT:-/opt/mdaai/hq}" ]; then
      snap=$(python3 -I "$HERE/state-snapshot.py" snapshot "$R" "$ID" "$previous" "$card_branch" 2>&1)
      snaprc=$?
      case $snaprc in
      0) [ -z "$snap" ] || {
        echo "$snap"
        previous=$(git -C "$R" rev-parse --verify HEAD) || exit 1
      } ;;
      2)
        echo "FAIL $ID WHY:DIRTY-MAIN ${snap#DIRTY-MAIN }"; exit 1
        ;;
      *)
        echo "FAIL $ID state snapshot: ${snap#ERROR }"; exit 1
        ;;
      esac
    fi
    merge_msg_args=(--no-edit)
    if [ -n "${pub_name:-}" ]; then
      topic=$(git -C "$R" log --reverse --format=%s "$base..$card_branch" 2>/dev/null | head -n1 | python3 -I -c '
import re, sys
s = sys.stdin.read().lower()
s = re.sub(r"^\s*[a-z]+(\([^)]*\))?!?:\s*", "", s)
s = re.sub(r"\(?(refs|fixes|closes)?\s*[a-z0-9._-]*#\d+\)?", " ", s)
s = re.sub(r"\b[a-z]\d{3,}[a-z0-9-]*\b", " ", s)
s = re.sub(r"\b\d{1,4}[./-]\d{1,2}([./-]\d{1,4})?\b", " ", s)
w = [x for x in re.findall(r"[a-z]+", s) if len(x) > 1][:8]
print(" ".join(w))
')
      [ -n "$topic" ] || topic="changes"
      merge_msg_args=(-m "Merge $topic")
    fi
    {
      if sidx=$(python3 -I "$HERE/githyg.py" unstage-derived "$R" 2>&1); then
        [ -z "$sidx" ] || echo "$sidx"
      else
        echo "FAIL $ID WHY:STALEINDEX staged in $R: $(printf '%s' "$sidx" | sed -n 's/^STALEINDEX //p')"; exit 1
      fi
      untrack_keep "$W" "$previous" "$candidate" || exit 1
      git -C "$R" merge -q --no-ff "${merge_msg_args[@]}" "$card_branch" || gitlock_retry git -C "$R" merge -q --no-ff "${merge_msg_args[@]}" "$card_branch" || {
        git -C "$R" merge --abort 2>/dev/null
        untrack_restore
        echo "FAIL merge (aborted in repo; merge main INSIDE $W, resolve, rerun)"; exit 1
      }
      untrack_restore
    }
    "$HERE/land-unit" post "$ID" "$R" || true
    if [ "$cglane_do" = 1 ]; then
      cgpfp=""
      [ "${cgreuse:-0}" = 0 ] || cgpfp=$(python3 -I "$HERE/cardgate.py" lanegreen fp "$R" HEAD 2>/dev/null) || cgpfp=""
      cgpids=()
      for l in $(cglane_names "$R/state/rules/CARD-LANES.tsv"); do
        cgstamp "$l" &
        cgpids+=($!)
      done
      for p in "${cgpids[@]}"; do wait "$p"; done
    fi
    [ "${R##*/}" = company-site ] && {
      mkdir -p "$OUT/groups" && printf '%s\t%s\n' "$ID" "$(git -C "$R" rev-parse HEAD)" >>"$OUT/groups/${LAND_GROUP:-default}.tsv"
    }
    if [ "${R##*/}" = shopapp ] && [ -f "$R/bun.lock" ] &&
      ! git -C "$R" diff --quiet "$previous" HEAD -- bun.lock 2>/dev/null; then
      postland_bun
      echo "NOTE $ID bun.lock changed: scheduled bun install --frozen-lockfile (log=${MDAAI_ROOT:-$HERE/../..}/state/out/postland-bun-${ID//[^A-Za-z0-9._-]/_}.log)"
    fi
    phase merge
    [ -f "$W/target/final-verification.json" ] && mv "$W/target/final-verification.json" "$OUT/$ID.verification.json"
    keep_private
    inuse_why=$(python3 -I "$HERE/wtcap_lib.py" inuse "$W" 2>/dev/null)
    inuse_rc=$?
    landed_record
    lock_back
    if [ "$inuse_rc" -eq 3 ]; then
      skip_msg="SKIP worktree remove $ID WHY:CWD-IN-USE $inuse_why"
      echo "$skip_msg"
      printf '%s %s\n' "$(date -Iseconds)" "$skip_msg" >>"$OUT/land-timing.log" 2>/dev/null
    elif [ ! -d "$W" ]; then
      gone_cleanup
    else
      wt_unlock
      if ! left=$(git -C "$W" -c core.fsmonitor=false -c core.untrackedCache=true status --porcelain --untracked-files=normal) ||
        [ -n "$left" ] || ! retire; then
        echo "FAIL worktree remove (untracked left in $W) $(printf '%s' "$left" | head -5 | tr '\n' ' ')"; exit 1
      fi
      purge
      branch_cleanup
    fi
    phase cleanup
    echo "PASS landed $ID $landed"
    case "$1" in *company-site*) [ -f "${SITE_HOLD_FILE:-/opt/mdaai/hq/state/rules/HOLD-deploy-company-site}" ] && {
      m='Deploys of this site are on hold: landed only, report deployed=held.'
      echo "$m"
      echo "$m" >&2
    } ;; esac
    exit 0
  }
}
main "$@"; exit $?
