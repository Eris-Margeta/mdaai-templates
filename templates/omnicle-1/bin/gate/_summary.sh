#!/usr/bin/env bash
# _summary.sh: makes a shell gate always end with one clear PASS or FAIL line.
# Loaded by shell gate scripts; it also catches early exits.
# Without it, a gate that stopped halfway can look as if it passed.
_gate_finish() {
  local rc=$?
  trap - EXIT
  if [ -n "$gate_first_error" ] || [ "$rc" -ne 0 ]; then
    local reason=${gate_first_error:-exit $rc}
    reason=${reason//$'\n'/ }
    reason=${reason//$'\r'/ }
    printf 'FAIL %s\n' "$reason"
  else
    printf 'PASS %s\n' "$gate_counts"
  fi
  exit "$rc"
}
gate_error() {
  [ -n "$gate_first_error" ] || gate_first_error=$*; return 0
}
gate_setup() {
  gate_first_error= gate_counts=checks=1
  trap _gate_finish EXIT
  if [ "${1:-}" = --help ]; then
    gate_counts=checks=0
    printf 'Usage: %s (see script header for arguments and environment)\n' "${0##*/}"
    exit 0
  fi
}
if [ "${BASH_SOURCE[0]}" = "$0" ]; then
  gate_setup "$@"
  gate_counts=checks=0
fi
