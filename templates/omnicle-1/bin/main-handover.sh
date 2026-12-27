#!/bin/bash
# main-handover.sh: hands the main session over to a fresh one that starts from a prompt you wrote.
# The main session runs it when its context is filling up. It refuses if checks fail.
# Without it, notes, decisions or uncommitted edits can be lost between sessions.
write_handover_notes() {
  local old=$1 new=$2 src=$3 out=$4 live=$5 body
  body=$(python3 - "$src" <<'PY'
import re, sys
lines = open(sys.argv[1], encoding="utf-8", errors="replace").read().splitlines()
stop = re.compile(
    r"^(?:<!--\s*htim:handover:start|##\s+(?:Wall time:|HANDOVER NOTES\s*\(full|OWNER CHAT|CARRIED \(gate\)))",
    re.I,
)
note_hdr = re.compile(r"^#+\s*(?:MAIN NOTES|HANDOVER NOTES(?!\s*\(full))\b", re.I)
start = next((i for i, l in enumerate(lines) if note_hdr.match(l)), None)
if start is not None:
    chunk = lines[start + 1 :]
elif lines and lines[0].startswith("# MAIN CORE"):
    chunk = []
else:
    chunk = lines
out = []
for l in chunk:
    if stop.match(l):
        break
    out.append(l)
print("\n".join(out))
PY
  )
  {
    printf '# Handover notes WRITTEN BY MAIN v%s FOR YOU = MAIN v%s (source %s; LIVE STATE at handover %s local time)\n' "$old" "$new" "$src" "$(TZ=${TZ:-UTC} date '+%d.%m %H:%M')"
    [ -z "$body" ] || printf '%s\n' "$body"
    echo "tmux sessions:"
    tmux ls 2>&1 | sed 's/^/  /' || true
    printf '%s\n' "$live"
  } >"$out"
}
GENERATED='^(private/chat/|private/orders/INDEX\.md$|private/main/(ENTRY[^/]*\.md|entry-[a-z]+\.json|handover-notes\.md)$|state/main/(CORE|inbox-digest)\.md$|state/fleet/(WORKTREES\.|DRIFT\.md$|drift)|state/cards/[A-Z]+\.tsv$|state/autoland/inbox\.offset$|state/(treecache/gatewall|extlane/usage|bundle/[^/]+)\.tsv$|state/treecache/.*\.(pass|fail)\.json$|state/cards/lanes/[a-z]+\.pass$|state/main/handover-notes/[^/]+\.md$|state/fleet/POOL-HOLD-[^/]+$|state/main/(NOW|DONE\.md|QUEUE\.md|LOST-MINUTES\.tsv|ci-scaler\.(beat|json))$|state/autoland/(batch/(wake|waits)|([^/]+/)*[^/]+\.json)$|state/bundle/[^/]+\.green$|state/workers/[^/]+\.brief\.md$)'
dirty_tracked() {
  git -c core.quotePath=false status --porcelain --untracked-files=no | cut -c4- | grep -v "^state/packs/" | grep -vxFf <(
    cut -d' ' -f1 state/main/DIRTY-OK 2>/dev/null
    echo /dev/null
  ) || true
}
commit_generated() {
  local f
  for _ in 1 2 3 4 5; do
    mapfile -t f < <(dirty_tracked | grep -E "$GENERATED")
    [ ${#f[@]} -gt 0 ] || return 0
    FMT_SKIP=1 bin/main-ops/mdaai-commit "state before the handover" -- "${f[@]}" >/dev/null 2>&1 || true
  done
}
bump_and_refresh_entry() {
  local new=$1 root=${2:-$MDAAI_ROOT} edoc=${3:-$ENTRYDOC}
  printf '%s\n' "$new" >"$root/state/main/version"
  MDAAI_ROOT="$root" python3 "$edoc" >/dev/null
}
main() {
  set -euo pipefail
  umask 022
  if [ "${MDAAI_ROLE:-}" = helper ]; then
    echo 'REFUSE helper cannot hand over MAIN' >&2
    exit 1
  fi
  MDAAI_ROOT=${MDAAI_ROOT:-/opt/mdaai/hq}
  . "$MDAAI_ROOT/bin/mdaai-path.sh"
  mdaai_path_check >&2 || {
    echo 'REFUSE handover: core tool missing from PATH (bin/mdaai-path.sh)' >&2; exit 1
  }
  if [ -n "${MDAAI_TMUX_TMPDIR:-}" ]; then export TMUX_TMPDIR=$MDAAI_TMUX_TMPDIR; fi
  cd "$MDAAI_ROOT"
  DRY=
  if [ "${1:-}" = --dry-run ]; then
    DRY=1; shift
  fi
  if [ -z "${1:-}" ]; then
    echo "REFUSE handover: no notes file. Usage: bin/main-handover.sh <notes> (e.g. state/out/v$(cat state/main/version 2>/dev/null)/handover-notes.md). Write your notes there first." >&2
    exit 1
  fi
  P=$1
  [ -s "$P" ] || {
    echo "REFUSE handover: notes file '$P' is empty or missing. Write your handover notes into it first." >&2
    exit 1
  }
  if [ -e state/main/handover.json ]; then
    echo "REFUSE handover: the last one is still open: $(bin/main-ops/handover-confirm status)" >&2; exit 1
  fi
  if [ -z "$DRY" ] && [ -n "$(find state/main/.handover-armed -newermt '-30 seconds' 2>/dev/null)" ]; then
    echo "WAIT 30 s (a handover was armed a moment ago; its new session is starting)"; exit 75
  fi
  [ -n "$DRY" ] || commit_generated
  dirty=$(dirty_tracked | grep -vE "$GENERATED" || true)
  if [ -n "$dirty" ] && [ -n "$DRY" ]; then
    echo "DRY WARN real handover would REFUSE (dirty tracked edits): $(echo $dirty | cut -c1-200)" >&2
  elif [ -n "$dirty" ]; then
    echo "REFUSE handover: commit (or list in state/main/DIRTY-OK) these tracked edits: $(echo $dirty | cut -c1-300)" >&2; exit 1
  fi
  BELL='BELL (fixed line, not from notes): your FIRST tool call is the bell as its own run_in_background Bash: /opt/mdaai/hq/bin/main-ops/inbox-wait --every 300 --max-lines 20 . Restart it after every read (filter WHY:DEAD). No bell = MAIN is deaf (it idles for hours). The predecessor'"'"'s bell is stopped at the swap; agent-guard counts only YOUR bell; watchdog wakes MAIN "MAIN has no bell" after 5 quiet min.'
  REG='FLEET REGISTRY: state/fleet/REGISTRY.md is the single truth for what runs where on host-main, host-b and the Mac (ports, units/timers, launchd, repo checkouts + sync, Claude/Jobs hooks, secret NAMES). Read its summary table at start (< 3 KB): sed -n "/^## Summary\$/,/^## Summary detail/p" state/fleet/REGISTRY.md. Names: CORE glossary line. Anything you add, move or remove (port, service, folder, repo, hook) goes into the registry in the SAME step; drift-check alarms in the inbox are fixed first. No loose ends.'
  MORT='MORTALITY: this session is ephemeral. Every decision, promise and open loop is written down the moment it happens: decision -> state/main/NOW line; promise to the owner -> state/owner/PROMISES.md (mark DONE when delivered); owner question -> state/owner/WAITING.md. Read PROMISES.md at start and keep every OPEN item. Never rely on context alone.'
  LIVEW='LIVE WORK: FIRST after bell: run /opt/mdaai/hq/bin/main-ops/card-ledger + bin/main-ops/live-work + /opt/mdaai/hq/bin/main-ops/handover-gate --start; every non-terminal card is yours (CUT = launch it, DID-UNLANDED = land it, DIDNT-STALE/LOST = relaunch or abandon; decide each, or a line in state/main/abandoned.txt); every NEW line = born during the handover window: act on it; every RUNNING worker stays (do not relaunch), every NO LANDER card gets a lander, QUEUE.md is your todo list (edit it the moment a step is decided or done). Everything live (cards, running, owner chat, promises, queue, journal, alarms) is in private/main/ENTRY.md: it is as binding as this prompt.'
  MACQ='MAC QUEUE: Keep the Mac queue fed. Check bin/main-ops/mac-queue (holder, FIFO waiters, idle s) every bell; a HOSTIDLE watchdog finding or a card DIDNT for "timed out waiting"/"CPU guard" = relaunch it at once and fix the queue. Keep the Mac fed: next Mac card queued before the current one finishes.'
  ENTRYL='START PACK: after the bell read EVERY file of private/main/pack/current/ in full: `ls private/main/pack/current`, then one plain Read per file, no limit, no offset, no grep, no helper (they are ENTRY 1 to 4, the WHOLE handover notes and ENTRY-more, frozen at the handover). Then run bin/main-ops/handover-pack check and print its output to the owner as your first message. It proves from your own transcript what you read; "NO" = read the named files and run it again. The old session is awake in its own window until then: it compares your statement with the end of its conversation and may send you a "HANDOVER MESSAGE n": take it in, write it down, act on it and tell the owner in one line that begins with "HANDOVER MESSAGE n". Only its ok archives it (state/GOVERNANCE.md section 6). After that private/main/ENTRY.md to ENTRY-4.md are the living state (owner Qs/promises/chat verbatim, cards, running, QUEUE, journal, alarms; refreshed 2 min + Stop + handover). Each bell adds an "ENTRY:" delta line. Write state only via bin/main-ops/note "<decision>" | --todo "<trigger> -> <action>" | --done "<text>". Long-running work = program docs state/programs/*.md (CORE section 3 lists them; ENTRY-3.md shows their Next lines): read state/GOVERNANCE.md first (reading order, what never to read, where things are written) and keep the program docs current via bin/main-ops/program.'
  compose() {
    {
      printf '%s\n' "$1"
      printf '\n%s\n' "$BELL"
      printf '\n%s\n' "$ENTRYL"
      printf '\n%s\n' "$LIVEW"
      printf '\n%s\n' "$MACQ"
      printf '\n%s\n' "$REG"
      printf '\n%s\n' "$MORT"
      printf '\nRead every file of /opt/mdaai/hq/private/main/pack/current/ in full now, then run bin/main-ops/handover-pack check and show the owner its output. This prompt is already in your context: never Read a *.prompt file.\n'
      printf '\n'
      "$MDAAI_ROOT/bin/main-ops/htim" handover "$MDAAI_ROOT"
    } >"$2"
  }
  enforce_gate() {
    local e
    e=$("$MDAAI_ROOT/bin/main-ops/enforce-doctor" --quiet 2>&1) || {
      echo "REFUSE handover: enforcement off: $(printf '%s\n' "$e" | grep -v '^NOTE' | tr '\n' ' ' | cut -c1-500)" >&2; return 1
    }
    "$MDAAI_ROOT/bin/main-ops/htim" verify-handover "$1" >/dev/null 2>&1 || {
      echo "REFUSE handover: prompt $1 lacks the holy-time-is-money handover block (htim verify-handover)" >&2; return 1
    }
  }
  ENTRYDOC="$MDAAI_ROOT/bin/main-ops/entry-doc"
  entry_gate() {
    local out
    for _ in 1 2; do
      python3 "$ENTRYDOC" >/dev/null && out=$(python3 "$ENTRYDOC" --gate "$@") && {
        printf '%s\n' "$out"; return 0
      }
    done
    printf '%s\n' "$out"; return 1
  }
  LIMIT=$(python3 -c 'import importlib.util,sys;s=importlib.util.spec_from_file_location("sn",sys.argv[1]);m=importlib.util.module_from_spec(s);s.loader.exec_module(m);print(m.prompt_limit())' "$MDAAI_ROOT/bin/state-now.py")
  if [ -n "$DRY" ]; then
    d=${TMPDIR:-/tmp}/handover-dry.$$
    core=$(python3 bin/state-now.py core) || {
      echo "HANDOVER DRY FAILED: core: $core" >&2; exit 1
    }
    compose "$core" "$d"
    rc=0
    [ -z "$dirty" ] || rc=1
    enforce_gate "$d" || rc=1
    lint=$(python3 bin/gate/memory-index-lint 2>&1) || {
      echo "REFUSE handover: $lint" >&2
      rc=1
    }
    mlast=$(cat state/main/mock-handover-last 2>/dev/null || echo 0)
    if [ $(($(cat state/main/version) + 1 - mlast)) -gt 10 ] && [ "${MOCK_OK:-0}" != 1 ]; then
      echo "REFUSE handover: mock handover due (last at v$mlast)" >&2
      rc=1
    fi
    db=$(wc -c <"$d")
    if [ "$db" -gt "$LIMIT" ]; then
      echo "REFUSE handover: final prompt $db B > $LIMIT B (trim CORE/STANDING pinned lines)" >&2
      rc=1
    else
      echo "PASS size: final prompt $db B <= $LIMIT B"
    fi
    gate=$(entry_gate --no-snapshot) || rc=$?
    printf '%s\n' "$gate" | tail -3
    echo "DRY prompt=$d bytes=$(wc -c <"$d") limit=$LIMIT sha=$(sha256sum <"$d" | cut -c1-16) entry=$(wc -c <private/main/ENTRY.md) gate_rc=$rc (nothing armed)"; exit $rc
  fi
  if [ "${OWNER_ORDERED:-}" != 1 ] && ! ow=$(MDAAI_GATE_ROOT=${MDAAI_GATE_ROOT:-$MDAAI_ROOT} python3 "$MDAAI_ROOT/bin/gate/owner-activity.py" --check); then
    echo "$ow"; exit 75
  fi
  loop=$(tmux list-panes -t main -F '#{pane_pid}')
  grep -q main-loop.sh /proc/$loop/cmdline
  cl=$(pgrep -P "$loop" -x claude || pgrep -P "$loop" claude | head -1)
  [ -n "$cl" ]
  doc=$(tmux list-panes -t =handover-doctor -F '#{pane_pid}' 2>/dev/null | head -1) || true
  case $doc in '' | *[!0-9]*) doc=0 ;; esac
  python3 - "$cl" "$$" "$doc" <<'PY'
import sys
from pathlib import Path

target, pid = map(int, sys.argv[1:3])
doctor = int(sys.argv[3]) if len(sys.argv) > 3 else 0
seen = set()
try:
    while pid > 1 and pid not in seen:
        if pid in (target, doctor):
            sys.exit(0)
        seen.add(pid)
        pid = int(Path(f'/proc/{pid}/stat').read_text().rsplit(')', 1)[1].split()[1])
except (OSError, ValueError, IndexError):
    pass
sys.exit('REFUSE caller is not descended from MAIN pane claude')
PY
  old=$(cat state/main/version)
  rl=$(grep -oE 'start fresh v[0-9]+' state/main/restarts.log 2>/dev/null | grep -oE '[0-9]+$' | sort -n | tail -1)
  [ -z "$rl" ] || [ "$rl" -le "$old" ] || old=$rl
  new=$((old + 1))
  mlast=$(cat state/main/mock-handover-last 2>/dev/null || echo 0)
  if [ $((new - mlast)) -gt 10 ] && [ "${MOCK_OK:-0}" != 1 ]; then
    echo "HANDOVER REFUSED: mock handover due (last at v$mlast, now v$old -> v$new). Run a mock successor (a worker that starts from the start prompt), fix + commit what it finds, echo $old > state/main/mock-handover-last, then hand over." >&2
    exit 3
  fi
  core=$(python3 bin/state-now.py core) || {
    echo "HANDOVER FAILED: $core" >&2
    echo "HANDOVER FAILED: $core"; exit 1
  }
  lint=$(python3 bin/gate/memory-index-lint 2>&1) || {
    echo "REFUSE handover: $lint" >&2; exit 1
  }
  live="NOTE: Agent-tool subagents of v$old died with it. Any agent the prompt calls running is DEAD: relaunch it if its output file is missing."
  mkdir -p private/main && chmod 700 private/main
  N=private/main/.handover-notes.$$
  write_handover_notes "$old" "$new" "$P" "$N" "$live"
  chmod 600 "$N"
  mkdir -p state/main/handover-notes && cp -f "$N" "state/main/handover-notes/v$new-from-v$old.md"
  mv -f "$N" private/main/handover-notes.md
  local miss prev=- t ok=
  for t in 1 2 3 4; do
    if gate=$(entry_gate); then
      ok=1; break
    fi
    miss=$(printf '%s\n' "$gate" | grep -oE 'MISSING .*' | sort) || true
    [ -n "$miss" ] && [ -z "$(comm -12 <(printf '%s\n' "$miss") <(printf '%s\n' "$prev"))" ] || break
    prev=$miss
  done
  if [ -z "$ok" ]; then
    echo "REFUSE handover: entry gate failed: $(printf '%s' "$gate" | tail -5 | tr '\n' ' ' | cut -c1-400)" >&2; exit 1
  fi
  printf '%s\n' "$gate" | tail -2 >&2
  G=state/main/fresh-start.prompt.gate
  compose "$core" "$G"
  enforce_gate "$G" || {
    rm -f "$G"; exit 1
  }
  b=$(wc -c <"$G")
  if [ "$b" -gt "$LIMIT" ]; then
    rm -f "$G"
    echo "REFUSE handover: stable prompt $b B > $LIMIT B (trim CORE)" >&2; exit 1
  fi
  mv -f "$G" state/main/fresh-start.prompt
  if ! bump_and_refresh_entry "$new" "$MDAAI_ROOT" "$ENTRYDOC"; then
    echo "WARN entry-doc regeneration after the version bump failed: ENTRY headers may name v$old" >&2
  fi
  "$MDAAI_ROOT/bin/main-ops/handover-pack" build "$new" >&2 || {
    rm -f state/main/fresh-start.prompt
    bump_and_refresh_entry "$old" "$MDAAI_ROOT" "$ENTRYDOC" || true
    echo "REFUSE handover: start pack not built (version back to v$old)" >&2; exit 1
  }
  echo "$(date -u +%FT%TZ) handover v$old->v$new requested (claude $cl)" >>state/main/restarts.log
  t=$(date +%s)
  systemd-run --user -q --collect --unit=mdaai-handover-v$new-$t --on-active=5 \
    --setenv=TMUX_TMPDIR=${MDAAI_TMUX_TMPDIR:-$HOME/.mdaai-tmux} "$MDAAI_ROOT/bin/main-ops/handover-pack" swap "$new" || {
      rm -f state/main/fresh-start.prompt
      sed -i "s/\(handover v[0-9]*->v$new\) requested/\1 undone/" state/main/restarts.log
      bump_and_refresh_entry "$old" "$MDAAI_ROOT" "$ENTRYDOC" || true
      echo "REFUSE handover: the timer for the swap was not set (version back to v$old)" >&2; exit 1
    }
  touch state/main/.handover-armed
  systemd-run --user -q --collect --unit=mdaai-handover-verify-v$new-$t --on-active=180 \
    "$MDAAI_ROOT/bin/main-handover-verify.sh" "$new" || echo "WARN verify timer not set; the watch goes on without it" >&2
  echo "handover v$old->v$new armed: v$new starts beside you in 5 s and is MAIN from then on. You stay awake, in tmux session"
  echo "standby-v$old, only to check it. End your turn now without a new bell. When v$new has read everything you get its debug"
  echo 'statement and answer with one command: bin/main-ops/handover-confirm send "<what is missing>", or bin/main-ops/handover-confirm ok'
}
[ "${HANDOVER_SOURCE_ONLY:-}" = 1 ] && return 0 2>/dev/null
run() {
  local doctor out rc
  doctor=${MDAAI_ROOT:-/opt/mdaai/hq}/bin/main-ops/handover-doctor
  if [ "${1:-}" = --dry-run ] || [ "${MDAAI_ROLE:-}" = helper ] || [ ! -x "$doctor" ] || ! out=$(mktemp -d); then
    main "$@"
    return
  fi
  (
    exec 9>"${doctor%/bin/main-ops/*}/state/main/.handover-run.lock"
    flock -n 9 || {
      echo "WAIT 60 s (another handover run is working right now; retry later)"; exit 75
    }
    main "$@"
  ) >"$out/out" 2>"$out/err"
  rc=$?
  cat "$out/out"
  cat "$out/err" >&2
  [ $rc = 0 ] || grep -q . "$out/err" || cp -f "$out/out" "$out/err"
  [ $rc = 0 ] || grep -q . "$out/err" || echo "REFUSE handover: stopped without a word, exit $rc (a command failed under set -e)" >"$out/err"
  case $rc in 0 | 75) ;; *) MDAAI_ROOT=${doctor%/bin/main-ops/*} "$doctor" refused $rc "$out/err" || true ;; esac
  rm -rf "$out"
  return $rc
}
run "$@"; exit $?
