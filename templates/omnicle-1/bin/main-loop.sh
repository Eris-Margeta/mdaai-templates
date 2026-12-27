#!/bin/bash
# main-loop.sh: keeps the main session running: starts it, and resumes or renews it when it exits.
# It is the keeper loop of the main session.
# Without it, a crash would stop all work until someone restarts the session by hand.
main() {
  umask 022
  MDAAI_ROOT=${MDAAI_ROOT:-/opt/mdaai/hq}
  job_path() { echo /usr/local/bin:/usr/bin:/bin; }
  lib=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/main-ops/lib/job-path.sh
  [ ! -f "$lib" ] || . "$lib"
  export MDAAI_MAIN=1 PATH=${MDAAI_PATH:-$HOME/.local/bin:$PATH:$(job_path)} TERM=xterm-256color TMUX_TMPDIR=${MDAAI_TMUX_TMPDIR:-$HOME/.mdaai-tmux} TZ=${TZ:-UTC}
  cd "$MDAAI_ROOT" || exit 1
  BARE_FLAG=state/main/bare-launch
  BARE_ENV=(MDAAI_MAIN_BARE=1 DISABLE_AUTO_COMPACT=1 ENABLE_PROMPT_CACHING_1H=1 DISABLE_UPDATES=1
    CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 CLAUDE_CODE_DISABLE_CLAUDE_MDS=1 CLAUDE_CODE_DISABLE_ORG_MEMORY=1
    ENABLE_CLAUDEAI_MCP_SERVERS=false CLAUDE_CODE_DISABLE_BUNDLED_SKILLS=1 CLAUDE_CODE_DISABLE_POLICY_SKILLS=1
    CLAUDE_CODE_DISABLE_GIT_INSTRUCTIONS=1 CLAUDE_CODE_ATTRIBUTION_HEADER=0 CLAUDE_CODE_DISABLE_WORKFLOWS=1
    CLAUDE_CODE_DISABLE_ADVISOR_TOOL=1 CLAUDE_CODE_DISABLE_ARTIFACT=1 CLAUDE_CODE_DISABLE_CRON=1
    CLAUDE_CODE_ENABLE_PROMPT_SUGGESTION=false CLAUDE_CODE_DISABLE_TERMINAL_TITLE=1 CLAUDE_CODE_DISABLE_FAST_MODE=1)
  bare_opts() {
    OPTS=(--remote-control "$1" --model opus --effort high --permission-mode bypassPermissions
      --setting-sources project --settings "$MDAAI_ROOT/ops/main-bare.settings.json"
      --strict-mcp-config --disable-slash-commands --disallowedTools "mcp__*" --tools "Bash,Read,Edit,Write,Glob,Grep")
  }
  if [ "${1:-}" = --probe ]; then
    bare_opts "${2:?remote control name}"; shift 2
    exec env -u CLAUDE_CODE_AUTO_COMPACT_WINDOW -u MDAAI_MAIN "${BARE_ENV[@]}" claude "$@" "${OPTS[@]}"
  fi
  run_main() { claude "$@"; }
  mkdir -p state/main
  FRESH=state/main/fresh-start.prompt SID=state/main/session-id RET=state/main/retired-ids PEND=state/main/pending-archive
  touch $RET
  while true; do
    V=$(cat state/main/version 2>/dev/null || echo "?")
    if [ -f "$BARE_FLAG" ]; then
      MODE=bare
      bare_opts "MDAAI-HQ MAIN v$V (host-main)"
      unset CLAUDE_CODE_AUTO_COMPACT_WINDOW
      export "${BARE_ENV[@]}"
    else
      MODE=legacy
      export CLAUDE_CODE_AUTO_COMPACT_WINDOW=256000
      for kv in "${BARE_ENV[@]}"; do unset "${kv%%=*}"; done
      OPTS=(--remote-control "MDAAI-HQ MAIN v$V (host-main)" --model opus --effort high --permission-mode bypassPermissions
      )
    fi
    if [ -f "$FRESH" ]; then
      if [ -s $SID ]; then cat $SID >>$PEND; fi
      id=$(python3 -c 'import uuid;print(uuid.uuid4())')
      echo "$id" >$SID
      prompt=$(cat "$FRESH")
      mv -f "$FRESH" state/main/last-start.prompt
      echo "$(date +%FT%T%z) start fresh v$V $id mode=$MODE model=opus effort=high claude=$(claude --version | cut -d" " -f1)" >>state/main/restarts.log
      run_main "$prompt" --session-id "$id" "${OPTS[@]}"
    elif [ -s $SID ] && ! grep -qxF "$(cat $SID)" $RET; then
      id=$(cat $SID)
      echo "$(date -u +%FT%TZ) start resume v$V $id mode=$MODE" >>state/main/restarts.log
      rp="Keeper restart $(date -u +%FT%TZ): you were restarted (crash/exit/loop reload). Re-read docs/MAIN-RESUME.md tail, check tmux jobs windows, watcher, lanes and Jobs cards, then continue the work. Minimal chat."
      [ -s state/main/resume.prompt ] && {
        rp=$(cat state/main/resume.prompt)
        rm -f state/main/resume.prompt
      }
      watchdog_summary=$(MDAAI_ROOT="$MDAAI_ROOT" timeout 15s bin/main-ops/watchdog --summary 2>/dev/null) || watchdog_summary="Watchdog summary unavailable. Check the watchdog user service."
      rp="$rp"$'\n'"$watchdog_summary"
      rp="[main-loop resume: not owner input]"$'\n'"$rp"
      run_main --resume "$id" "$rp" "${OPTS[@]}"
    else
      echo "$(date -u +%FT%TZ) REFUSE: no pinned live MAIN id (state/main/session-id); not starting anything" >>state/main/restarts.log
      sleep 300; continue
    fi
    echo "$(date -u +%FT%TZ) exit $?" >>state/main/restarts.log
    if [ "$(cat $SID 2>/dev/null)" != "$id" ]; then
      echo "$(date -u +%FT%TZ) loop of $id ends: another session is MAIN" >>state/main/restarts.log
      exit 0
    fi
    sleep 10
    if [ -s state/main/last-start.prompt ] && ! ls "$HOME"/.claude/projects/*/"$id.jsonl" >/dev/null 2>&1; then
      echo "$(date -u +%FT%TZ) session $id never began: next start is a fresh one" >>state/main/restarts.log
      : >"$SID"
      mv -f state/main/last-start.prompt "$FRESH"
    fi
  done
}
main "$@"; exit $?
