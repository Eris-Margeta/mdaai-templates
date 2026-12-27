#!/bin/bash
# sccache-ensure.sh: makes sure the shared compiler cache server is running with safe settings.
# Called by ci-local and the card gate before they compile.
# Without it, builds can fail or run slowly because the cache server is gone or misconfigured.
set -uo pipefail

SCCACHE_TMPDIR="${SCCACHE_TMPDIR:-/opt/mdaai/work/tmp/sccache-tmp}"
SCCACHE_PROC="${SCCACHE_PROC:-/proc}"
SCCACHE_INFLIGHT_DELAY="${SCCACHE_INFLIGHT_DELAY:-0.3}"
SCCACHE_ENSURE_IDLE_TIMEOUT="${SCCACHE_ENSURE_IDLE_TIMEOUT:-0}"
SCCACHE_LOCK="${SCCACHE_LOCK:-$SCCACHE_TMPDIR/.ensure.lock}"

self_path() {
  if command -v readlink >/dev/null 2>&1; then
    local rp
    rp=$(readlink -f "$0" 2>/dev/null || true)
    if [ -n "$rp" ]; then
      printf '%s\n' "$rp"
      return 0
    fi
  fi
  printf '%s/%s\n' "$(cd "$(dirname "$0")" && pwd)" "${0##*/}"
}

ensure_tmpdir() {
  mkdir -p "$SCCACHE_TMPDIR" 2>/dev/null || true
  if [ ! -d "$SCCACHE_TMPDIR" ] || [ ! -w "$SCCACHE_TMPDIR" ]; then
    SCCACHE_TMPDIR="/tmp/sccache-tmp-$(id -u)"
    mkdir -p "$SCCACHE_TMPDIR" 2>/dev/null || true
  fi
}

is_real_sccache() {
  local p="$1" rp
  [ -n "$p" ] && [ -x "$p" ] || return 1
  [ -f "$(dirname "$p")/.sccache-ensure-shim" ] && return 1
  rp=$(readlink -f "$p" 2>/dev/null || printf '%s' "$p")
  [ "$rp" = "$(self_path)" ] && return 1
  return 0
}

find_sccache_bin() {
  local cand d
  if [ -n "${SCCACHE_BIN:-}" ]; then
    is_real_sccache "$SCCACHE_BIN" && {
      printf '%s\n' "$SCCACHE_BIN"; return 0
    }
    return 1
  fi
  if [ -n "${SCCACHE_PATH:-}" ]; then
    is_real_sccache "$SCCACHE_PATH" && {
      printf '%s\n' "$SCCACHE_PATH"; return 0
    }
    return 1
  fi
  local IFS=:
  for d in ${PATH:-}; do
    [ -n "$d" ] || continue
    [ "$d" = "${SCCACHE_SHIM_DIR:-}" ] && continue
    [ -f "$d/.sccache-ensure-shim" ] && continue
    cand="$d/sccache"
    if is_real_sccache "$cand"; then
      printf '%s\n' "$cand"
      return 0
    fi
  done
  if is_real_sccache "${HOME:-}/.cargo/bin/sccache"; then
    printf '%s\n' "$HOME/.cargo/bin/sccache"
    return 0
  fi
  return 1
}

spawn_server() {
  local bin="$1" mark key
  if command -v systemd-run >/dev/null 2>&1 && mark=$(mktemp "$SCCACHE_TMPDIR/unit.XXXXXX" 2>/dev/null); then
    key=$(printf '%s' "${SCCACHE_SERVER_UDS:-${SCCACHE_SERVER_PORT:-4226}}" | cksum | cut -d' ' -f1)
    XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}" SCCACHE_IDLE_TIMEOUT="$SCCACHE_ENSURE_IDLE_TIMEOUT" TMPDIR="$SCCACHE_TMPDIR" \
      systemd-run --user --scope --quiet --collect --unit="sccache-server-$key-$$-$RANDOM" \
      -p MemoryMax="${SCCACHE_SERVER_MEMORY_MAX:-16G}" -p MemorySwapMax=0 -p CPUQuota=800% -p OOMPolicy=continue \
      /bin/sh -c 'echo started >"$1"; exec "$2" --start-server' sh "$mark" "$bin" >/dev/null 2>&1 9>&-
    if [ -s "$mark" ]; then
      rm -f "$mark"
      return 0
    fi
    rm -f "$mark"
  fi
  SCCACHE_IDLE_TIMEOUT="$SCCACHE_ENSURE_IDLE_TIMEOUT" TMPDIR="$SCCACHE_TMPDIR" "$bin" --start-server >/dev/null 2>&1 9>&- || true
}

