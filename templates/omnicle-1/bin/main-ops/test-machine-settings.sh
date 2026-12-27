#!/usr/bin/env bash
# test-machine-settings.sh
set -u

HERE=$(cd "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
TOOL="$HERE/machine-settings"
RULES_DIR="$REPO/state/rules/machine-settings"

T=$(mktemp -d "${TMPDIR:-/tmp}/machine-settings-test.XXXXXX") || exit 1
trap 'rm -rf "$T"' EXIT

pass=0
fail=0

ok() {
  pass=$((pass + 1))
  echo "ok   $1"
}

bad() {
  fail=$((fail + 1))
  echo "FAIL $1: $2"
}

chk_eq() {
  local name=$1 want=$2 got=$3
  if [ "$want" = "$got" ]; then
    ok "$name"
  else
    bad "$name" "want=[$want] got=[$got]"
  fi
}

chk_has() {
  local name=$1 needle=$2 hay=$3
  if printf '%s\n' "$hay" | grep -Fq -- "$needle"; then
    ok "$name"
  else
    bad "$name" "missing [$needle] in [$hay]"
  fi
}

chk_not_has() {
  local name=$1 needle=$2 hay=$3
  if printf '%s\n' "$hay" | grep -Fq -- "$needle"; then
    bad "$name" "unexpected [$needle] in [$hay]"
  else
    ok "$name"
  fi
}

count_lines() {
  if [ -z "$1" ]; then
    echo 0
  else
    printf '%s\n' "$1" | wc -l | tr -d '[:space:]'
  fi
}

mkdir -p "$T/hq/bin/main-ops" "$T/hq/state/rules" && cp -r "$TOOL" "$HERE/lib" "$T/hq/bin/main-ops/" && cp -r "$RULES_DIR" "$T/hq/state/rules/"
RULES_DIR=$T/hq/state/rules/machine-settings TOOL=$T/hq/bin/main-ops/machine-settings
sed -i 's/^# machines: .*/# machines: machine:host-main/' "$RULES_DIR/write-queue.conf"
if [ -x "$TOOL" ]; then ok "tool executable"; else bad "tool executable" "missing or not executable: $TOOL"; fi
if [ -f "$RULES_DIR/README.md" ]; then ok "rules README exists"; else bad "rules README exists" "missing $RULES_DIR/README.md"; fi
if [ -f "$RULES_DIR/write-queue.conf" ]; then ok "write-queue.conf exists"; else bad "write-queue.conf exists" "missing $RULES_DIR/write-queue.conf"; fi

if [ ! -x "$TOOL" ]; then
  echo "SUMMARY pass=$pass fail=$fail"
  exit 1
fi

out=$("$TOOL" --help 2>&1)
rc=$?
chk_eq "--help rc=0" "0" "$rc"
chk_has "--help prints usage" "compare" "$out"

out=$("$TOOL" -h 2>&1)
rc=$?
chk_eq "-h rc=0" "0" "$rc"
chk_has "-h prints usage" "compare" "$out"

out=$("$TOOL" compare --help 2>&1)
rc=$?
chk_eq "compare --help rc=0" "0" "$rc"
chk_has "compare --help mentions --root" "--root" "$out"

out=$("$TOOL" --no-such-option-x 2>&1)
rc=$?
chk_eq "unknown option rc=2" "2" "$rc"

out=$("$TOOL" bogus-word 2>&1)
rc=$?
chk_eq "unknown subcommand rc=2" "2" "$rc"

mkdir -p "$T/match/etc/sysctl.d"
printf 'dev-host-main\n' >"$T/match/etc/hostname"
cat >"$T/match/etc/sysctl.d/92-mdaai-write-queue.conf" <<'EOF'
# example write-queue limits for host-main.
vm.dirty_background_bytes = 268435456
vm.dirty_bytes = 2147483648
EOF
printf 'README text\n' >"$T/match/etc/sysctl.d/README.sysctl"

out=$("$TOOL" compare --root "$T/match" 2>"$T/match.err")
rc=$?
err=$(cat "$T/match.err")
chk_eq "match rc=0" "0" "$rc"
chk_eq "match stdout silent" "" "$out"
chk_eq "match stderr silent" "" "$err"

out=$("$TOOL" compare --root "$T/match" extra-unknown-word 2>&1)
rc=$?
chk_eq "unknown extra word rc=2" "2" "$rc"

mkdir -p "$T/changed/etc/sysctl.d"
printf 'dev-host-main\n' >"$T/changed/etc/hostname"
cat >"$T/changed/etc/sysctl.d/92-mdaai-write-queue.conf" <<'EOF'
vm.dirty_background_bytes = 268435456
vm.dirty_bytes = 1073741824
EOF
before_hash=$(sha256sum "$T/changed/etc/sysctl.d/92-mdaai-write-queue.conf")

out=$("$TOOL" compare --root "$T/changed" 2>"$T/changed.err")
rc=$?
err=$(cat "$T/changed.err")
chk_eq "changed rc=1" "1" "$rc"
chk_eq "changed stderr silent" "" "$err"
chk_eq "changed one line" "1" "$(count_lines "$out")"
chk_has "changed names target" "/etc/sysctl.d/92-mdaai-write-queue.conf" "$out"
chk_has "changed has repo value" "2147483648" "$out"
chk_has "changed has machine value" "1073741824" "$out"
after_hash=$(sha256sum "$T/changed/etc/sysctl.d/92-mdaai-write-queue.conf")
chk_eq "compare never writes changed file" "$before_hash" "$after_hash"

mkdir -p "$T/missing/etc/sysctl.d"
printf 'dev-host-main\n' >"$T/missing/etc/hostname"
out=$("$TOOL" compare --root "$T/missing" 2>"$T/missing.err")
rc=$?
chk_eq "missing rc=1" "1" "$rc"
chk_eq "missing one line" "1" "$(count_lines "$out")"
chk_has "missing names target" "/etc/sysctl.d/92-mdaai-write-queue.conf" "$out"
if [ ! -e "$T/missing/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "compare never creates missing file"
else
  bad "compare never creates missing file" "file was created"
fi

mkdir -p "$T/unknown/etc/sysctl.d"
printf 'dev-host-main\n' >"$T/unknown/etc/hostname"
cp "$T/match/etc/sysctl.d/92-mdaai-write-queue.conf" "$T/unknown/etc/sysctl.d/92-mdaai-write-queue.conf"
printf 'vm.swappiness = 10\n' >"$T/unknown/etc/sysctl.d/99-hand-made.conf"

out=$("$TOOL" compare --root "$T/unknown" 2>"$T/unknown.err")
rc=$?
chk_eq "unknown rc=1" "1" "$rc"
chk_eq "unknown one line" "1" "$(count_lines "$out")"
chk_has "unknown names extra file" "/etc/sysctl.d/99-hand-made.conf" "$out"

out=$("$TOOL" compare --root "$T/missing" --apply 2>&1)
rc=$?
chk_eq "--apply without machine rc=2" "2" "$rc"
chk_has "--apply refusal mentions machine" "machine" "$out"
if [ ! -e "$T/missing/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "--apply without machine wrote nothing"
else
  bad "--apply without machine wrote nothing" "file was created"
fi

out=$("$TOOL" compare --root "$T/missing" --apply --machine "" 2>&1)
rc=$?
chk_eq "--apply empty machine rc=2" "2" "$rc"
if [ ! -e "$T/missing/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "--apply empty machine wrote nothing"
else
  bad "--apply empty machine wrote nothing" "file was created"
fi

mkdir -p "$T/apply/etc/sysctl.d"
printf 'dev-host-main\n' >"$T/apply/etc/hostname"
out=$("$TOOL" compare --root "$T/apply" --apply --machine host-main 2>"$T/apply.err")
rc=$?
chk_eq "--apply with machine rc=0" "0" "$rc"
if [ -f "$T/apply/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "--apply created file"
else
  bad "--apply created file" "missing target"
fi
out2=$("$TOOL" compare --root "$T/apply" --machine host-main 2>&1)
rc2=$?
chk_eq "re-compare after --apply rc=0" "0" "$rc2"
chk_eq "re-compare after --apply silent" "" "$out2"

out=$("$TOOL" compare --root "$T/missing" --app --mach host-main 2>&1)
rc=$?
chk_eq "shortened options --app --mach rc=2" "2" "$rc"
if [ ! -e "$T/missing/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "shortened options wrote nothing"
else
  bad "shortened options wrote nothing" "file was created"
fi

mkdir -p "$T/host-c/etc/sysctl.d"
printf 'dev-host-c\n' >"$T/host-c/etc/hostname"
out=$("$TOOL" compare --root "$T/host-c" --machine host-c 2>"$T/h3.err")
rc=$?
err=$(cat "$T/h3.err")
chk_eq "write-queue host-c compare rc=0" "0" "$rc"
chk_eq "write-queue host-c compare silent" "" "$out"
chk_eq "write-queue host-c compare stderr empty" "" "$err"

out=$("$TOOL" compare --root "$T/host-c" --apply --machine host-c 2>"$T/h3-apply.err")
rc=$?
err=$(cat "$T/h3-apply.err")
chk_eq "write-queue host-c --apply rc=0" "0" "$rc"
chk_eq "write-queue host-c --apply silent" "" "$out"
chk_eq "write-queue host-c --apply stderr empty" "" "$err"
if [ ! -e "$T/host-c/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "write-queue host-c --apply wrote nothing"
else
  bad "write-queue host-c --apply wrote nothing" "file was created on host-c"
fi

mkdir -p "$T/wrong-host/etc/sysctl.d" "$T/rules-h3"
printf 'dev-host-main\n' >"$T/wrong-host/etc/hostname"
cat >"$T/rules-h3/h3-only.conf" <<'EOF'
# target: /etc/sysctl.d/96-h3-only.conf
# machines: machine:host-c
# cause: test rule for host-c only
# way-back: remove /etc/sysctl.d/96-h3-only.conf
vm.swappiness = 5
EOF

out=$("$TOOL" compare --root "$T/wrong-host" --rules "$T/rules-h3" --apply --machine host-c 2>&1)
rc=$?
chk_eq "--apply mismatched hostname rc=2" "2" "$rc"
chk_has "--apply mismatched hostname refused" "REFUSED" "$out"
if [ ! -e "$T/wrong-host/etc/sysctl.d/96-h3-only.conf" ]; then
  ok "--apply mismatched hostname wrote nothing"
else
  bad "--apply mismatched hostname wrote nothing" "file was written on wrong host"
fi

out=$("$TOOL" compare --root "$T/wrong-host" --apply --machine host-c 2>&1)
rc=$?
chk_eq "--apply mismatched hostname default rules rc=2" "2" "$rc"
if [ ! -e "$T/wrong-host/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "--apply mismatched hostname default rules wrote nothing"
else
  bad "--apply mismatched hostname default rules wrote nothing" "file was written on wrong host"
fi

mkdir -p "$T/exact-host/etc/sysctl.d"
printf 'host-main\n' >"$T/exact-host/etc/hostname"
out=$("$TOOL" compare --root "$T/exact-host" --apply --machine host-main 2>"$T/exact.err")
rc=$?
chk_eq "--apply exact hostname rc=0" "0" "$rc"
if [ -f "$T/exact-host/etc/sysctl.d/92-mdaai-write-queue.conf" ]; then
  ok "--apply exact hostname created file"
else
  bad "--apply exact hostname created file" "missing target"
fi

mkdir -p "$T/rules-fact" "$T/no-docker/etc/sysctl.d" "$T/has-docker/etc/sysctl.d" "$T/has-docker/etc/docker"
cat >"$T/rules-fact/docker-net.conf" <<'EOF'
# target: /etc/sysctl.d/95-docker-test.conf
# machines: runs Docker
# cause: container bridge needs forwarding
# way-back: remove /etc/sysctl.d/95-docker-test.conf
net.ipv4.ip_forward = 1
EOF

out=$("$TOOL" compare --root "$T/no-docker" --rules "$T/rules-fact" 2>&1)
rc=$?
chk_eq "runs Docker skipped without docker rc=0" "0" "$rc"
chk_eq "runs Docker skipped without docker silent" "" "$out"

out=$("$TOOL" compare --root "$T/has-docker" --rules "$T/rules-fact" 2>&1)
rc=$?
chk_eq "runs Docker applies with docker rc=1" "1" "$rc"
chk_eq "runs Docker missing is one line" "1" "$(count_lines "$out")"
chk_has "runs Docker names target" "/etc/sysctl.d/95-docker-test.conf" "$out"

mkdir -p "$T/rules-bad"
cat >"$T/rules-bad/broken.conf" <<'EOF'
# target: /etc/sysctl.d/99-broken.conf
# machines: all
# cause: missing way-back
vm.swappiness = 10
EOF
out=$("$TOOL" compare --root "$T/match" --rules "$T/rules-bad" 2>&1)
rc=$?
chk_eq "broken rule header rc=2" "2" "$rc"

if [ -r /etc/sysctl.d/92-mdaai-write-queue.conf ]; then
  out=$("$TOOL" compare --root / 2>"$T/real.err")
  rc=$?
  err=$(cat "$T/real.err")
  chk_eq "real host-main compare stderr empty" "" "$err"
  chk_not_has "real host-main write-queue matches" "92-mdaai-write-queue.conf" "$out"
fi

echo "SUMMARY pass=$pass fail=$fail"
[ "$fail" -eq 0 ]
