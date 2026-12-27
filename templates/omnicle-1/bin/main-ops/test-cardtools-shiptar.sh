#!/usr/bin/env bash
# test-cardtools-shiptar.sh: tests which files cardtools-client.py packs when it sends a worktree elsewhere.
# Run by hand after changing that packing code.
# Without it, needed files can be left behind, or unwanted and outside paths sent along.
set -eu
HERE=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/shiptar.XXXXXX")
trap 'rm -rf "$T"' EXIT
pass=0
total=0
chk() {
  total=$((total + 1))
  if [ "$2" = ok ]; then
    pass=$((pass + 1))
    echo "ok   $1"
  else echo "FAIL $1"; fi
}
mk() {
  mkdir -p "$1/apps/phone/android/feature-x" "$1/apps/web/junk" "$1/apps/extra-in"
  : >"$1/apps/phone/android/settings.gradle.kts"
  echo k >"$1/apps/phone/android/feature-x/x.kt"
  head -c 100000 /dev/zero >"$1/apps/web/junk/big.bin"
  echo x >"$1/apps/extra-in/a.txt"
  if [ "$2" = 1 ]; then
    mkdir -p "$1/apps/phone/demo/assets" "$1/spec/vectors"
    echo '{}' >"$1/apps/phone/demo/assets/data.json"
    echo '{"v":1}' >"$1/spec/vectors/x.jsonl"
  fi
  [ -z "$3" ] || printf '# c\n\n%b' "$3" >"$1/apps/phone/android/android-test.with"
  git -C "$1" init -q
  git -C "$1" add -A
  git -C "$1" -c user.name=t -c user.email=t@t commit -qm i
}
tarlist() { python3 -I - "$HERE" "$1" <<'PY'
import sys, io, tarfile
sys.path.insert(0, sys.argv[1])
import importlib.util
spec = importlib.util.spec_from_file_location("cc", sys.argv[1] + "/cardtools-client.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
wt = sys.argv[2]
d = "apps/phone/android"
if hasattr(m, "ship_paths"):
    paths = m.ship_paths(wt, d, m.DEFAULT_EXTRA)
else:
    paths = [d] + list(m.DEFAULT_EXTRA)
for n in tarfile.open(fileobj=io.BytesIO(m.ship_tar(wt, paths))).getnames(): print(n)
PY
}
mk "$T/a" 1 'apps/extra-in\n'
L=$(tarlist "$T/a" 2>/dev/null)
echo "$L" | grep -q 'assets/data.json' && chk "a assets shipped" ok || chk "a assets shipped" no
echo "$L" | grep -q 'spec/vectors/x.jsonl' && chk "f spec/vectors/x.jsonl shipped" ok || chk "f spec/vectors/x.jsonl shipped" no
echo "$L" | grep -q 'apps/web/junk' && chk "b junk not shipped" no || chk "b junk not shipped" ok
echo "$L" | grep -q 'apps/extra-in/a.txt' && chk "c android-test.with path shipped" ok || chk "c android-test.with path shipped" no
mk "$T/d" 1 '../etc\n/etc\napps/extra-in\n'
L=$(tarlist "$T/d" 2>"$T/d.err")
{ ! echo "$L" | grep -q 'etc'; } && grep -q 'rejected' "$T/d.err" && echo "$L" | grep -q 'extra-in/a.txt' && chk "d ../etc and /etc rejected" ok || chk "d ../etc and /etc rejected" no
mk "$T/e" 0 ''
L=$(tarlist "$T/e" 2>/dev/null)
echo "$L" | grep -q 'feature-x/x.kt' && ! echo "$L" | grep -q assets && ! echo "$L" | grep -q 'spec/vectors' && chk "e repo without sibling ships fine" ok || chk "e repo without sibling ships fine" no
echo "tests=$pass/$total"
[ "$pass" = "$total" ]
