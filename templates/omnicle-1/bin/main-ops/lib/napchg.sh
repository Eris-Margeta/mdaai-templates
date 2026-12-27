# napchg.sh: waits until watched files change or a time limit passes; judge-loop.sh loads it.
napchg() {
  local max=$1 sig now t0 i=0 f
  shift
  _nsig() { for f in "$@"; do stat -c %Y "$f" 2>/dev/null; done | md5sum; }
  sig=$(_nsig "$@")
  t0=$SECONDS
  while [ $((SECONDS - t0)) -lt "$max" ]; do
    sleep 5
    [ $((SECONDS - t0)) -ge 10 ] && [ "$(_nsig "$@")" != "$sig" ] && return 0
  done
  return 0
}
