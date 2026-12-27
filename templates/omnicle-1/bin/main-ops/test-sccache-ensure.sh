#!/bin/bash
# test-sccache-ensure.sh: tests sccache-ensure.sh, using a stand-in for the compile cache program.
# Run it by hand after changing that script.
# It catches changes that would leave the shared cache server badly set up or cut off builds.
set -uo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ENSURE="$HERE/sccache-ensure.sh"
T="${TMPDIR:-/opt/mdaai/work/tmp/W9999-CARD3969}/sccache-ensure-test.$$"
mkdir -p "$T"
trap 'rm -rf "$T"' EXIT

PASS=0
FAIL=0

ok() {
  PASS=$((PASS + 1))
  printf 'PASS: %s\n' "$1"
}

bad() {
  FAIL=$((FAIL + 1))
  printf 'FAIL: %s (%s)\n' "$1" "$2" >&2
}

assert_eq() {
  local name="$1" got="$2" want="$3"
  if [ "$got" = "$want" ]; then
    ok "$name"
  else
    bad "$name" "got='$got' want='$want'"
  fi
}

assert_contains() {
  local name="$1" hay="$2" needle="$3"
  if printf '%s' "$hay" | grep -Fq "$needle"; then
    ok "$name"
  else
    bad "$name" "missing '$needle' in '$hay'"
  fi
}

assert_not_contains() {
  local name="$1" hay="$2" needle="$3"
  if ! printf '%s' "$hay" | grep -Fq "$needle"; then
    ok "$name"
  else
    bad "$name" "unexpected '$needle' in '$hay'"
  fi
}

STUB="$T/stub-sccache"
cat >"$STUB" <<'EOF'
#!/bin/bash
LOG="${STUB_LOG:?}"
CALLS="${STUB_CALLS:?}"
case "${1:-}" in
  --show-stats)
    n=0
    [ -f "$CALLS" ] && n=$(cat "$CALLS")
    n=$((n + 1))
    printf '%s\n' "$n" > "$CALLS"
    printf 'show-stats TMPDIR=%s\n' "${TMPDIR:-}" >> "$LOG"
    if [ "${STUB_STATS_RC:-0}" != "0" ]; then
      exit "${STUB_STATS_RC}"
    fi
    if [ "$n" -eq 1 ]; then
      printf 'Compile requests                      %s\n' "${STUB_REQ1:-10}"
      printf 'Compile requests executed             %s\n' "${STUB_EXEC1:-5}"
    else
      printf 'Compile requests                      %s\n' "${STUB_REQ2:-10}"
      printf 'Compile requests executed             %s\n' "${STUB_EXEC2:-5}"
    fi
    exit 0
    ;;
  --start-server)
    printf 'start-server TMPDIR=%s SCCACHE_IDLE_TIMEOUT=%s\n' "${TMPDIR:-}" "${SCCACHE_IDLE_TIMEOUT:-}" >> "$LOG"
    exit 0
    ;;
  --stop-server)
    printf 'stop-server TMPDIR=%s\n' "${TMPDIR:-}" >> "$LOG"
    exit 0
    ;;
  *)
    printf 'other:%s TMPDIR=%s SCCACHE_IDLE_TIMEOUT=%s\n' "$*" "${TMPDIR:-}" "${SCCACHE_IDLE_TIMEOUT:-}" >> "$LOG"
    exit 0
    ;;
esac
EOF
chmod +x "$STUB"

mk_proc_entry() {
  local proc_root="$1" pid="$2" cmd_nul="$3" env_nul="$4"
  mkdir -p "$proc_root/$pid"
  printf "$cmd_nul" >"$proc_root/$pid/cmdline"
  printf "$env_nul" >"$proc_root/$pid/environ"
}

run_case() {
  local name="$1"
  CASE_DIR="$T/$name"
  rm -rf "$CASE_DIR"
  mkdir -p "$CASE_DIR/proc" "$CASE_DIR/caller-tmp"
  STUB_LOG="$CASE_DIR/stub.log"
  STUB_CALLS="$CASE_DIR/calls"
  STABLE_TMP="$CASE_DIR/stable-sccache-tmp"
  : >"$STUB_LOG"
}

run_case "no-server-rc1"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=1 \
  bash "$ENSURE"