server_listens() {
  if [ -n "${SCCACHE_SERVER_UDS:-}" ]; then
    [ -S "$SCCACHE_SERVER_UDS" ]
  else
    (exec 3<>"/dev/tcp/127.0.0.1/${SCCACHE_SERVER_PORT:-4226}") 2>/dev/null
  fi
}

ensure_listening() {
  server_listens && return 0
  (
    { exec 9>"$SCCACHE_LOCK"; } 2>/dev/null && flock -w 15 9 2>/dev/null
    server_listens || spawn_server "$1"
  )
}

if [ "${1:-}" = "--shim-dir" ]; then
  shim_dir="${2:?usage: sccache-ensure.sh --shim-dir <dir>}"
  me=$(self_path)
  mkdir -p "$shim_dir"
  : >"$shim_dir/.sccache-ensure-shim"
  cat >"$shim_dir/sccache" <<EOF
#!/bin/sh
exec '$me' --wrap "\$@"
EOF
  chmod +x "$shim_dir/sccache"
  exit 0
fi

if [ "${0##*/}" = "sccache" ] || [ "${1:-}" = "--wrap" ] || [ "$#" -gt 0 ]; then
  [ "${1:-}" = "--wrap" ] && shift
  real_bin=$(find_sccache_bin || true)
  if [ -z "$real_bin" ]; then
    if [ "$#" -gt 0 ]; then
      case "$1" in
      -*) exit 127 ;;
      *) exec "$@" ;;
      esac
    fi
    exit 127
  fi
  ensure_tmpdir
  [ -n "${SCCACHE_SERVER_UDS:-}" ] && mkdir -p "$(dirname "$SCCACHE_SERVER_UDS")" 2>/dev/null
  case "${1:-}" in
  --start-server)
    server_listens || {
      spawn_server "$real_bin"; exit 0
    }
    exec env TMPDIR="$SCCACHE_TMPDIR" SCCACHE_IDLE_TIMEOUT="$SCCACHE_ENSURE_IDLE_TIMEOUT" "$real_bin" "$@"
    ;;
  -* | "") exec env TMPDIR="$SCCACHE_TMPDIR" SCCACHE_IDLE_TIMEOUT="$SCCACHE_ENSURE_IDLE_TIMEOUT" "$real_bin" "$@" ;;
  esac
  errf=$(mktemp "$SCCACHE_TMPDIR/wrap-err.XXXXXX" 2>/dev/null || mktemp)
  dead_re='Server startup failed|failed to start server process|[Cc]onnection refused|[Ff]ailed to connect|[Cc]onnection reset|[Bb]roken pipe|sccache: error: .*No such file or directory'
  ensure_listening "$real_bin"
  attempt=0
  while :; do
    env TMPDIR="$SCCACHE_TMPDIR" SCCACHE_IDLE_TIMEOUT="$SCCACHE_ENSURE_IDLE_TIMEOUT" "$real_bin" "$@" 2> >(tee "$errf" >&2)
    rc=$?
    [ "$rc" -ne 0 ] || break
    for _ in {1..40}; do [ -s "$errf" ] && break; sleep 0.05; done
    grep -qE "$dead_re" "$errf" 2>/dev/null || break
    attempt=$((attempt + 1))
    if [ "$attempt" -le 1 ]; then
      [ -n "${SCCACHE_SERVER_UDS:-}" ] && {
        [ -S "$SCCACHE_SERVER_UDS" ] && rm -f "$SCCACHE_SERVER_UDS"
        mkdir -p "$(dirname "$SCCACHE_SERVER_UDS")" 2>/dev/null
      }
      ensure_listening "$real_bin"
      continue
    fi
    rm -f "$errf"
    echo "sccache-ensure: WARN sccache server cannot start; running '$1' without cache" >&2
    exec "$@"
  done
  rm -f "$errf"
  exit "$rc"
fi

SCCACHE_BIN=$(find_sccache_bin || true)
if [ -z "$SCCACHE_BIN" ] || [ ! -x "$SCCACHE_BIN" ]; then
  exit 0
fi

ensure_tmpdir

if command -v flock >/dev/null 2>&1; then
  lock_file="$SCCACHE_LOCK"
  if ! { exec 9>"$lock_file"; } 2>/dev/null; then
    lock_file="/tmp/sccache-ensure-$(id -u).lock"
    { exec 9>"$lock_file"; } 2>/dev/null || true
  fi
  flock -w 15 9 2>/dev/null || true
fi

proc_env_val() {
  local pid="$1" key="$2"
  local f="$SCCACHE_PROC/$pid/environ"
  [ -r "$f" ] || return 0
  { tr '\0' '\n' <"$f"; } 2>/dev/null | awk -v k="${key}=" 'index($0, k) == 1 {print substr($0, length(k)+1); exit}'
}

