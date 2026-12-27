#!/bin/bash
# claude-worker.sh: starts a worker: a separate AI session in the background that carries out one card.
# Run by the main session or by other launch scripts, with a card id, model and brief.
# It refuses unsafe launches, so two workers do not end up on the same id or files.
[ -z "${HTIM_STEP:-}" ] && HTIM_STEP=1 STEP_GUARD=${STEP_GUARD:-1} exec /opt/mdaai/hq/bin/main-ops/step-time claude-worker-launch -- "$0" "$@"
. "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/worker-scratch-lib.sh"

lane_cache_lines() {
  local LCR=${LANE_CACHE_ROOT:-/opt/mdaai/work/cache}
  local brief=$1 self=$2 W=${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers kv key var d n
  for kv in "LANE-CACHE:CARGO_TARGET_DIR" "ZIG-CACHE:ZIG_GLOBAL_CACHE_DIR"; do
    key=${kv%%:*}
    var=${kv#*:}
    d=$(grep -m1 -E "^[[:space:]]*(- )?\`?$key:" "$brief" | sed -E "s/^[^:]*$key:[[:space:]]*//; s/[\`[:space:]].*//")
    [ -n "$d" ] || continue
    case "$d" in "$LCR"/?*) ;; *)
      echo "REFUSED $self: $key $d is not under $LCR/" >&2; return 1
      ;;
    esac
    case "$d" in *..*)
      echo "REFUSED $self: $key $d has .." >&2; return 1
      ;;
    esac
    for n in ${LANE_RUNNING-$(systemctl --user list-units 'mdaai-w-*' --no-legend --plain --state=active,activating 2>/dev/null | awk '{sub(/^mdaai-w-/,"",$1); sub(/\.service$/,"",$1); print $1}')}; do
      [ "$n" = "$self" ] && continue
      grep -qsxF "export $var=$d" "$W/$n.run.sh" && {
        echo "REFUSED $self: $key $d is in use by running worker $n (one worker per lane cache)" >&2; return 1
      }
    done
    mkdir -p "$d" && echo "export $var=$d"
  done
  return 0
}
[ "${1:-}" = "--lane-cache-lines" ] && {
  lane_cache_lines "$3" "$2"; exit $?
}
worktree_check() {
  local id=$1 brief=$2 cwd=${3:-} line wt repo cid
  line=$(grep -m1 -E "^[[:space:]]*(- )?\`?WORKTREE:" "$brief" 2>/dev/null || true)
  wt=""
  if printf %s "$line" | grep -qE "WORKTREE:[[:space:]]*\`?card-worktree[[:space:]].*->"; then
    wt=$(printf %s "$line" | sed -E "s/.*->[[:space:]]*\`?//; s/[[:space:]].*//; s/[\`,;.)]+$//")
    repo=$(printf %s "$line" | sed -E "s/.*card-worktree[[:space:]]+([^[:space:]]+).*/\1/")
    cid=$(printf %s "$line" | sed -E "s/.*card-worktree[[:space:]]+[^[:space:]]+[[:space:]]+([^[:space:]]+).*/\1/")
  fi
  local bad="" fix=""
  if [ -n "$wt" ] && [ ! -d "$wt" ]; then
    bad=$wt
    fix=" first: run /opt/mdaai/hq/bin/main-ops/card-worktree $repo $cid"
    fix=": run /opt/mdaai/hq/bin/main-ops/card-worktree $repo $cid first"
  elif [ -n "$cwd" ] && [ ! -d "$cwd" ]; then
    bad=$cwd
    fix=": create it first (card-worktree <repo> $id for card worktrees)"
  fi
  [ -z "$bad" ] && return 0
  if [ -n "${NO_WORKTREE_OK:-}" ]; then
    echo "WARN $id: $bad does not exist, NO_WORKTREE_OK=$NO_WORKTREE_OK"; return 0
  fi
  echo "REFUSED $id WHY:NO-WORKTREE $bad does not exist$fix"; return 1
}
[ "${1:-}" = "--worktree-check" ] && {
  worktree_check "$2" "$3" "${4:-}"; exit $?
}
card_family() {
  local f=$1 g
  while :; do
    g=$(printf %s "$f" | sed -E 's/-(R|MF|AF|AC|ACI)[0-9]+$//; s/-JUDGE$//')
    [ "$g" != "$f" ] && [[ $g =~ ^[^-]+-[^-]+ ]] || break
    f=$g
  done
  printf %s "$f"
}
same_family_round() {
  local id=$1 other=$2 a b
  if [[ $id =~ ^J.+-AJ[0-9]+$ ]]; then
    a=$(card_family "${id%-AJ*}")
    b=$(card_family "$other")
    [ "${a#?}" = "${b#?}" ] && [[ $a =~ ^[^-]+-[^-]+ ]] && return 0
    return 1
  fi
  a=$(card_family "$id")
  b=$(card_family "$other")
  [ "$a" != "$id" ] && [ "$a" = "$b" ]
}
cont_branch() {
  local id=$1 cwd=${2:-} brief=${3:-} cur new tip new_tip old_tip wt_list err p_id ledger p_state st
  [ -n "$cwd" ] && [ -d "$cwd" ] || return 0
  cur=$(git -C "$cwd" symbolic-ref -q --short HEAD 2>/dev/null) || return 0
  case "$cur" in card/?*) ;; *) return 0 ;; esac
  new="card/$id"
  [ "$cur" = "$new" ] && return 0
  if printf %s "$id" | grep -qE '^(NL-|J[0-9]{4}-|O?J[0-9]{4})|-A(F|C|CI|J)[0-9]+$|-JUDGE$|-CUT$'; then
    return 0
  fi
  if [ -n "$brief" ] && [ -f "$brief" ] &&
    grep -qiE '^[[:space:]]*ROLE:[[:space:]]*([^.(,;]*[[:space:]])?(scout|judge|ops|cutter|orchestrator|fix[[:space:]]+round)([^[:alnum:]_-]|$)' "$brief" 2>/dev/null; then
    return 0
  fi
  p_id=${cur#card/}
  if [[ $p_id =~ ^[^-]+-[^-]+ ]] && [[ $id == "$p_id"-* ]]; then
    local rest=${id#"$p_id"} re_round='^(-(R|MF|AF|AC|ACI)[0-9]+)+$'
    if [[ $rest =~ $re_round ]]; then
      echo "ROUND $id stays on $cur"
      return 0
    fi
  fi
  if same_family_round "$id" "$p_id"; then
    echo "ROUND $id stays on $cur"
    return 0
  fi
  if [ "${CLAUDE_DRY:-${EXTLANE_DRY:-0}}" = 1 ]; then
    echo "WOULD-BRANCH $cur -> $new"
    return 0
  fi
  tip=$(git -C "$cwd" rev-parse -q --verify HEAD 2>&1) || {
    echo "REFUSED $id WHY:GIT cont_branch rev-parse HEAD failed in $cwd: $tip"
    return 1
  }
  err=$(git -C "$cwd" switch -c "$new" 2>&1) || {
    echo "REFUSED $id WHY:GIT cannot create $new from $cur in $cwd: $err"
    return 1
  }
  new_tip=$(git -C "$cwd" rev-parse -q --verify "refs/heads/$new" 2>&1) || {
    echo "REFUSED $id WHY:GIT cannot verify $new after switch in $cwd: $new_tip"
    return 1
  }
  echo "BRANCH $cur -> $new"
  wt_list=$(git -C "$cwd" worktree list --porcelain 2>&1) || {
    echo "REFUSED $id WHY:GIT worktree list failed in $cwd: $wt_list"
    return 1
  }
  old_tip=$(git -C "$cwd" rev-parse -q --verify "refs/heads/$cur" 2>/dev/null || true)
  if [ -n "$old_tip" ] && [ "$old_tip" = "$new_tip" ] &&
    ! printf '%s\n' "$wt_list" | grep -qxF "branch refs/heads/$cur"; then
    p_id=${cur#card/}
    ledger="${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/cards/LEDGER.tsv"
    p_state="none"
    if [ -r "$ledger" ]; then
      st=$(awk -F'\t' -v id="$p_id" '!/^#/ && $1 == id { s = $2 } END { if (s != "") print s }' "$ledger" 2>/dev/null)
      [ -n "$st" ] && p_state=$st
    fi
    case "$p_state" in
    LANDED | ABANDONED | SUPERSEDED | OLD | DONE)
      err=$(git -C "$cwd" branch -D "$cur" 2>&1) || {
        echo "REFUSED $id WHY:GIT cannot delete parent branch $cur in $cwd: $err"
        return 1
      }
      ;;
    *)
      echo "KEEP-PARENT $cur state=$p_state"
      ;;
    esac
  fi
  return 0
}
[ "${1:-}" = "--cont-branch" ] && {
  cont_branch "$2" "${3:-}" "${4:-}"; exit $?
}
selfland_check() {
  local id=$1 brief=$2 cwd=${3:-/opt/mdaai/hq} o
  o=$(python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/cutgate.py" selfland "$id" "$brief" "$cwd") && return 0
  if [ -n "${SELFLAND_OK:-}" ]; then
    echo "WARN $id: SELFLAND_OK=$SELFLAND_OK ($o)"; return 0
  fi
  echo "$o"; return 1
}
[ "${1:-}" = "--selfland-check" ] && {
  selfland_check "$2" "$3" "${4:-}"; exit $?
}
refused_cleanup() {
  local id=$1 wt repo br tip base first W u s
  wt=${WORKTREES_ROOT:-/opt/mdaai/work/worktrees}/$id
  br=card/$id
  W=${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers
  [ -d "$wt" ] || return 0
  keep() {
    echo "KEEP $id $*"; return 0
  }
  [ "${REFUSED_KEEP:-0}" = 1 ] && {
    keep "REFUSED_KEEP=1"; return 0
  }
  [ -n "${REFUSED_NO_CLEAN:-}" ] && {
    keep "$REFUSED_NO_CLEAN"; return 0
  }
  [ "${REFUSED_OWNED_WT:-0}" = 1 ] || {
    keep "worktree/branch not created in this call"; return 0
  }
  repo=$(git -C "$wt" rev-parse --path-format=absolute --git-common-dir 2>/dev/null) || {
    keep "not a git worktree"; return 0
  }
  repo=$(dirname "$repo")
  [ "$(git -C "$wt" symbolic-ref -q --short HEAD 2>/dev/null)" = "$br" ] || {
    keep "worktree is not on $br"; return 0
  }
  s=$(git -C "$wt" status --porcelain --ignored 2>/dev/null) || {
    keep "git status failed"; return 0
  }
  if [ -n "$s" ]; then
    if printf '%s\n' "$s" | grep -qv '^!! '; then
      keep "worktree has changes or untracked files"; return 0
    fi
    keep "ignored files present"; return 0
  fi
  tip=$(git -C "$repo" rev-parse -q --verify "refs/heads/$br" 2>/dev/null) || {
    keep "no branch $br"; return 0
  }
  first=$(git -C "$repo" reflog show --format=%H "refs/heads/$br" 2>/dev/null | tail -n1)
  [ -n "$first" ] && [ "$first" = "$tip" ] || {
    keep "branch $br has commits beyond its creation point"; return 0
  }
  base=$(git -C "$repo" rev-parse -q --verify HEAD 2>/dev/null) && git -C "$repo" merge-base --is-ancestor "$tip" "$base" 2>/dev/null || {
    keep "branch tip is not merged into the repo base"; return 0
  }
  for u in "$W/$id.run.sh" "$W/$id.result" "$W/$id.events.jsonl"; do
    [ -e "$u" ] && {
      keep "earlier launch left $(basename "$u")"; return 0
    }
  done
  systemctl --user is-active -q "mdaai-w-$id" 2>/dev/null && {
    keep "unit mdaai-w-$id active"; return 0
  }
  [ -z "$(systemctl --user list-units "mdaai-bg-$id-*" --no-legend --plain --state=active,activating 2>/dev/null)" ] || {
    keep "a mdaai-bg-$id-* unit is active"; return 0
  }
  if [ "${CLAUDE_DRY:-${EXTLANE_DRY:-0}}" = 1 ]; then
    echo "WOULD-CLEAN $id worktree+branch (refused launch, no commits)"; return 0
  fi
  if git -C "$repo" worktree remove "$wt" 2>/dev/null && git -C "$repo" branch -d "$br" >/dev/null 2>&1; then
    echo "CLEANED $id worktree+branch (refused launch, no commits)"
  else
    keep "git refused the removal (worktree remove / branch -d)"
  fi
  return 0
}
brief_keep() {
  local id=$1 brief=$2 W=${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers
  [ "${CLAUDE_DRY:-${EXTLANE_DRY:-0}}" = 1 ] && return 0
  [ -f "$W/$id.brief.md" ] && return 0
  [ "$(readlink -f "$brief")" = "$(readlink -m "$W/$id.brief.md")" ] && return 0
  mkdir -p "$W" && cp -n "$brief" "$W/$id.brief.md" 2>/dev/null
  return 0
}
[ "${1:-}" = "--brief-keep" ] && {
  brief_keep "$2" "$3"; exit 0
}
[ "${1:-}" = "--refused-cleanup" ] && {
  refused_cleanup "$2"; exit 0
}
cutter_step_text() {
  local id=$1 brief=${2:-} dir
  if [[ $id == *CUT* ]] || { [ -n "$brief" ] && [ -f "$brief" ] && grep -qiE '^[[:space:]]*ROLE:[[:space:]]*cutter([^[:alnum:]_-]|$)' "$brief" 2>/dev/null; }; then
    dir=$(dirname "$(readlink -f "${brief:-.}")")
    printf '\nMANDATORY STEP (cutter): before DID run python3 -I /opt/mdaai/hq/bin/main-ops/cutgate.py briefcheck --all %s --round <comma list of the card ids of this round> (--round is mandatory so only this round'\''s briefs in %s are checked, one process for all briefs); fix every REFUSED line and rerun until no REFUSED; only then launch and end DID.\n' "$dir" "$dir"
  fi
}
[ "${1:-}" = "--cutter-step" ] && {
  cutter_step_text "$2" "${3:-}"; exit 0
}
shared_wt_writes() { grep -qE '^SHARED-WT: ' "$1" 2>/dev/null && sed -n 's/^FILES: *//p' "$1" | tr ' ' '\n' | grep -vE '^$|^(/opt/mdaai/hq/)?state/' | grep -q .; }
shared_wt_text() {
  grep -qE '^SHARED-WT: ' "$2" 2>/dev/null || return 0
  printf '\nSHARED TREE (a hook enforces it, WHY:SHARED-WT): other cards work in this worktree at the same time. Dirty files that are not yours are theirs: leave them.\n'
  printf -- '- Commit: /opt/mdaai/hq/bin/main-ops/shared-commit %s "<message>" (your own files only; plain git commit, add -A, stash, reset, checkout, clean, rebase, merge are refused).\n' "$1"
  printf -- '- A file outside your FILES: first shared-commit --claim %s <path>. Builds: shared-commit --build %s <tool> -- <cmd>.\n' "$1" "$1"
}
reuse_active_check() {
  local id=$1 state_dir=${MDAAI_STATE_DIR:-/opt/mdaai/hq/state} al_json step units u
  al_json="$state_dir/autoland/$id.json"
  if [ -f "$al_json" ]; then
    step=$(python3 -I -c 'import json,sys
try:
  d=json.load(open(sys.argv[1]))
  s=d.get("step","")
  print(s if isinstance(s,str) else "")
except Exception:
  print("unreadable")' "$al_json" 2>/dev/null) || step="unreadable"
    if [ "$step" != "done" ]; then
      echo "REFUSED $id WHY:REUSE-ACTIVE autoland state $al_json has step=${step:-missing} (must be done before ID_REUSE=1)"
      return 1
    fi
  fi
  units=${ALCI_UNITS-$(systemctl --user list-units "mdaai-bg-$id-alci*" --no-legend --plain --state=active,activating 2>/dev/null | awk '{print $1}')}
  for u in $units; do
    case "$u" in
    mdaai-bg-"$id"-alci*)
      echo "REFUSED $id WHY:REUSE-ACTIVE active autoland CI unit $u (wait for it to finish before ID_REUSE=1)"
      return 1
      ;;
    esac
  done
  return 0
}
[ "${1:-}" = "--reuse-active-check" ] && {
  reuse_active_check "$2"; exit $?
}
foreign_wt_check() {
  local id=$1 cwd=${2:-} root rcwd rel wt_id jid rest
  local re_helper='^(-(AF|AC|ACI|AJ)[0-9]+|-JUDGE)$'
  local re_round='^(-(R|MF|AF|AC|ACI|AJ)[0-9]+)+(-JUDGE)?$|^-JUDGE$'
  local re_j_round='^(-(R|MF|AF|AC|ACI)[0-9]+)*-AJ[0-9]+$'
  [ -n "$cwd" ] || return 0
  root=$(readlink -m "${WORKTREES_ROOT:-/opt/mdaai/work/worktrees}")
  rcwd=$(readlink -m "$cwd")
  case "$rcwd" in
  "$root"/?*)
    rel=${rcwd#"$root"/}
    wt_id=${rel%%/*}
    if [ -n "$wt_id" ] && [ "$wt_id" != "$id" ]; then
      jid="J${wt_id#?}"
      if [[ $id == "$wt_id"-* ]]; then
        rest=${id#"$wt_id"}
        if [[ $wt_id =~ ^[^-]+-[^-]+ ]]; then
          [[ $rest =~ $re_round ]] && return 0
        else
          [[ $rest =~ $re_helper ]] && return 0
        fi
      elif [[ $id == "$jid"-* ]]; then
        rest=${id#"$jid"}
        if [[ $wt_id =~ ^[^-]+-[^-]+ ]]; then
          [[ $rest =~ $re_j_round ]] && return 0
        else
          [[ $rest =~ ^-AJ[0-9]+$ ]] && return 0
        fi
      fi
      if same_family_round "$id" "$wt_id"; then
        echo "FAMILY $id in $wt_id tree (family $(card_family "$wt_id"))"
        return 0
      fi
      if [ -f "${BRIEF:-}" ] && grep -qE "^SHARED-WT: $wt_id([[:space:]]|\$)" "$BRIEF"; then
        if ! sed -n 's/^FILES: *//p' "$BRIEF" | tr ' ' '\n' | grep -vE '^$|^(/opt/mdaai/hq/)?state/' | grep -q . || [ -e "${SHARED_WT_WRITE_FLAG:-/opt/mdaai/hq/state/rules/SHARED-WT-WRITE}" ]; then
          echo "SHARED $id in $wt_id tree"; return 0
        fi
        echo "REFUSED $id WHY:SHARED-WT-WRITE writing cards may share a tree once state/rules/SHARED-WT-WRITE exists"; return 1
      fi
      if [ -n "${FOREIGN_WT_OK:-}" ]; then
        echo "WARN $id: cwd $cwd is under $root/$wt_id, FOREIGN_WT_OK=$FOREIGN_WT_OK"
        return 0
      fi
      echo "REFUSED $id WHY:FOREIGN-WT cwd $cwd is under $root/$wt_id (belongs to $wt_id, not $id)"
      return 1
    fi
    ;;
  esac
  return 0
}
[ "${1:-}" = "--foreign-wt-check" ] && {
  foreign_wt_check "$2" "${3:-}"; exit $?
}
brief_is_security() { grep -qiE '^[[:space:]]*(- )?`?(ROLE:.*security review|SECURITY:[[:space:]]*`?offensive)' "$1" 2>/dev/null; }
brief_is_mac() { grep -qiE '^[[:space:]]*(- )?`?(MAC:[[:space:]]*`?yes|LANE:[[:space:]]*`?mac([^[:alnum:]_-]|$))' "$1" 2>/dev/null; }
brief_is_emulator() { grep -qiE '^[[:space:]]*(- )?`?(EMULATOR:[[:space:]]*`?yes([^[:alnum:]_-]|$)|LANE:[[:space:]]*`?shopapp-emu)' "$1" 2>/dev/null; }
brief_is_cli() { grep -qiE '^[[:space:]]*(- )?`?LANE:[[:space:]]*`?claude-cli' "$1" 2>/dev/null; }
brief_wall_min() {
  local brief=${1:-} line
  [ -r "$brief" ] || return 0
  IFS= read -r line <"$brief" || [ -n "$line" ] || return 0
  if [[ $line =~ (^|[^[:alnum:]_-])[Ww][Aa][Ll][Ll][[:space:]=:]+([0-9]+)([[:space:]]*([Mm][Ii][Nn]|[Mm]))?([^[:alnum:]_-]|$) ]]; then
    printf '%s\n' "${BASH_REMATCH[2]}"
  fi
}
lane_wall_limit() {
  local lane=${1:-extlane} f=""
  for f in "${EXTLANE_RULES_DIR:+$EXTLANE_RULES_DIR/WORKER-LIMITS}" \
    "${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/rules/WORKER-LIMITS" \
    /opt/mdaai/hq/state/rules/WORKER-LIMITS \
    "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/../../state/rules/WORKER-LIMITS"; do
    [ -n "$f" ] && [ -r "$f" ] && break
    f=""
  done
  [ -n "$f" ] || return 0
  awk -v lane="$lane" '!/^[[:space:]]*#/ && $1 == "LANE" && $2 == lane {
    for (i = 3; i <= NF; i++) {
      if ($i ~ /^#/) break
      if ($i ~ /^WALL=[0-9]+$/) { sub(/^WALL=/, "", $i); print $i; exit }
    }
  }' "$f"
}
model_lane() {
  case "${1,,}" in
  *opus*) echo opus ;;
  *fable*) echo fable ;;
  *sonnet*) echo sonnet ;;
  *haiku*) echo haiku ;;
  gemini-* | extlane-*) echo extlane ;;
  *) echo "${1%%-*}" ;;
  esac
}
wall_guard() {
  local id=$1 model=$2 brief=$3 bw lane lw
  bw=$(brief_wall_min "$brief")
  [ -n "$bw" ] || return 0
  lane=$(model_lane "$model")
  [ -n "$lane" ] || return 0
  lw=$(lane_wall_limit "$lane")
  [ -n "$lw" ] || return 0
  if [ "$bw" -gt "$lw" ] && ! grep -qE '^[[:space:]]*LONGRUN:[[:space:]]*[^[:space:]].*[[:space:]][1-9][0-9]*([[:space:]]*min)?[[:space:]]*$' "$brief" 2>/dev/null; then
    echo "REFUSED $id WHY:WALL header wall $bw > lane $lane WALL $lw: add 'LONGRUN: <owner reason> <max min>' or cut smaller"
    return 1
  fi
  return 0
}
abandoned_guard() {
  local id=$1 brief=$2 sd=${MDAAI_STATE_DIR:-/opt/mdaai/hq/state} f line reason out
  f=$sd/main/abandoned.txt
  line=$(awk -v id="$id" 'substr($0,1,1)!="#" && $1==id {print; exit}' "$f" 2>/dev/null)
  [ -n "$line" ] || return 0
  reason=$(grep -m1 -E '^UNABANDON:[[:space:]]*[^[:space:]]' "$brief" 2>/dev/null | sed -E 's/^UNABANDON:[[:space:]]*//')
  if [ -z "$reason" ]; then
    echo "REFUSED $id WHY:ABANDONED abandoned.txt: ${line:0:120}"
    return 1
  fi
  if [ "${CLAUDE_DRY:-${EXTLANE_DRY:-0}}" = 1 ] && [ -z "${ABANDONED_REAL:-}" ]; then
    echo "OK $id would unabandon (UNABANDON: $reason)"
    return 0
  fi
  if ! out=$(ABANDON_ROOT=$(dirname "$sd") "${ABANDON_BIN:-/opt/mdaai/hq/bin/main-ops/abandon}" --unabandon "$id" "$reason" 2>&1); then
    echo "REFUSED $id WHY:ABANDONED unabandon failed: ${out:0:120}"
    return 1
  fi
  echo "OK $out"
  return 0
}
stopped_guard() {
  local id=$1 brief=$2 cwd=$3 root repo out ok
  root=$(dirname "${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}")
  repo=$(sed -nE 's/^REPO:[[:space:]]*`?(\/[^[:space:]`,;]+).*/\1/p' "$brief" 2>/dev/null | head -n1)
  out=$(WORK_ROOT=$root python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/work" gate "${repo:-$cwd}" 2>&1) && return 0
  if [[ $id =~ ^J[0-9]{4}-.*-AJ[0-9]+$ && $out == *" is stopped since "* ]]; then
    echo "OK $id judge of a finished card, its project is stopped"
    return 0
  fi
  ok=$(sed -nE 's/^WORK-OK:[[:space:]]*(private\/orders\/[^[:space:]]+).*/\1/p' "$brief" 2>/dev/null | head -n1)
  if [ -n "$ok" ] && [ -f "$root/$ok" ]; then
    echo "OK $id starts in a project that does not run (WORK-OK: $ok)"
    return 0
  fi
  echo "REFUSED $id ${out:-WHY:STOPPED bin/main-ops/work gave no answer}"
  return 1
}
landed_guard() {
  local id=$1 brief=$2 root out rc=0 ro
  root=$(dirname "${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}")
  out=$(AUTOLAND_ROOT=$root python3 -I "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/autoland" --start-check "$id" 2>&1) || rc=$?
  if [ $rc = 1 ] && [[ $out == "REFUSED $id WHY:LANDED "* ]]; then
    ro=$(grep -m1 -oE '^REOPEN: private/orders/[^[:space:]]+' "$brief" 2>/dev/null) || true
    [ -n "$ro" ] && [ -f "$root/${ro#REOPEN: }" ] && return 0
    echo "$out"
    return 1
  fi
  if [ $rc != 0 ]; then echo "WARN $id landed check gave no answer (rc $rc, start goes on): ${out:0:200}"; elif [ -n "$out" ]; then echo "$out"; fi
  return 0
}
[ "${1:-}" = "--landed-check" ] && {
  landed_guard "$2" "$3"; exit $?
}
[ "${1:-}" = "--abandoned-check" ] && {
  abandoned_guard "$2" "$3"; exit $?
}
[ "${1:-}" = "--wall-check" ] && {
  wall_guard "$2" "$3" "$4"; exit $?
}
reset_stale_slot() {
  local id=$1 w=${2:-${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers} launch_ts=${3:-$(date +%s)}
  local slot="$w/$id.slot"
  [ -e "$slot" ] || return 0
  local mtime
  mtime=$(stat -c %Y "$slot" 2>/dev/null) || return 0
  if [ "${ID_REUSE:-0}" = 1 ] || [ "$mtime" -lt "$launch_ts" ]; then
    mv -f "$slot" "$slot.prev"
  fi
}
[ "${1:-}" = "--reset-stale-slot" ] && {
  reset_stale_slot "$2" "${3:-}" "${4:-}"; exit $?
}
launch_check() {
  local id=$1 unit=${2:-mdaai-w-$1}
  local max_wait=${LAUNCH_MAX_WAIT:-30}
  local poll_sleep=${LAUNCH_POLL_SLEEP:-1}
  local waited=0 state pid tree
  while :; do
    state=$(systemctl --user show -p ActiveState --value "$unit" 2>/dev/null || true)
    case "$state" in
    inactive | failed | deactivating)
      echo "FAIL $id not running (unit=$state waited=${waited}s)"
      return 1
      ;;
    esac
    pid=$(systemctl --user show -p MainPID --value "$unit" 2>/dev/null || true)
    if [ -n "$pid" ] && [ "$pid" != "0" ]; then
      tree=$(pstree -a "$pid" 2>/dev/null || true)
      case "$tree" in
      *"claude -p"*)
        echo "LAUNCHED $id pid=$pid waited=${waited}s"
        return 0
        ;;
      esac
    fi
    if [ "$waited" -ge "$max_wait" ]; then
      echo "FAIL $id not running (timeout waited=${waited}s)"
      return 1
    fi
    sleep "$poll_sleep"
    waited=$((waited + 1))
  done
}
[ "${1:-}" = "--launch-check" ] && {
  launch_check "$2" "${3:-}"; exit $?
}
worker_unit_start() {
  local id=$1 run_sh=$2 cwd=${3:-}
  local disk_dir="${WORKER_TMP_ROOT:-/opt/mdaai/work/tmp}/$id" tmpdir sd mem_created=""
  sd="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/scratch-dir"
  if [ -n "$cwd" ] && [ -x "$sd" ]; then
    tmpdir=$("$sd" --tmpdir "$id" --repo "$cwd" --disk "$disk_dir" --unit-name "mdaai-w-$id") || tmpdir="$disk_dir"
    case "$tmpdir" in "${SCRATCH_DIR_ROOT:-/dev/shm/mdaai-scratch}"/?*) mem_created=$tmpdir ;; esac
  else
    tmpdir=$disk_dir
  fi
  mkdir -p "$tmpdir" || return 1
  if ! "${WORKER_SYSTEMD_RUN:-systemd-run}" --user --quiet --collect --unit "mdaai-w-$id" \
    -E PATH="$PATH" -E HOME="$HOME" -E MDAAI_WORKER_ID="$id" -E TMPDIR="$tmpdir" \
    --working-directory=/opt/mdaai/hq "$run_sh" 8>&-; then
    [ -z "$mem_created" ] || "$sd" --rm "$mem_created" >/dev/null 2>&1 || true
    return 1
  fi
}
[ "${1:-}" = "--unit-start" ] && {
  worker_unit_start "$2" "$3" "${4:-}"; exit $?
}
_PT=$(date +%s%N)
phase() {
  _PHASE=$1
  local n
  n=$(date +%s%N)
  echo "PHASE $1 $(((n - _PT) / 1000000))"
  _PT=$n
}
_SAID=0 _CLEAN=0 _PHASE=start
echo() {
  case "$*" in
  REFUSED* | *$'\n'REFUSED* | *$'\n'FAIL* | *$'\n'DIDNT* | *$'\n''WAIT '*) _SAID=1 ;;
  ROUTE* | GUARD-OK* | DUP_OK* | PHASE* | WIDEN* | KEEP* | LESSONS* | CLEANED* | WARN* | FALLBACK*) ;;
  WAIT\ * | DIDNT* | FAIL* | NO\ JOBS* | *WHY:*) _SAID=1 ;;
  esac
  builtin echo "$@"
}
said() {
  local o rc
  o=$("$@" 2>&1) && rc=0 || rc=$?
  [ -z "$o" ] || echo "$o"
  return $rc
}
on_end() {
  local rc=$?
  [ "$_CLEAN" = 0 ] || refused_cleanup "$ID" || true
  [ "$rc" = 0 ] || [ "$_SAID" = 1 ] || builtin echo "REFUSED ${ID:-?} WHY:NO-REASON rc=$rc phase=$_PHASE"
  exit "$rc"
}