rc=$?
log=$(cat "$STUB_LOG")
assert_eq "no-server rc=0" "$rc" "0"
assert_eq "no-server creates stable tmpdir" "$([ -d "$STABLE_TMP" ] && echo yes || echo no)" "yes"
assert_contains "no-server starts with stable TMPDIR + IDLE_TIMEOUT=0" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_not_contains "no-server does not stop" "$log" "stop-server"

run_case "no-server-rc0-empty-proc"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_contains "rc0+no-pid starts with stable TMPDIR + IDLE_TIMEOUT=0" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_not_contains "rc0+no-pid does not stop" "$log" "stop-server"

run_case "healthy-server"
mkdir -p "$STABLE_TMP"
mk_proc_entry "$CASE_DIR/proc" 4242 "/home/user/.cargo/bin/sccache\0" "PATH=/usr/bin\0TMPDIR=$STABLE_TMP\0SCCACHE_IDLE_TIMEOUT=0\0"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_not_contains "healthy server not stopped" "$log" "stop-server"
assert_not_contains "healthy server not started" "$log" "start-server"

run_case "unset-tmpdir-server"
mk_proc_entry "$CASE_DIR/proc" 4243 "/home/user/.cargo/bin/sccache\0" "PATH=/usr/bin\0SCCACHE_IDLE_TIMEOUT=0\0"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_not_contains "unset TMPDIR server not stopped" "$log" "stop-server"
assert_not_contains "unset TMPDIR server not started" "$log" "start-server"

run_case "stale-idle-server"
mk_proc_entry "$CASE_DIR/proc" 4244 "/opt/mdaai/data/ci-local/_cache/sccache/0.20.1/sccache\0" "TMPDIR=$CASE_DIR/deleted-judge-tmp\0"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  STUB_REQ1=12 STUB_EXEC1=7 STUB_REQ2=12 STUB_EXEC2=7 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_contains "stale idle server stopped" "$log" "stop-server"
assert_contains "stale idle server restarted with stable TMPDIR + IDLE_TIMEOUT=0" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"

run_case "perjob-existing-tmpdir-server"
mkdir -p "$CASE_DIR/other-job-tmp"
mk_proc_entry "$CASE_DIR/proc" 4246 "/home/user/.cargo/bin/sccache\0" "TMPDIR=$CASE_DIR/other-job-tmp\0SCCACHE_IDLE_TIMEOUT=0\0"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  STUB_REQ1=4 STUB_EXEC1=2 STUB_REQ2=4 STUB_EXEC2=2 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_contains "existing per-job TMPDIR server stopped" "$log" "stop-server"
assert_contains "existing per-job TMPDIR server restarted with stable TMPDIR" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"

run_case "missing-idle-timeout-server"
mkdir -p "$STABLE_TMP"
mk_proc_entry "$CASE_DIR/proc" 4247 "/home/user/.cargo/bin/sccache\0" "TMPDIR=$STABLE_TMP\0"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  STUB_REQ1=4 STUB_EXEC1=2 STUB_REQ2=4 STUB_EXEC2=2 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_contains "missing IDLE_TIMEOUT=0 server stopped" "$log" "stop-server"
assert_contains "missing IDLE_TIMEOUT=0 server restarted with IDLE_TIMEOUT=0" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"

run_case "stale-inflight-server"
mk_proc_entry "$CASE_DIR/proc" 4245 "/home/user/.cargo/bin/sccache\0" "TMPDIR=$CASE_DIR/deleted-judge-tmp\0"
err=$(TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  STUB_REQ1=12 STUB_EXEC1=7 STUB_REQ2=13 STUB_EXEC2=8 \
  bash "$ENSURE" 2>&1)
log=$(cat "$STUB_LOG")
assert_not_contains "inflight server NOT stopped (P4)" "$log" "stop-server"
assert_not_contains "inflight server NOT restarted (P4)" "$log" "start-server"
assert_contains "inflight skip logged" "$err" "in flight"

run_case "uds-and-client-ignored"
mkdir -p "$STABLE_TMP"
mk_proc_entry "$CASE_DIR/proc" 1001 "/usr/bin/sccache\0" "SCCACHE_SERVER_UDS=/tmp/other.sock\0TMPDIR=$CASE_DIR/gone-uds-tmp\0"
mk_proc_entry "$CASE_DIR/proc" 1002 "/usr/bin/sccache\0--show-stats\0" "TMPDIR=$CASE_DIR/gone-client-tmp\0"
mk_proc_entry "$CASE_DIR/proc" 1003 "/usr/bin/sccache\0" "TMPDIR=$STABLE_TMP\0SCCACHE_IDLE_TIMEOUT=0\0"
TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_BIN="$STUB" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=0 \
  bash "$ENSURE"
