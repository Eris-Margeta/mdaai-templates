#!/bin/bash
# test-extlane-bwrap-screens.sh
D=$(cd "$(dirname "$0")/../.." && pwd)
B=$D/bin/main-ops/extlane-bwrap.sh
[ -f "$B" ] || {
  echo "SKIP the sandbox of the second model lane (${B##*/}) is not part of this version"
  exit 77
}
n=0 f=0
ok() {
  n=$((n + 1))
  echo "ok $1"
}
bad() {
  n=$((n + 1))
  f=$((f + 1))
  echo "FAIL $1"
}
command -v bwrap >/dev/null || {
  echo "FAIL bwrap missing"; exit 1
}
BASE_TMP=${TMPDIR:-/opt/mdaai/work/tmp}
mkdir -p "$BASE_TMP"
T=$(mktemp -d "$BASE_TMP/shotfix2.XXXXXX")
trap 'rm -rf "$T"' EXIT
export WORKER_TMP_ROOT=$T/rt WORKER_ART_ROOT=$T/ra EXTLANE_BWRAP_OUT_ROOT=$T/ro EXTLANE_BWRAP_WORKERS=$T/wk EXTLANE_BWRAP_SCREENS_ROOT=$T/rs
mkdir -p "$T/wk" "$T/wt" "$T/rs/OTHER"
for s in AF1 ACI2 R3; do
  c=CARD$s
  : >"$T/wk/$c.brief.md"
  "$B" "$T/wt" "$c-$s" -- sh -c "echo p >$T/rs/$c/p" >/dev/null 2>&1
  [ -f "$T/rs/$c/p" ] && ok "-$s writes into the parent's missing folder" || bad "-$s parent folder not writable"
  "$B" "$T/wt" "$c-$s" -- sh -c "echo z >$T/rs/OTHER/z" >/dev/null 2>&1
  [ ! -e "$T/rs/OTHER/z" ] && ok "-$s refused in a foreign card's folder" || bad "-$s foreign folder writable"
done
: >"$T/wk/CARDX.brief.md"
EXTLANE_BWRAP_PRINT=1 "$B" "$T/wt" CARDX-S1 -- true >/dev/null
[ ! -e "$T/rs/CARDX" ] && ok "other suffix creates no parent folder" || bad "other suffix created parent folder"
EXTLANE_BWRAP_PRINT=1 "$B" "$T/wt" NOBRIEF-AF1 -- true >/dev/null
[ ! -e "$T/rs/NOBRIEF" ] && ok "no parent brief creates no parent folder" || bad "folder created without brief"
p=$(EXTLANE_BWRAP_PRINT=1 "$B" "$T/wt" CARDAF1-AF1 -- true)
got=$(grep -o -- "--bind $T/rs/[^ ]*" <<<"$p" | awk '{print $2}' | sort | tr '\n' ' ')
[ "$got" = "$T/rs/CARDAF1 $T/rs/CARDAF1-AF1 " ] && ok "exactly own + parent picture folders opened" || bad "binds: $got"
echo "tests $((n - f))/$n"
[ $f -eq 0 ]
