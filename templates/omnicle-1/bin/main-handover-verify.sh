#!/bin/bash
# main-handover-verify.sh: checks that the new main session really started after a handover, and repairs it if not.
# Runs from a timer that the handover script sets.
# Without it, a failed restart can leave no main session running and nobody aware of it.
main() {
  umask 022
  MDAAI_ROOT=${MDAAI_ROOT:-/opt/mdaai/hq}
  MDAAI_LOOP=${MDAAI_LOOP:-$MDAAI_ROOT/bin/main-loop.sh}
  export MDAAI_TRANSCRIPTS=${MDAAI_TRANSCRIPTS:-$HOME/.claude/projects/$(cd "$MDAAI_ROOT" && pwd -P | sed 's/[^A-Za-z0-9]/-/g')}
  export TMUX_TMPDIR=${MDAAI_TMUX_TMPDIR:-$HOME/.mdaai-tmux} PATH=${MDAAI_PATH:-$HOME/.local/bin:/usr/bin:/bin}
  cd "$MDAAI_ROOT"
  v=$1
  L=state/main/restarts.log
  HP=$MDAAI_ROOT/bin/main-ops/handover-pack
  ts() { date -u +%FT%TZ; }
  id=$(cat state/main/session-id 2>/dev/null)
  loop=$(tmux list-panes -t main -F '#{pane_pid}' 2>/dev/null)
  ok=1
  grep -q "start fresh v$v $id" $L || ok=0
  [ -n "$loop" ] && pgrep -P "$loop" >/dev/null || ok=0
  [ -n "$id" ] && ls "$MDAAI_TRANSCRIPTS/$id.jsonl" >/dev/null 2>&1 || ok=0
  if [ $ok = 1 ]; then
    echo "$(ts) handover v$v VERIFIED ($id)" >>$L
    [ ! -f state/main/handover.json ] || "$HP" watch "$v"
    exit 0
  fi
  if [ -x "$HP" ]; then
    if [ -f state/main/handover.json ]; then
      "$HP" watch "$v"
      exit 0
    fi
    [ "$(cat state/main/version 2>/dev/null)" = "$v" ] || exit 0
    if [ -f state/main/fresh-start.prompt ]; then
      echo "$(ts) handover v$v: the swap never ran; running it now" >>$L
      "$HP" swap "$v"
      exit 0
    fi
  fi
  echo "$(ts) ALERT handover v$v NOT verified (id=$id loop=$loop); restarting session main" >>$L
  tmux has-session -t anchor 2>/dev/null || tmux new-session -d -s anchor /bin/sleep infinity
  if tmux has-session -t main 2>/dev/null; then
    tmux respawn-pane -k -t main "$MDAAI_LOOP"
  else tmux new-session -d -s main -x 200 -y 50 "$MDAAI_LOOP"; fi
  doctor=$MDAAI_ROOT/bin/main-ops/handover-doctor
  [ ! -x "$doctor" ] || "$doctor" start "v$v was not up 3 minutes after the handover; session main was restarted"
}
main "$@"; exit $?
