#!/usr/bin/env bash
# mode_guard.sh: gives shell scripts two checks: the model fits the card, and paid use is allowed.
# Meant to be sourced by other scripts; both checks rely on bin/mode.
# Without it, a card can run on the wrong model or spend money in a free-only mode.
mode_require_model() {
  local mode_bin
  if [[ $# != 2 ]]; then
    printf '%s\n' 'REFUSED: card and full model id required' >&2
    return 1
  fi
  mode_bin=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || return 1
  "$mode_bin/mode" "$1" --model "$2"
}

mode_require_paid() {
  local mode_bin resolved
  mode_bin=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd) || return 1
  resolved=$("$mode_bin/mode" "$1") || return 1
  case "$resolved" in
  *' PAID=0')
    printf '%s\n' 'REFUSED: mode FREE'; return 1
    ;;
  *' PAID=1') return 0 ;;
  *)
    printf '%s\n' 'REFUSED: cannot resolve paid mode' >&2; return 1
    ;;
  esac
}