find_server_pid() {
  local d pid cmd_file env_file argc arg0 base srv_uds srv_port
  local want_uds="${SCCACHE_SERVER_UDS:-}"
  local want_port="${SCCACHE_SERVER_PORT:-}"
  for d in "$SCCACHE_PROC"/[0-9]*; do
    [ -d "$d" ] || continue
    cmd_file="$d/cmdline"
    env_file="$d/environ"
    [ -r "$cmd_file" ] && [ -r "$env_file" ] || continue
    pid="${d##*/}"
    mapfile -t _args < <(tr '\0' '\n' <"$cmd_file" 2>/dev/null | awk 'NF > 0')
    argc="${#_args[@]}"
    [ "$argc" -eq 1 ] || continue
    arg0="${_args[0]}"
    base="${arg0##*/}"
    [ "$base" = "sccache" ] || continue
    srv_uds=$(proc_env_val "$pid" SCCACHE_SERVER_UDS)
    srv_port=$(proc_env_val "$pid" SCCACHE_SERVER_PORT)
    if [ -n "$want_uds" ]; then
      [ "$srv_uds" = "$want_uds" ] || continue
    else
      [ -z "$srv_uds" ] || continue
      if [ -n "$want_port" ]; then
        [ "$srv_port" = "$want_port" ] || continue
      else
        [ -z "$srv_port" ] || [ "$srv_port" = "4226" ] || continue
      fi
    fi
    printf '%s\n' "$pid"
    return 0
  done
  return 1
}

stat_num() {
  local text="$1" label="$2"
  awk -v lbl="$label" 'index($0, lbl) == 1 && substr($0, length(lbl)+1, 1) ~ /[ \t]/ {print $NF; exit}' <<<"$text"
}

is_stable_tmpdir() {
  local d="$1" stable="${SCCACHE_TMPDIR%/}"
  [ -z "$d" ] && return 0
  [ "$d" != "/" ] && d="${d%/}"
  [ -d "$d" ] || return 1
  case "$d" in
  "$stable" | /opt/mdaai/data/sccache-tmp | /tmp) return 0 ;;
  *) return 1 ;;
  esac
}

start_server() {
  ensure_tmpdir
  if [ -n "${SCCACHE_SERVER_UDS:-}" ]; then
    mkdir -p "$(dirname "$SCCACHE_SERVER_UDS")" 2>/dev/null
    [ "${stats_rc:-0}" -ne 0 ] && [ -S "$SCCACHE_SERVER_UDS" ] && rm -f "$SCCACHE_SERVER_UDS"
  fi
  spawn_server "$SCCACHE_BIN"
}

stats1=""
stats_rc=0
stats1=$(TMPDIR="$SCCACHE_TMPDIR" "$SCCACHE_BIN" --show-stats 2>/dev/null) || stats_rc=$?

pid=$(find_server_pid || true)

if [ "$stats_rc" -ne 0 ] || [ -z "$pid" ]; then
  start_server
  if ! TMPDIR="$SCCACHE_TMPDIR" "$SCCACHE_BIN" --show-stats >/dev/null 2>&1; then
    echo "sccache-ensure: WARN sccache server not reachable after start; compiles fall back to plain rustc" >&2
  fi
  exit 0
fi

srv_tmp=$(proc_env_val "$pid" TMPDIR)
srv_idle=$(proc_env_val "$pid" SCCACHE_IDLE_TIMEOUT)
if ! is_stable_tmpdir "$srv_tmp" || [ "$srv_idle" != "$SCCACHE_ENSURE_IDLE_TIMEOUT" ]; then
  exec1=$(stat_num "$stats1" "Compile requests executed")
  req1=$(stat_num "$stats1" "Compile requests")
  if [ "$SCCACHE_INFLIGHT_DELAY" != "0" ]; then
    sleep "$SCCACHE_INFLIGHT_DELAY"
  fi
  stats2=$(TMPDIR="$SCCACHE_TMPDIR" "$SCCACHE_BIN" --show-stats 2>/dev/null) || stats2=""
  exec2=$(stat_num "$stats2" "Compile requests executed")
  req2=$(stat_num "$stats2" "Compile requests")
  if [ "$exec1" != "$exec2" ] || [ "$req1" != "$req2" ]; then
    echo "sccache-ensure: skipping restart of pid=$pid (compile requests in flight: exec ${exec1:-?}->${exec2:-?} req ${req1:-?}->${req2:-?})" >&2
    exit 0
  fi
  TMPDIR="$SCCACHE_TMPDIR" "$SCCACHE_BIN" --stop-server >/dev/null 2>&1 || true
  start_server
fi

exit 0