log=$(cat "$STUB_LOG")
assert_not_contains "UDS+client ignored, healthy TCP not stopped" "$log" "stop-server"
assert_not_contains "UDS+client ignored, healthy TCP not started" "$log" "start-server"

SCCACHE_BIN="$T/no-such-sccache" SCCACHE_TMPDIR="$T/missing-tmp" bash "$ENSURE"
assert_eq "missing binary exits 0" "$?" "0"
fb_out=$(PATH="$T/no-bin" HOME="$T/no-home" SCCACHE_BIN="$T/no-such-sccache" SCCACHE_TMPDIR="$T/missing-tmp" /bin/bash "$ENSURE" --wrap /bin/echo fallback-ok)
assert_eq "wrap fallback runs compiler when sccache absent" "$fb_out" "fallback-ok"

run_case "shim-wrap-prevents-perjob-tmpdir"
mkdir -p "$CASE_DIR/realbin" "$CASE_DIR/shim"
cp "$STUB" "$CASE_DIR/realbin/sccache"
chmod +x "$CASE_DIR/realbin/sccache"
bash "$ENSURE" --shim-dir "$CASE_DIR/shim"
assert_eq "shim dir creates sccache wrapper" "$([ -x "$CASE_DIR/shim/sccache" ] && echo yes || echo no)" "yes"
PATH="$CASE_DIR/shim:$CASE_DIR/realbin:$PATH" \
  TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" \
  sccache rustc --version
log=$(cat "$STUB_LOG")
assert_contains "shim passes stable TMPDIR + IDLE_TIMEOUT=0 to real sccache" "$log" "other:rustc --version TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_not_contains "shim never passes caller TMPDIR to real sccache" "$log" "TMPDIR=$CASE_DIR/caller-tmp"
: >"$STUB_LOG"
PATH="$CASE_DIR/realbin:$PATH" \
  TMPDIR="$CASE_DIR/caller-tmp" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" \
  bash "$ENSURE" rustc -vV
log=$(cat "$STUB_LOG")
assert_contains "RUSTC_WRAPPER direct invocation passes stable TMPDIR + IDLE_TIMEOUT=0" "$log" "other:rustc -vV TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"

python3 -m py_compile "$HERE/cardgate.py" "$HERE/ci_local_core.py"
assert_eq "cardgate.py and ci_local_core.py compile" "$?" "0"
grep -Fq "sccache-ensure.sh" "$HERE/cardgate.py"
assert_eq "cardgate.py calls sccache-ensure.sh" "$?" "0"
grep -Fq "sccache-ensure.sh" "$HERE/ci_local_core.py"
assert_eq "ci_local_core.py calls sccache-ensure.sh" "$?" "0"

run_case "cardgate-owncheck-cargo"
mkdir -p "$CASE_DIR/repo/src" "$CASE_DIR/realbin"
cp "$STUB" "$CASE_DIR/realbin/sccache"
chmod +x "$CASE_DIR/realbin/sccache"
cat >"$CASE_DIR/fake-cargo" <<'EOF'
#!/bin/bash
printf 'cargo TMPDIR=%s RUSTC_WRAPPER=%s\n' "${TMPDIR:-}" "${RUSTC_WRAPPER:-}" >> "${CARGO_LOG:?}"
if [ -n "${RUSTC_WRAPPER:-}" ]; then
  "$RUSTC_WRAPPER" rustc --version >/dev/null
fi
sccache rustc -vV >/dev/null
EOF
chmod +x "$CASE_DIR/fake-cargo"
git -C "$CASE_DIR/repo" init -q -b main
printf '[package]\nname = "t"\nversion = "0.1.0"\nedition = "2021"\n' >"$CASE_DIR/repo/Cargo.toml"
printf 'pub fn f() -> u8 { 1 }\n' >"$CASE_DIR/repo/src/lib.rs"
GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t \
  git -C "$CASE_DIR/repo" add -A
GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t \
  git -C "$CASE_DIR/repo" commit -qm base
