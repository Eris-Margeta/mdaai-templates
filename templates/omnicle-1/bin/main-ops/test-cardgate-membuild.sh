#!/bin/bash
# test-cardgate-membuild.sh
set -uo pipefail
B=$(cd "$(dirname "$0")" && pwd)
CG=${CARDGATE_PY:-$B/cardgate.py}
[ -x ~/.cargo/bin/cargo ] || {
  echo "SKIP needs Rust (~/.cargo/bin/cargo) with the package cfg-if already fetched: it builds real crates without a network"
  exit 77
}
[ "$(df -Pk /dev/shm 2>/dev/null | awk 'NR==2{print int($4/1048576)}')" -ge 9 ] 2>/dev/null &&
  ! findmnt -no OPTIONS /dev/shm | grep -qw noexec || {
  echo "SKIP needs the memory folder /dev/shm with 9 GB free and without noexec: it tests builds in memory"
  exit 77
}
[ "$(stat -f -c %T /var/tmp)" != tmpfs ] || {
  echo "SKIP /var/tmp lies in memory on this machine: this test needs it on a disk"
  exit 77
}
T=$(mktemp -d /var/tmp/cgmem.XXXX)
M=$(mktemp -d /dev/shm/cgmem.XXXX)
trap 'rm -rf "$T" "$M"' EXIT
export CARDGATE_ROOT=$T/state CARDGATE_REJECTS=$T/rej TMPDIR=$T/tmp TREECACHE_ROOT=$T/tc
export SCRATCH_DIR_ROOT=$M/scratch SCRATCH_DIR_DISK=$T/tmp CARDGATE_SEED_ROOT=$M/seed CARDGATE_OWNCHECK_LINKS=$T/links
export CGMEM_WHERE=$T/where CARDGATE_CTARGET=$T/ctarget- CARDGATE_OWNCHECK_SETUP=$T/none CARGO_NET_OFFLINE=true
unset CARGO_TARGET_DIR CARDGATE_CARGO SCRATCH_DIR_OFF
mkdir -p "$T/state" "$T/tmp"
: >"$T/links"
meminfo() { printf 'MemTotal: 99000000 kB\nMemAvailable: %d kB\n' $(($1 * 1048576)) >"$T/meminfo"; }
meminfo 80
export SCRATCH_DIR_MEMINFO=$T/meminfo
P=0 F=0
ok() { if [ "$1" = "$2" ]; then
  P=$((P + 1))
  echo "ok   $3"
else
  F=$((F + 1))
  echo "FAIL $3 (got $1 want $2)"
  tail -25 "$T/log" 2>/dev/null | cut -c1-200
fi; }
has() {
  grep -qE "$1" "$T/log"
  ok $? "${3:-0}" "$2"
}
g() { git -C "$@" >/dev/null 2>&1; }
repo() {
  R=$T/$1
  mkdir -p "$R/crates/a/src" "$R/crates/b/src" "$R/crates/a/tests"
  printf '[workspace]\nresolver = "2"\nmembers = ["crates/*"]\n' >"$R/Cargo.toml"
  printf '[package]\nname = "a"\nversion = "0.1.0"\nedition = "2021"\n[dependencies]\nb = { path = "../b" }\ncfg-if = "1"\n' >"$R/crates/a/Cargo.toml"
  printf '[package]\nname = "b"\nversion = "0.1.0"\nedition = "2021"\n' >"$R/crates/b/Cargo.toml"
  echo 'pub fn two() -> u32 { 2 }' >"$R/crates/b/src/lib.rs"
  cat >"$R/crates/a/src/lib.rs" <<'R'
cfg_if::cfg_if! { if #[cfg(unix)] { pub fn four() -> u32 { b::two() * 2 } } else { pub fn four() -> u32 { 4 } } }
#[test]
fn it_is_four() { assert_eq!(four(), 4); }
#[test]
fn crash_leaves_it_whole() { let _ = std::env::temp_dir(); }
R
  cat >"$R/crates/a/tests/place.rs" <<'R'
#[test]
fn writes_somewhere() { std::fs::write(std::env::var("CGMEM_WHERE").unwrap(), std::env::temp_dir().display().to_string()).unwrap(); }
R
  printf 'target/\n' >"$R/.gitignore"
  g "$R" init -q -b main
  (cd "$R" && ~/.cargo/bin/cargo generate-lockfile --offline >/dev/null 2>&1)
  g "$R" add -A && g "$R" commit -qm base
}
gate() {
  local v=$1 e=$2 f=$3
  shift 3
  sed -i "$e" "$R/$f"
  git -C "$R" diff >"$T/card.diff"
  g "$R" checkout -q -- .
  : >"$T/log"
  python3 -I "$CG" "$v" --repo "$R" --base "${BASE:-HEAD}" --diff "$T/card.diff" --log "$T/log" "$@" C1 >"$T/out" 2>&1
  rc=$?
}
A=crates/a/src/lib.rs
LIBB=crates/b/src/lib.rs

repo sample-runtime
SEED=$M/seed/sample-runtime
gate owncheck '$a // one' $A
ok $rc 0 "first run is green"
has "\\($M/scratch/cardgate\.[^ ]*/wt\\)" "the Samplert's tree lies in memory"
ok "$(grep -c "^$M/scratch/" "$CGMEM_WHERE")" 1 "its tests write into memory"
has "BUILD FOLDER full build: no folder of a green run" "nothing kept yet: full build"
has "BUILD FOLDER kept for the next run" "the folder of the green run is kept"
ok "$(find "$SEED/target" | grep -cE '/(lib)?[ab]-[0-9a-f]+|/(a|b)/')" 0 "no crate of the tree is in it"
ok "$(grep -c cfg "$SEED/seed.json")" 1 "the registry package is in it"
ok "$(ls "$M/scratch" | wc -l)" 0 "the gate's own folders are gone"

gate owncheck '$a // two' $A
ok $rc 0 "second run is green"
has "BUILD FOLDER from green run" "it starts from the kept folder"
has "(Compiling|Checking) cfg-if" "the registry package is not built again" 1
has "test result: ok. 2 passed" "same tests run"

gate owncheck 's/{ 2 }/{ 3 }/' $LIBB
gate owncheck 's/four(), 4/four(), 5/' $A
ok $rc 6 "fault in a crate after a green run is found"
has "BUILD FOLDER from green run" "although it started from the kept folder"
has "BUILD FOLDER kept" "a red run keeps nothing" 1

ok "$(ls -d "$SEED/target" | wc -l)" 1 "the folder of the last green run is still there"

echo x >>"$(find "$SEED/target" -name '*.rlib' | head -1)"
gate owncheck '$a // three' $A
ok $rc 0 "damaged folder: green by a full build"
has "full build: the folder is damaged" "damaged folder is thrown away"
has "(Compiling|Checking) cfg-if" "and everything is built"
rm "$(find "$SEED/target" -name '*.rlib' | head -1)"
gate owncheck 's/four(), 4/four(), 6/' $A
ok $rc 6 "a missing file in the folder never makes a red tree green"
has "full build: the folder is damaged" "a missing file is damage"

gate owncheck '$a // four' $A
sed -i 's/"toolchain": "./"toolchain": "z/' "$SEED/seed.json"
gate owncheck '$a // five' $A
ok $rc 0 "other toolchain: green"
has "full build: the folder is of another toolchain" "other toolchain: new folder"
RUSTFLAGS="--cfg other" gate owncheck '$a // six' $A
has "of another toolchain" "other compiler flags: new folder"
ok "$(ls -d "$M"/seed/*/ | wc -l)" 1 "one folder per repository"
CARDGATE_SEED_MAX_MB=1 gate owncheck '$a // seven' $A
ok $rc 0 "over the size limit: still green"
has "not kept: .*limit 1 MB|kept for the next run: [0-9]+ files, [01] MB" "the size limit holds"

BASE=$(git -C "$R" rev-parse HEAD)
g "$R" commit -q --allow-empty -m "tip moved, same tree"
gate gate '$a // eight' $A --cmd "echo THECMD"
ok $rc 0 "gate on an equal merged tree is green"
ok "$(grep -c '^THECMD' "$T/log")" 1 "the TEST line ran once"
ok "$(grep -c 'cargo test ' "$T/log")" 1 "the crate was tested once"
has "REUSED CHECKS tree=[0-9a-f]{40}: identical to the tree of run C1" "the log names the run"
sed -i 's/{ 2 }/{ 1 + 1 }/' "$R/$LIBB" && g "$R" commit -qam "tip moved, other tree"
gate gate '$a // nine' $A
ok $rc 0 "gate on another merged tree is green"
ok "$(grep -c 'cargo test ' "$T/log")" 2 "another merged tree is checked again"
sed -i 's/{ 1 + 1 }/{ 1 + 2 }/' "$R/$LIBB" && g "$R" commit -qam "tip moved, broken"
gate gate '$a // ten' $A
ok $rc 7 "a merged tree that is red is refused after a green base"
gate gate '$a // ten' $A
ok $rc 7 "and a second time"
BASE=

repo sample-runtime2
gate owncheck '$a // one' $A
ok "$(ls -d "$M"/seed/*/ | wc -l)" 2 "a second repository has its own folder"
meminfo 20
gate owncheck '$a // two' $A
ok $rc 0 "memory below the limit: green"
has "\\($T/tmp/cardgate-[^ ]*/wt\\)" "on the disk"
has "$M/" "nothing in memory" 1
ok "$(ls -d "$M"/seed/*/ 2>/dev/null | wc -l)" 0 "memory short: the kept folders are gone"
meminfo 80

repo examplelib
gate owncheck '$a // one' $A
ok $rc 0 "Examplelib is green"
has "\\($T/tmp/cardgate-[^ ]*/wt\\)" "Examplelib's tree stays on the disk"
has "Running .*$M/scratch/cardgate-target\.[^/]*/target/" "Examplelib's build folder is in memory"
ok "$(grep -E '^test ' "$T/log" | grep -cE '\.\.\. ok$')" 3 "each of the three tests ran once"
gate owncheck 's/crash_leaves_it_whole() {/& panic!();/' $A
ok $rc 6 "a red test of durability is found"
gate owncheck 's/four(), 4/four(), 7/' $A
ok $rc 6 "a red other test is found"
has "TESTS IN MEMORY: no verdict" "red in memory is decided on the disk"
NOSHM='assert!(!std::env::temp_dir().starts_with("\/dev\/shm"));'
sed -i "s/let _ = std::env::temp_dir();/$NOSHM/" "$R/$A" && g "$R" commit -qam "a test of durability that looks where it writes"
gate owncheck '$a // two' $A
ok $rc 0 "tests of durability write on the disk"
has "TESTS IN MEMORY: no verdict" "without a second whole run" 1
ok "$(grep -c "^$M/scratch/" "$CGMEM_WHERE")" 1 "the other tests write into memory"
sed -i "s/fn writes_somewhere() {/& $NOSHM/" "$R/crates/a/tests/place.rs" && g "$R" commit -qam "another test that needs the disk"
gate owncheck '$a // three' $A
ok $rc 0 "a test that only passes on the disk gets the disk"

if [ -z "${CARDGATE_PY:-}" ]; then
  python3 - "$B" "$T/mut" <<'PY'
import os, sys
b, out = sys.argv[1:]
src = open(b + "/cardgate.py").read()
for name, old, new in (
    ("toolchain", 'if m["toolchain"] != tid:', "if False:"),
    ("damage", '== [m["files"][n] for n in names]:', "is not None:"),
    ("tree", "run = _CHECKED.get((repo_key(a.repo), tree, step))", "run = next(iter(_CHECKED.values()), None)"),
    ("memory", "return kb / 2**20 - need_gb < float(", "return 0 > float("),
    ("disk", 'run(" -- " + " ".join(DISK_WORDS), {})', 'run(" -- " + " ".join(DISK_WORDS), {"TMPDIR": d})'),
):
    assert src.count(old) == 1, old
    d = "%s/%s" % (out, name)
    os.makedirs(d)
    for f in os.listdir(b):
        if f != "cardgate.py":
            os.symlink(b + "/" + f, d + "/" + f)
    open(d + "/cardgate.py", "w").write(src.replace(old, new))
PY
  for m in toolchain damage tree memory disk; do
    CARDGATE_PY=$T/mut/$m/cardgate.py bash "$0" >"$T/mut-$m.out" 2>&1 &
  done
  wait
  for m in toolchain damage tree memory disk; do
    ok "$(tail -1 "$T/mut-$m.out" | grep -c 'FAIL=[1-9]')" 1 "mutant $m is caught: $(grep -m1 '^FAIL ' "$T/mut-$m.out" | cut -c1-80)"
  done
fi
echo "PASS=$P FAIL=$F"
[ "$F" = 0 ]