main() {
  set -euo pipefail
  ID=$1
  trap on_end EXIT
  M=${2:-}
  case "$M" in
  haiku-* | sonnet-* | opus-* | fable-*)
    case "${M#*-}" in
    low | medium | high | xhigh)
      echo "EFFORT $ID ${M#*-} ignored (launcher has no effort path)" >&2
      M=${M%%-*}
      ;;
    *)
      echo "REFUSED $ID: WHY:MODEL unknown model '$M' (use haiku|sonnet|opus[-effort])" >&2; exit 1
      ;;
    esac
    ;;
  haiku | sonnet | opus | fable | claude-*) : ;;
  *)
    echo "REFUSED $ID: WHY:MODEL unknown model '$M' (use haiku|sonnet|opus[-effort])" >&2; exit 1
    ;;
  esac
  set -- "$1" "$M" "${@:3}"
  CW_EFFORT=${CW_EFFORT:-$(sed -n 's/^REASONING:[[:space:]]*\([^[:space:]]*\).*/\1/p' "${3:-/dev/null}" 2>/dev/null | head -n1)}
  case "$CW_EFFORT" in
  '') ;;
  low | medium | high | xhigh | max) echo "REASONING $ID $CW_EFFORT (claude CLI route)" >&2 ;;
  *)
    echo "REFUSED $ID: WHY:MODEL unknown reasoning level '$CW_EFFORT' (use low|medium|high|xhigh|max)" >&2; exit 1
    ;;
  esac
  LAUNCH_TS=$(date +%s)
  mkdir -p "${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers/.launch-lock"
  exec 8>"${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers/.launch-lock/$ID.lock"
  flock -n 8 || {
    echo "REFUSED $ID WHY:LAUNCHING another launch of $ID is in progress"
    _CLEAN=0; exit 1
  }
  _CLEAN=1
  M=$2
  BRIEF=$(readlink -f "$3")
  CWD=${4:-/opt/mdaai/hq}
  case "$(readlink -m "$CWD")" in /opt/mdaai/work/jobs | /opt/mdaai/work/jobs/*)
    echo "NO JOBS FOLDER: $CWD"; exit 1
    ;;
  esac
  said python3 -I /opt/mdaai/hq/bin/main-ops/fablegate.py check "$ID" "$M" --path cli || exit 1
  card_branch_used() {
    local r=/opt/mdaai/work/shopapp b="card/$1"
    git -C $r rev-parse -q --verify "$b" >/dev/null || return 1
    local n
    n=$(git -C $r reflog show --date=unix --format="%gs|%gd" "$b" 2>/dev/null)
    local t=${n##*\{}
    t=${t%\}}
    [ "$(printf "%s\n" "$n" | grep -c .)" = 1 ] && printf "%s" "$n" | grep -q "^branch: Created from" && [ $(($(date +%s) - t)) -lt 1800 ] && return 1; return 0
  }
  BASE_ID=$(printf %s "$ID" | sed -E "s/^([^-]+-[^-]+.*)-R[0-9]+$/\1/")
  if [ "${PREV_ACTIVE_OK:-0}" != 1 ] && [ "$BASE_ID" != "$ID" ]; then for u in $(systemctl --user list-units "mdaai-w-$BASE_ID*" --no-legend --plain --state=active 2>/dev/null | awk '{print $1}'); do
    n=${u#mdaai-w-}
    n=${n%.service}
    case "$n" in "$BASE_ID" | "$BASE_ID"-R[0-9]*) [ "$n" != "$ID" ] && {
      echo "REFUSED $ID: earlier round $n still running (stop it first: systemctl --user stop $u)"
      REFUSED_NO_CLEAN="earlier round still running"; exit 1
    } ;; esac
  done; fi
  if [ "${ID_REUSE:-0}" != 1 ] && { [ -e "${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers/$ID.result" ] || [ -e "${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers/$ID.events.jsonl" ] || card_branch_used "$ID" 2>&1; }; then
    echo "REFUSED $ID: ID already used (state/workers or card branch); pick a new ID or ID_REUSE=1" >&2
    REFUSED_NO_CLEAN="ID already used (protects existing work)"; exit 3
  fi
  if [ "${ID_REUSE:-0}" = 1 ]; then
    reuse_active_check "$ID" || {
      REFUSED_NO_CLEAN="ID_REUSE refused while autoland active"; exit 1
    }
  fi
  { grep -qF "DID $ID" "$BRIEF" || grep -qF "DIDNT $ID" "$BRIEF"; } || {
    echo "REFUSED $ID: brief has no final-line format \"DID $ID ...\" / \"DIDNT $ID WHY:...\" (MISTAKE judge-noresult)"; exit 1
  }
  foreign_wt_check "$ID" "$CWD" || exit 1
  worktree_check "$ID" "$BRIEF" "${4:-}" || exit 1
  selfland_check "$ID" "$BRIEF" "$CWD" || exit 1
  _R=${ID#*-}
  if ! printf %s "$_R" | grep -qE "^J|[-_]J|^(TF|INT)[0-9]*(-|$)|-(TF|INT)[0-9]*(-|$)"; then
    _DK=$(python3 -I /opt/mdaai/hq/bin/main-ops/donelib.py match "$ID $(head -n1 "$BRIEF")" || true)
    if [ -n "$_DK" ]; then
      _RO=$(grep -m1 -oE "^REOPEN: private/orders/[^[:space:]]+" "$BRIEF" | sed "s/^REOPEN: //" || true)
      { [ -n "$_RO" ] && [ -e "/opt/mdaai/hq/$_RO" ]; } || {
        echo "REFUSED $ID: matches DONE item $_DK (state/main/DONE.md): done stays done; reopen only with a line REOPEN: private/orders/<existing file>"; exit 1
      }
    fi
  fi
  if grep -q "^LONGRUN:" "$BRIEF" && ! grep -qE "^LONGRUN:.*[[:space:]][0-9]+[[:space:]]*$" "$BRIEF"; then
    echo "REFUSED $ID: LONGRUN line must end with <max min>"; exit 1
  fi
  wall_guard "$ID" "$M" "$BRIEF" || exit 1
  stopped_guard "$ID" "$BRIEF" "$CWD" || exit 1
  abandoned_guard "$ID" "$BRIEF" || exit 1
  landed_guard "$ID" "$BRIEF" || exit 1       
  phase static-lint
  if [ -f "$CWD/.claude/settings.json" ] && grep -q "127.0.0.1:[0-9]*/hooks" "$CWD/.claude/settings.json"; then
    p=$(grep -o "127.0.0.1:[0-9]*" "$CWD/.claude/settings.json" | head -1 | cut -d: -f2)
    (exec 3<>/dev/tcp/127.0.0.1/$p) 2>/dev/null || {
      echo "FAIL $ID cwd $CWD has blocking hooks to dead port $p: use a card worktree or /opt/mdaai/hq as cwd"; exit 1
    }
  fi
  W=${MDAAI_STATE_DIR:-/opt/mdaai/hq/state}/workers
  RSN=$(basename "$(dirname "$(git -C "$CWD" rev-parse --path-format=absolute --git-common-dir 2>/dev/null)")" 2>/dev/null)
  RS=/opt/mdaai/hq/state/rules/repo-setup/$RSN.md
  [ -s "$RS" ] && ! grep -qE "repo-setup/$RSN.md|REPO SETUP" "$BRIEF" || RS=/dev/null
  [ -s "$BRIEF" ] && grep -q "$ID" "$BRIEF" || {
    echo "FAIL brief missing/empty or lacks $ID"; exit 1
  }
  brief_keep "$ID" "$BRIEF"
  said python3 -I /opt/mdaai/hq/bin/main-ops/fablegate.py check "$ID" "$M" --path cli || exit 1
  phase route
  said python3 -I /opt/mdaai/hq/bin/main-ops/cutgate.py modelcheck "$ID" "$M" "$BRIEF" || exit 1
  said python3 -I /opt/mdaai/hq/bin/main-ops/fablegate.py check "$ID" "$M" --path cli || exit 1
  if [ -n "${DUP_OK:-}" ]; then
    echo "DUP_OK $ID $DUP_OK"
    echo "DUP_OK $ID $DUP_OK" >>"$W/$ID.log" 2>/dev/null || true
  else
    LD=$(python3 -I "${LAUNCHDUP_PY:-$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/launchdup.py}" check "$BRIEF" --id "$ID" 2>&1) || {
      rc=$?
      [ $rc = 3 ] && {
        echo "$LD (override only with DUP_OK=<reason>)"; exit 3
      }
      echo "WARN $ID launchdup error (launch continues): ${LD:0:200}"
    }
  fi
  case "$RSN" in shopapp) CGR=shopapp ;; examplelib) CGR=examplelib ;; exampledb) CGR=exampledb ;; exampletool-public) CGR=exampletool ;; *) CGR= ;; esac
  if [ -n "$CGR" ] && [ -z "${DUP_OK:-}" ]; then
    DG=$(python3 -I /opt/mdaai/hq/bin/main-ops/cutgate.py dupcheck "$BRIEF" --id "$ID" --repo "$CGR" 2>&1) || {
      [ $? = 3 ] && {
        echo "REFUSED $ID $DG (override only with DUP_OK=<reason>)"; exit 1
      }
      echo "WARN $ID cutgate dupcheck error (launch continues): ${DG:0:200}"
    }
  fi
  if [ -z "${ROUND_OK:-}" ]; then
    RG=$(python3 -I "${CUTGATE_PY:-/opt/mdaai/hq/bin/main-ops/cutgate.py}" launchcheck "$ID" 2>&1) || {
      rc=$?
      case $rc in 5 | 6 | 7 | 9)
        echo "$RG (override only with ROUND_OK=<reason>)"; exit 1
        ;;
      *)
        echo "REFUSED $ID WHY:CUTGATE launchcheck rc=$rc: ${RG:0:200} (override only with ROUND_OK=<reason>)"; exit 1
        ;;
      esac
    }
  fi
  phase cutgate-launchcheck
  if [ -z "${DATASAFE_OK:-}" ]; then
    DS=$(python3 -I "${CUTGATE_PY:-/opt/mdaai/hq/bin/main-ops/cutgate.py}" datasafe "$BRIEF" 2>&1) || {
      rc=$?
      case $rc in 7)
        echo "$DS (override only with DATASAFE_OK=<reason>)"; exit 1
        ;;
      *)
        echo "REFUSED $ID WHY:CUTGATE datasafe rc=$rc: ${DS:0:200} (override only with DATASAFE_OK=<reason>)"; exit 1
        ;;
      esac
    }
  fi
  if [ -z "${TESTFILES_OK:-}" ] && ! grep -qiE '^ROLE:[[:space:]]*(cutter|orchestrator)' "$BRIEF" 2>/dev/null && [[ $ID != *CUT* ]]; then
    TF=$(python3 -I "${TESTFILES_GATE:-/opt/mdaai/hq/bin/main-ops/testfiles_gate.py}" check "$BRIEF" --id "$ID" 2>&1) || {
      case $? in 9)
        echo "$TF (override only with TESTFILES_OK=<reason>)"; exit 1
        ;;
      *) echo "WARN $ID testfiles gate error (launch continues): ${TF:0:200}" ;; esac
    }
  fi
  LANE_EXPORTS=$(lane_cache_lines "$BRIEF" "$ID") || {
    _SAID=1; exit 1
  }
  G=$(python3 -I /opt/mdaai/hq/bin/main-ops/worker_telemetry.py guard "$ID" "$M" "$BRIEF") && GRC=0 || GRC=$?
  echo "$G"
  phase guard
  [ "$GRC" = 0 ] || [ "${CLAUDE_DRY:-${EXTLANE_DRY:-0}}" = 1 ] || exit 1
  [ "${CLAUDE_DRY:-${EXTLANE_DRY:-0}}" = 1 ] && {
    echo "DRY $ID claude -p --model $M${CW_EFFORT:+ --effort $CW_EFFORT} --permission-mode bypassPermissions cwd=$CWD route=cli"
    _CLEAN=0; exit 0
  }
  python3 -I /opt/mdaai/hq/bin/main-ops/tree-overlap.py "$ID" "$BRIEF" "$CWD" 2>/dev/null || true
  systemctl --user is-active -q "mdaai-w-$ID" && {
    echo "FAIL unit mdaai-w-$ID active"; exit 1
  }
  cont_branch "$ID" "$CWD" "$BRIEF" || exit 1
  reset_stale_slot "$ID" "$W" "$LAUNCH_TS"  
  echo "ROUTE cli $ID $M"
  python3 -I /opt/mdaai/hq/bin/main-ops/cardgate_lane.py pre claude "$ID" "$BRIEF" "$CWD" || {
    echo "REFUSED $ID: cardgate (claims/launch guard) see above"; exit 1
  }
  phase claim
  /opt/mdaai/hq/bin/main-ops/lessons-for --line "$BRIEF" "$ID" 2>/dev/null || true
  phase lessons
  cutter_step_text "$ID" "$BRIEF" >"$W/$ID.cutstep.txt" 2>/dev/null || : >"$W/$ID.cutstep.txt"
  shared_wt_text "$ID" "$BRIEF" >>"$W/$ID.cutstep.txt"
  local note noteroot="" sd_bin
  [ -z "${MDAAI_GATE_ROOT:-}" ] || noteroot=$(printf 'MDAAI_GATE_ROOT=%q ' "$MDAAI_GATE_ROOT")
  note="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/smpl-note"
  sd_bin="$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/scratch-dir"
  cat >$W/$ID.run.sh <<EOS