BASE11=$(git -C "$CASE_DIR/repo" rev-parse HEAD)
printf 'pub fn f() -> u8 { 2 }\n' >"$CASE_DIR/repo/src/lib.rs"
git -C "$CASE_DIR/repo" diff >"$CASE_DIR/c.diff"
git -C "$CASE_DIR/repo" checkout -q src/lib.rs
CARGO_LOG="$CASE_DIR/cargo.log"
: >"$CARGO_LOG"
TMPDIR="$CASE_DIR/caller-tmp" \
  PATH="$CASE_DIR/realbin:$PATH" \
  RUSTC_WRAPPER="$CASE_DIR/realbin/sccache" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  SCCACHE_BIN="$CASE_DIR/realbin/sccache" \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=1 \
  CARDGATE_ROOT="$CASE_DIR/cgroot" \
  CARDGATE_CARGO="$CASE_DIR/fake-cargo" \
  CARGO_LOG="$CARGO_LOG" \
  python3 -I "$HERE/cardgate.py" owncheck --lane t --repo "$CASE_DIR/repo" --base "$BASE11" --diff "$CASE_DIR/c.diff" W-CG11 >/dev/null 2>&1
rc=$?
log=$(cat "$STUB_LOG")
clog=$(cat "$CARGO_LOG")
assert_eq "cardgate owncheck cargo rc=0" "$rc" "0"
assert_contains "cardgate ensured server before cargo" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_contains "cardgate cargo RUSTC_WRAPPER wrapped sccache with stable TMPDIR" "$log" "other:rustc --version TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_contains "cardgate PATH shim wrapped sccache with stable TMPDIR" "$log" "other:rustc -vV TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_not_contains "cardgate never leaked caller TMPDIR to sccache" "$log" "TMPDIR=$CASE_DIR/caller-tmp"
assert_contains "cardgate kept caller TMPDIR for cargo itself" "$clog" "cargo TMPDIR=$CASE_DIR/caller-tmp"

run_case "ci-local-core-cargo-and-start-server"
mkdir -p "$CASE_DIR/repo2" "$CASE_DIR/realbin"
cp "$STUB" "$CASE_DIR/realbin/sccache"
chmod +x "$CASE_DIR/realbin/sccache"
cat >"$CASE_DIR/realbin/cargo" <<'EOF'
#!/bin/bash
printf 'ci-cargo TMPDIR=%s\n' "${TMPDIR:-}" >> "${CARGO_LOG:?}"
"$RUSTC_WRAPPER" rustc --version >/dev/null
EOF
chmod +x "$CASE_DIR/realbin/cargo"
git -C "$CASE_DIR/repo2" init -q -b main
echo hi >"$CASE_DIR/repo2/f.txt"
GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t \
  git -C "$CASE_DIR/repo2" add -A
GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t \
  git -C "$CASE_DIR/repo2" commit -qm base
SHA12=$(git -C "$CASE_DIR/repo2" rev-parse HEAD)
CARGO_LOG="$CASE_DIR/ci-cargo.log"
: >"$CARGO_LOG"
PATH="$CASE_DIR/realbin:$PATH" \
  SCCACHE_TMPDIR="$STABLE_TMP" \
  SCCACHE_PROC="$CASE_DIR/proc" \
  SCCACHE_INFLIGHT_DELAY=0 \
  SCCACHE_BIN="$CASE_DIR/realbin/sccache" \
  STUB_LOG="$STUB_LOG" STUB_CALLS="$STUB_CALLS" STUB_STATS_RC=1 \
  CARGO_LOG="$CARGO_LOG" \
  python3 - "$HERE" "$CASE_DIR" "$SHA12" "$STABLE_TMP" "$STUB_LOG" "$STUB_CALLS" "$CARGO_LOG" <<'PY'
import argparse, os, sys
sys.path.insert(0, sys.argv[1])
import ci_local_core as c
d, sha, stmp, slog, scalls, clog = sys.argv[2:8]
a = argparse.Namespace(scratch=os.path.join(d, "run"), cache=os.path.join(d, "cache"), mirror=os.path.join(d, "repo2"), sha=sha, base=sha, parallel=1, cargo_jobs=1)
r = c.Runner(a)
r.log = lambda m: None
ws = r.workspace("rust-backend")
steps = [
    {"run": "sccache --start-server"},
    {"run": "cargo build", "env": {"RUSTC_WRAPPER": "sccache"}},
]
wfd = {
    "env": {
        "SCCACHE_TMPDIR": stmp,
        "SCCACHE_PROC": os.path.join(d, "proc"),
        "SCCACHE_INFLIGHT_DELAY": "0",
        "SCCACHE_BIN": os.path.join(d, "realbin", "sccache"),
        "STUB_LOG": slog,
        "STUB_CALLS": scalls,
        "STUB_STATS_RC": "1",
        "CARGO_LOG": clog,
    }
}
st = r.base_state(wfd, "rust-backend", {"timeout-minutes": 1, "steps": steps}, ws, None, "rust-backend")
st["path"].insert(0, os.path.join(d, "realbin"))
with open(os.path.join(d, "ci.log"), "wb") as lf:
    ok = r.exec_steps(steps, st, lf, "rust-backend")
