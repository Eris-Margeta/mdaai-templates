#!/usr/bin/env bash
# test-autoland-index.sh
set -u
here=$(cd "$(dirname "$0")/.." && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/alindex.XXXXXX")
trap 'rm -rf "$T"' EXIT
export AUTOLAND_UNDER_TEST=${AUTOLAND_UNDER_TEST:-$here/autoland}
cat >"$T/run.py" <<'PY'
# run.py <autoland> <counts file> <args>: one real pass; writes "<opens of card files> <distinct>"; KILL_AT=<n> kills at open n
import os, runpy, signal, sys
script, counts, args = sys.argv[1], sys.argv[2], sys.argv[3:]
st = os.path.join(os.environ["AUTOLAND_ROOT"], "state/autoland")
seen = []
def hook(ev, a):
    if ev != "open" or not isinstance(a[0], (str, os.PathLike)):
        return
    p, mode = os.fspath(a[0]), a[1]
    if os.path.dirname(p) == st and p.endswith(".json") and "w" not in (mode or ""):
        seen.append(p)
        if len(seen) == int(os.environ.get("KILL_AT", "0")):
            os.kill(os.getpid(), signal.SIGKILL)
sys.addaudithook(hook)
sys.argv = [script, *args]
sys.path.insert(0, os.path.dirname(script))
try:
    runpy.run_path(script, run_name="__main__")
except SystemExit as e:
    if e.code:
        raise
finally:
    open(counts, "w").write("%d %d\n" % (len(seen), len(set(seen))))
PY
fail=0
ok() { echo "ok   $1"; }
bad() {
  echo "FAIL $1"
  fail=1
}

fresh() {
  export AUTOLAND_ROOT=$T/$1
  mkdir -p "$AUTOLAND_ROOT/state/autoland" "$AUTOLAND_ROOT/state/main" "$AUTOLAND_ROOT/state/inbox"
  python3 -I - "$AUTOLAND_ROOT/state/autoland" <<'PY'
import json, sys
from pathlib import Path
st = Path(sys.argv[1])
for i in range(3050):
    live = i % 61 == 0
    c = "C%04d" % i
    r = {"id": c, "did": 1, "step": "ci" if live else "done", "end": None if live else "LANDED",
         "ended": 2, "n": {}, "path": ["did"], "job": None}
    (st / (c + ".json")).write_text(json.dumps(r))
    if live:
        (st / (c + ".hold")).write_text("test")
PY
}
pass() {
  python3 -I "$T/run.py" "$AUTOLAND_UNDER_TEST" "$T/counts" "$@" >"$T/out" 2>&1
  rc=$?
  read -r opens distinct <"$T/counts" 2>/dev/null || {
    opens=-1
    distinct=-1
  }
  rm -f "$T/counts"
}
few() {
  if [ "$rc" = 0 ] && [ "$opens" -ge 0 ] && [ "$opens" -le "$2" ]; then ok "$1 (opened $opens)"; else
    bad "$1 rc=$rc opened=$opens max=$2"
    tail -5 "$T/out"
  fi
}
open_ids() {
  python3 -I - "$AUTOLAND_UNDER_TEST" <<'PY'
import importlib.machinery, importlib.util, os, sys
sys.dont_write_bytecode = True
p = sys.argv[1]
sys.path.insert(0, os.path.dirname(p))
l = importlib.machinery.SourceFileLoader("al", p)
m = importlib.util.module_from_spec(importlib.util.spec_from_loader("al", l))
l.exec_module(m)
print(" ".join(sorted(m.open_recs())))
PY
}
want=$(python3 -I -c 'print(" ".join("C%04d" % i for i in range(0, 3050, 61)))')
all_open() { if [ "$(open_ids)" = "$want" ]; then ok "$1: all 50 open cards seen"; else bad "$1: open cards lost or added"; fi; }
idx() { echo "$AUTOLAND_ROOT/state/out/autoland-done.index"; }

fresh a
pass
few "first pass reads each card once" 3050
pass
few "second pass" 60
pass
few "third pass" 60
all_open "with index"
n=$(find "$AUTOLAND_ROOT/state/autoland" -name '*.json' | wc -l)
if [ "$n" = 3050 ]; then ok "every card file is where it was"; else bad "card files: $n of 3050"; fi

python3 -I - "$AUTOLAND_ROOT/state/autoland" <<'PY'
import json, os, sys
st = sys.argv[1]
for c, inplace in (("C0001", True), ("C0002", False)):
    p = "%s/%s.json" % (st, c)
    r = json.load(open(p))
    r.update(step="ci", end=None)
    q = p if inplace else p + ".new"
    open(q, "w").write(json.dumps(r))
    if not inplace:
        os.replace(q, p)
    open("%s/%s.hold" % (st, c), "w").write("test")
PY
got=" $(open_ids) "
case "$got" in *" C0001 C0002 "*) ok "a reopened card is seen" ;; *) bad "a reopened card stays done" ;; esac

for kind in garbage wrong-shape other-version old missing; do
  fresh "b-$kind"
  pass
  case $kind in
  garbage) printf '{"v":1,"built":' >"$(idx)" ;;
  wrong-shape) printf '{"v":1,"built":%s,"done":[1,2]}' "$(date +%s)" >"$(idx)" ;;
  other-version | old)
    python3 -I - "$AUTOLAND_ROOT/state/autoland" "$(idx)" "$kind" <<'PY'
import json, os, sys, time
st, out, kind = sys.argv[1:]
done = {}
for n in os.listdir(st):
    if n.endswith(".json"):
        s = os.stat(os.path.join(st, n))
        done[n[:-5]] = [s.st_ino, s.st_mtime_ns, s.st_size]
v, built = (0, time.time()) if kind == "other-version" else (1, time.time() - 8 * 86400)
json.dump({"v": v, "built": built, "done": done}, open(out, "w"))
PY
    ;;
  missing) rm -f "$(idx)" ;;
  esac
  all_open "$kind index"
  pass
  pass
  few "$kind index built anew" 60
done

fresh c
KILL_AT=1500 pass 2>/dev/null
if [ "$rc" != 0 ]; then ok "pass killed half way"; else bad "the kill did not happen"; fi
all_open "after a killed pass"
pass
pass
few "pass after a killed one" 60

fresh d
for i in 1 2; do python3 -I "$T/run.py" "$AUTOLAND_UNDER_TEST" "$T/c$i" >"$T/o$i" 2>&1 & done
p=0
for j in $(jobs -p); do wait "$j" || p=1; done
open_ids >"$T/s1" &
s1=$!
open_ids >"$T/s2" &
s2=$!
wait "$s1" "$s2"
if [ "$p" = 0 ] && [ "$(cat "$T/s1")" = "$want" ] && [ "$(cat "$T/s2")" = "$want" ]; then
  ok "two passes at the same time"
else bad "two passes at the same time"; fi
all_open "after two passes"
pass
few "pass after two at once" 60

[ "$fail" = 0 ] && echo "PASS test-autoland-index" || echo "FAIL test-autoland-index"
exit "$fail"