#!/bin/bash
SMPL_T0=\$(date +%s)  # start of this step for the time record
cd "$CWD" || exit 1
/opt/mdaai/hq/bin/main-ops/abspath-link "$CWD"
export PATH=/opt/mdaai/hq/bin/main-ops:\$PATH
export EXAMPLETOOL_CALLER=$ID  # caller column of the context-tool log
export TZ=${TZ:-UTC}
$(worker_scratch_head "$ID")  # judge scratch on disk, not /tmp tmpfs; per-run dir
_DISK_RUN_TMP="\$TMPDIR"
_MEM_TMP=""
if [ -x "$sd_bin" ]; then
  _MT=\$("$sd_bin" --tmpdir "$ID" --repo "$CWD" --disk "\$_DISK_RUN_TMP" --pid \$\$ --unit-name "mdaai-w-$ID") || _MT=""
  if [ -n "\$_MT" ] && [ "\$_MT" != "\$_DISK_RUN_TMP" ] && [ -d "\$_MT" ]; then
    rmdir "\$_DISK_RUN_TMP" 2>/dev/null || true
    export TMPDIR="\$_MT"
    _MEM_TMP="\$_MT"
  fi
fi
_clean_mem_tmp() { [ -z "\$_MEM_TMP" ] || "$sd_bin" --rm "\$_MEM_TMP" >/dev/null 2>&1 || true; _MEM_TMP=""; }
trap _clean_mem_tmp EXIT
$LANE_EXPORTS
export CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS=0
export HTIM_STEPS=/opt/mdaai/hq/.htim/steps.tsv HTIM_SPEEDUPS=/opt/mdaai/hq/.htim/speedups.tsv
# worker-only PreToolUse Bash hook bin/gate/worker-delete-guard.py (refuses rm -r / find -delete / git clean / rsync --delete outside scratch + card worktree
# without a brief DELETE-OK line). One merged settings file per worker (--settings takes one file): htim hooks (when cwd lacks them) + the guard. MAIN never gets it.
GS=$W/$ID.settings.json
python3 -I - "\$GS" "$CWD" <<'PYS'
import json, os, sys
gs, cwd = sys.argv[1:3]
base = {} if "holy-time-is-money" in (open(cwd + "/.claude/settings.json").read() if os.path.isfile(cwd + "/.claude/settings.json") else "") else json.load(open("/opt/mdaai/hq/.claude/htim-worker-settings.json"))
base.setdefault("hooks", {}).setdefault("PreToolUse", []).append({"matcher": "Bash", "hooks": [{"type": "command", "command": "[ -f /opt/mdaai/hq/bin/gate/worker-delete-guard.py ] || exit 0; exec python3 -I /opt/mdaai/hq/bin/gate/worker-delete-guard.py"}]})
base["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "[ -f /opt/mdaai/hq/bin/gate/hot-loop-guard.py ] || exit 0; exec python3 -I /opt/mdaai/hq/bin/gate/hot-loop-guard.py"}]})  # WHY:HOT-LOOP
base["hooks"]["PreToolUse"].append({"matcher": "Bash|Edit|Write|MultiEdit|NotebookEdit", "hooks": [{"type": "command", "command": "[ -f /opt/mdaai/hq/bin/gate/shared-wt-guard.py ] || exit 0; exec python3 -I /opt/mdaai/hq/bin/gate/shared-wt-guard.py"}]})  # idle outside a shared tree
base["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "[ -f /opt/mdaai/hq/bin/gate/worker-scan-guard.py ] || exit 0; exec python3 -I /opt/mdaai/hq/bin/gate/worker-scan-guard.py"}]})  # WHY:SCAN
base["hooks"]["PreToolUse"].append({"matcher": "Bash", "hooks": [{"type": "command", "command": "[ -f /opt/mdaai/hq/bin/gate/sanitize-wrap.py ] || exit 0; exec python3 -I /opt/mdaai/hq/bin/gate/sanitize-wrap.py", "timeout": 10}]})  # mask secrets, same wrapper as MAIN
base["hooks"]["PreToolUse"].append({"matcher": "Bash|Edit|Write|MultiEdit", "hooks": [{"type": "command", "command": "[ -f /opt/mdaai/hq/bin/gate/inplace-guard.py ] || exit 0; exec python3 -I -S /opt/mdaai/hq/bin/gate/inplace-guard.py"}]})  # WHY:INPLACE
base["includeCoAuthoredBy"] = False; base["attribution"] = {"commit": "", "pr": ""}  # no AI trailers in worker commits/PRs
json.dump(base, open(gs, "w"))
PYS
HTIMSET="--settings \$GS"
export MDAAI_WORKER_ID=$ID MDAAI_WORKER_CWD=$CWD MDAAI_BRIEF=$BRIEF  # guard env (worker sessions only)
P="\$(/opt/mdaai/hq/bin/main-ops/worker-prompt "$BRIEF" "$ID" "$RS")\$(cat $W/$ID.cutstep.txt 2>/dev/null)" # stable prefix first, handover last
# live telemetry. stream-json events (stamped "_ts") -> $ID.events.jsonl while running (bin/main-ops/board reads it);
# at exit the final text (+ stderr/errors) -> $ID.log, so the result parsing below sees the same text as before.
# CW_EXTRA="--session-id <uuid>" (round 1) / "--resume <uuid>" (later rounds) keeps one conversation, so a long prefix stays prompt-cached.
runc() { rm -f $W/.tele/$ID.json; : > $W/$ID.events.jsonl; WR=; [ -x /opt/mdaai/hq/bin/main-ops/worker-reap ] && WR="/opt/mdaai/hq/bin/main-ops/worker-reap $ID $W/$ID.events.jsonl --"; \$WR claude -p ${CW_EXTRA:-} \$HTIMSET --model "\$1" ${CW_EFFORT:+--effort $CW_EFFORT }--permission-mode bypassPermissions --output-format stream-json --verbose "\$P" < /dev/null 2> $W/$ID.err | python3 -I /opt/mdaai/hq/bin/main-ops/worker_telemetry.py stamp $W/$ID.events.jsonl; : > $W/$ID.log; cat $W/$ID.err >> $W/$ID.log; python3 -I /opt/mdaai/hq/bin/main-ops/worker_telemetry.py extract $W/$ID.events.jsonl $W/$ID.log; }
runc "$M"
# Fable limit/unrecognized -> rerun on Opus
case "$M" in *fable*) grep -qE "reached your Fable limit|unrecognized_model" $W/$ID.log && { mv $W/$ID.log $W/$ID.fable-limit.log; mv $W/$ID.events.jsonl $W/$ID.fable-limit.events.jsonl; runc claude-opus-5-6; };; esac
grep -Eo '(DID|DIDNT) $ID.*' $W/$ID.log | tail -n1 > $W/$ID.result
[ -s $W/$ID.result ] || grep -E '^[[:space:]]*(DID|DIDNT)\\b' $W/$ID.log | tail -n1 | sed -E 's/^[[:space:]]+//' > $W/$ID.result  # DID/DIDNT line without ID
# judges answer '<CARD> GOOD|BAD: ...' (METHOD 3); map it to DID/DIDNT
[ -s $W/$ID.result ] || { J=\$(grep -Eo '[A-Z][0-9]{4}-[A-Z0-9-]+ (GOOD|BAD)\b.*' $W/$ID.log | tail -n1 | cut -c1-280); case "\$J" in *' GOOD'*) echo "DID $ID \$J" > $W/$ID.result;; *' BAD'*) echo "DIDNT $ID \$J" > $W/$ID.result;; esac; }
# scouts answer 'FOUND|UNKNOWN <ID> ...' (METHOD 3); map it to DID/DIDNT
[ -s $W/$ID.result ] || { J=\$(grep -E '^[[:space:]]*(FOUND|UNKNOWN)\\b' $W/$ID.log | tail -n1 | sed -E 's/^[[:space:]]+//' | cut -c1-280); case "\$J" in FOUND*) echo "DID $ID \$J" > $W/$ID.result;; UNKNOWN*) echo "DIDNT $ID WHY:UNKNOWN \$J" > $W/$ID.result;; esac; }  # FOUND/UNKNOWN with or without the ID
# a worker may write its result line in an EARLIER message; .log keeps only the final text -> "no result line". Fall back to the last result line anywhere in events.jsonl (placeholders like <sha> skipped).
[ -s $W/$ID.result ] || { [ -f $W/$ID.events.jsonl ] && grep -Eo '(DID|DIDNT) $ID( [^"\\\\]*)?' $W/$ID.events.jsonl | grep -v -E '<(sha|n|why|one line)>' | tail -n1 > $W/$ID.result.tmp; [ -s $W/$ID.result.tmp ] && { sed 's/\$/ (from events.jsonl)/' $W/$ID.result.tmp > $W/$ID.result; }; rm -f $W/$ID.result.tmp; }
[ -s $W/$ID.result ] || echo "DIDNT $ID WHY:TOOL no result line" > $W/$ID.result
python3 -I /opt/mdaai/hq/bin/main-ops/cardgate_lane.py post claude "$ID" "$CWD" "$W/$ID.result" >> $W/$ID.cardgate.log 2>&1  # own-check + stale-base before DID, release at terminal
# Drop this worker's own scratch (judge mutants, cargo targets) at exit.
_clean_mem_tmp
$(worker_scratch_exit "$ID" claude)
# every finished worker wakes MAIN via the inbox bell
R=\$(head -c 400 $W/$ID.result); S=\$(echo "\$R" | cut -d' ' -f1)
printf '%s\thelper\t%s\t%s\t-\t%s\t%s\n' "\$(TZ=${TZ:-UTC} date '+%F %T')" "$ID" "\$S" "\$(echo "\$R" | cut -c1-120 | tr '\t' ' ')" "$W/$ID.result" >> /opt/mdaai/hq/state/inbox/inbox.tsv
[ ! -x "$note" ] || ${noteroot}"$note" --worker "$ID" "$BRIEF" "$W/$ID.result" "\$SMPL_T0" >/dev/null 2>&1 || true
EOS
  phase worker-prompt
  chmod +x $W/$ID.run.sh
  _CLEAN=0
  tmux has-session -t jobs 2>/dev/null || tmux new-session -d -s jobs -n idle 8>&-
  worker_unit_start "$ID" "$W/$ID.run.sh" "$CWD"
  phase unit-start
  launch_check "$ID" "mdaai-w-$ID"
}
main "$@"; exit $?