assert ok, open(os.path.join(d, "ci.log")).read()
PY
rc=$?
log=$(cat "$STUB_LOG")
clog=$(cat "$CARGO_LOG")
assert_eq "ci_local_core Runner steps ok" "$rc" "0"
assert_contains "ci_local_core sccache --start-server used stable TMPDIR + IDLE_TIMEOUT=0" "$log" "start-server TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_contains "ci_local_core cargo RUSTC_WRAPPER used stable TMPDIR + IDLE_TIMEOUT=0" "$log" "other:rustc --version TMPDIR=$STABLE_TMP SCCACHE_IDLE_TIMEOUT=0"
assert_not_contains "ci_local_core never leaked per-run rt TMPDIR to sccache" "$log" "TMPDIR=$CASE_DIR/run/"
assert_contains "ci_local_core kept its own per-run TMPDIR for cargo itself" "$clog" "ci-cargo TMPDIR=$CASE_DIR/run/"


CASE_DIR="$T/case-a"
rm -rf "$CASE_DIR"
mkdir -p "$CASE_DIR/bin" "$CASE_DIR/uds" "$CASE_DIR/caller-tmp"
cat >"$CASE_DIR/bin/sccache" <<'EOF'
#!/bin/bash
if [ -n "${SCCACHE_SERVER_UDS:-}" ] && [ ! -d "$(dirname "$SCCACHE_SERVER_UDS")" ]; then
  echo "sccache: error: Server startup failed: No such file or directory (os error 2)" >&2
  exit 2
fi
if [ "${STUB_NEVER_STARTS:-0}" = 1 ]; then
  echo "sccache: error: Server startup failed: Address already in use" >&2
  exit 2
fi
exec "$@"
EOF
chmod +x "$CASE_DIR/bin/sccache"
cat >"$CASE_DIR/bin/fakerustc" <<'EOF'
#!/bin/bash
echo "rustc 1.100.1 (fake)"
EOF
chmod +x "$CASE_DIR/bin/fakerustc"
UDS_DIR="$CASE_DIR/uds/gone/job-hash"
out=$(SCCACHE_BIN="$CASE_DIR/bin/sccache" SCCACHE_TMPDIR="$CASE_DIR/stable" \
  SCCACHE_SERVER_UDS="$UDS_DIR/sccache.sock" bash "$ENSURE" --wrap "$CASE_DIR/bin/fakerustc" -vV 2>"$CASE_DIR/err")
rc=$?
assert_eq "case missing socket parent dir: shim rc=0" "$rc" "0"
assert_contains "case missing socket parent dir: compiler output passed through" "$out" "rustc 1.100.1"
if [ -d "$UDS_DIR" ]; then ok "case shim recreated the socket parent dir"; else bad "case shim recreated the socket parent dir" "missing $UDS_DIR"; fi

out=$(SCCACHE_BIN="$CASE_DIR/bin/sccache" SCCACHE_TMPDIR="$CASE_DIR/stable" STUB_NEVER_STARTS=1 \
  SCCACHE_SERVER_UDS="$CASE_DIR/uds/x/sccache.sock" bash "$ENSURE" --wrap "$CASE_DIR/bin/fakerustc" -vV 2>"$CASE_DIR/err2")
rc=$?
assert_eq "case server cannot start: shim rc=0 (never fails the build)" "$rc" "0"
assert_contains "case server cannot start: ran compiler directly" "$out" "rustc 1.100.1"
assert_contains "case server cannot start: WARN on stderr" "$(cat "$CASE_DIR/err2")" "WARN"
assert_eq "case exactly one WARN line" "$(grep -c 'sccache-ensure: WARN' "$CASE_DIR/err2")" "1"

CASE_DIR="$T/case-b"
rm -rf "$CASE_DIR"
mkdir -p "$CASE_DIR/bin" "$CASE_DIR/run" "$CASE_DIR/caller-tmp"
cat >"$CASE_DIR/bin/sccache" <<'EOF'
#!/bin/bash
S="${SCCACHE_SERVER_UDS:-}"
echo "$*" >>"${STUB_LOG:?}"
case "${1:-}" in
  --start-server) [ "${STUB_NEVER_STARTS:-0}" = 1 ] && exit 1; [ -n "$S" ] && { mkdir -p "$(dirname "$S")"; rm -f "$S"; }; : >"${STUB_UP:?}"; exit 0 ;;
  --show-stats) [ -f "${STUB_UP:?}" ] && exit 0; exit 1 ;;
esac
if [ "${STUB_NEVER_STARTS:-0}" = 1 ] || [ ! -f "${STUB_UP:?}" ]; then
  echo "sccache: error: Connection refused (os error 111)" >&2
  exit 2
fi
exec "$@"
EOF
chmod +x "$CASE_DIR/bin/sccache"
printf '#!/bin/bash\necho "rustc 1.100.1 (fake)"\n' >"$CASE_DIR/bin/fakerustc"
chmod +x "$CASE_DIR/bin/fakerustc"
export STUB_LOG="$CASE_DIR/stub.log" STUB_UP="$CASE_DIR/up"
: >"$STUB_LOG"
mkdir -p "$CASE_DIR/run/a"
out=$(SCCACHE_BIN="$CASE_DIR/bin/sccache" SCCACHE_TMPDIR="$CASE_DIR/stable" SCCACHE_SERVER_UDS="$CASE_DIR/run/a/sccache.sock" \
  bash "$ENSURE" --wrap "$CASE_DIR/bin/fakerustc" -vV 2>"$CASE_DIR/err1")
rc=$?
assert_eq "case dead server: wrap rc=0" "$rc" "0"
assert_contains "case dead server: compiled after restart" "$out" "rustc 1.100.1"
assert_contains "case dead server: --start-server issued" "$(cat "$STUB_LOG")" "start-server"
assert_not_contains "case dead server: no WARN when restart works" "$(cat "$CASE_DIR/err1")" "WARN"
rm -f "$STUB_UP"
rm -rf "$CASE_DIR/run/b"
SCCACHE_BIN="$CASE_DIR/bin/sccache" SCCACHE_TMPDIR="$CASE_DIR/stable" SCCACHE_SERVER_UDS="$CASE_DIR/run/b/sccache.sock" \
  SCCACHE_PROC="$CASE_DIR/noproc" bash "$ENSURE" 2>"$CASE_DIR/err2"
rc=$?
assert_eq "case ensure mode rc=0 with per-run dir deleted" "$rc" "0"
if [ -d "$CASE_DIR/run/b" ] && [ -f "$STUB_UP" ]; then ok "case ensure mode recreated dir and started server"; else bad "case ensure mode recreated dir and started server" "dir/up missing"; fi
rm -f "$STUB_UP"
STUB_NEVER_STARTS=1 SCCACHE_BIN="$CASE_DIR/bin/sccache" SCCACHE_TMPDIR="$CASE_DIR/stable" SCCACHE_SERVER_UDS="$CASE_DIR/run/c/sccache.sock" \
  SCCACHE_PROC="$CASE_DIR/noproc" bash "$ENSURE" 2>"$CASE_DIR/err3"
rc=$?
assert_eq "case ensure mode start fails: rc=0 (step stays green)" "$rc" "0"
assert_contains "case ensure mode start fails: WARN" "$(cat "$CASE_DIR/err3")" "WARN"
rm -f "$STUB_UP"
out=$(STUB_NEVER_STARTS=1 SCCACHE_BIN="$CASE_DIR/bin/sccache" SCCACHE_TMPDIR="$CASE_DIR/stable" SCCACHE_SERVER_UDS="$CASE_DIR/run/d/sccache.sock" \
  bash "$ENSURE" --wrap "$CASE_DIR/bin/fakerustc" -vV 2>"$CASE_DIR/err4")
rc=$?
assert_eq "case never starts: wrap rc=0" "$rc" "0"
assert_contains "case never starts: plain compiler ran" "$out" "rustc 1.100.1"
assert_eq "case never starts: one WARN" "$(grep -c 'sccache-ensure: WARN' "$CASE_DIR/err4")" "1"
unset STUB_LOG STUB_UP

printf 'SUMMARY: %d/%d passed\n' "$PASS" "$((PASS + FAIL))"
[ "$FAIL" -eq 0 ]
