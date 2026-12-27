#!/bin/bash
# test-inplace-guard.sh
set -u
ROOT=$(cd "$(dirname "$0")/../.." && pwd)
GUARD=${GUARD:-$ROOT/bin/gate/inplace-guard.py}
SWAP=$ROOT/bin/main-ops/swap-file
D=$(mktemp -d "${TMPDIR:-/tmp}/inplace.XXXXXX")
PIDS=()
trap 'for p in "${PIDS[@]}"; do kill "$p" 2>/dev/null; done; chmod -R u+w "$D"; rm -rf "$D"' EXIT
fails=0
ok() { echo "ok   $1"; }
bad() {
  echo "FAIL $1"
  fails=$((fails + 1))
}
is() { if [ "$2" = "$3" ]; then ok "$1"; else bad "$1 (got '$2', want '$3')"; fi; }
ino() { stat -c %i "$1"; }

mkscript() {
  printf '#!/bin/bash\n: > "$0.ready"; while [ ! -e "%s/go" ]; do sleep 0.02; done\necho OLD-END\n' "$D" >"$1"
  chmod 750 "$1"
}
start() {
  rm -f "$1.ready"
  bash "$1" >"$1.out" 2>&1 &
  LAST=$!
  PIDS+=("$LAST")
  for _ in $(seq 250); do
    [ -e "$1.ready" ] && return 0
    sleep 0.02
  done
  bad "script $1 did not start"
}
finish() {
  : >"$D/go"
  wait "$LAST"
  rm -f "$D/go"
}
newer() { printf '#!/bin/bash\n: a longer first line that shifts every offset of the old run ##########\n%s\necho NEW-END\n' "$(printf 'echo SHIFTED-LINE;%.0s' $(seq 12))"; }

mkscript "$D/victim.sh"
start "$D/victim.sh"
newer >"$D/victim.sh"
finish
if [ "$(cat "$D/victim.sh.out")" != OLD-END ]; then ok "red: an in-place overwrite breaks a running script"; else bad "red: overwrite did not break the run"; fi
mkscript "$D/victim.sh"
start "$D/victim.sh"
before=$(ino "$D/victim.sh")
newer >"$D/new.sh"
"$SWAP" "$D/new.sh" "$D/victim.sh"
rc=$?
finish
is "swap-file rc" "$rc" 0
is "swap-file: the running script ends as before" "$(cat "$D/victim.sh.out")" OLD-END
[ "$(ino "$D/victim.sh")" != "$before" ] && ok "swap-file: new inode" || bad "swap-file: same inode"
cmp -s "$D/new.sh" "$D/victim.sh" && ok "swap-file: new content" || bad "swap-file: content"
is "swap-file: keeps mode" "$(stat -c %a "$D/victim.sh")" 750

mkscript "$D/run.sh"
mkscript "$D/tool"
mkscript "$D/idle.sh"
printf 'x\n' >"$D/data.txt"
printf '#!/bin/bash\n' >"$D/src.sh"
mkdir "$D/sub" "$D/from"
cp "$D/src.sh" "$D/from/run.sh"
start "$D/run.sh"
R=$LAST
start "$D/tool"
T=$LAST
exec 9<"$D/data.txt"

hook() {
  ERR=$(python3 -c 'import json,sys; print(json.dumps({"tool_name":sys.argv[1],"tool_input":{sys.argv[2]:sys.argv[3]},"cwd":sys.argv[4]}))' \
    "$1" "$2" "$3" "${4:-$D}" | python3 -I -S "$GUARD" 2>&1 >/dev/null)
  RC=$?
}
deny() {
  hook Bash command "$1"
  if [ $RC = 2 ] && [[ $ERR == *WHY:INPLACE*swap-file* ]]; then ok "refused: $2"; else bad "not refused: $2 (rc=$RC)"; fi
}
pass() {
  hook Bash command "$1"
  is "allowed: $2" "$RC" 0
}

for t in Edit Write MultiEdit; do
  hook $t file_path "$D/run.sh"
  is "refused: $t" "$RC" 2
done
hook Edit file_path "$D/tool"
is "refused: Edit of a shell script without .sh" "$RC" 2
deny "echo x > $D/run.sh" ">"
deny "echo x >> run.sh" ">> relative"
deny "cat > $D/run.sh <<'EOF'
echo hi
EOF" "cat > heredoc"
deny "cat <<EOF >run.sh
x
EOF" "heredoc then >"
deny "echo x | tee run.sh" "tee"
deny "echo x | sudo tee -a $D/other $D/run.sh >/dev/null" "sudo tee -a"
deny "cp src.sh run.sh" "cp onto it"
deny "cp -f $D/from/run.sh $D/" "cp into its directory"
deny "cd sub && cp ../src.sh ../run.sh" "cd then cp"
deny "F=$D/run.sh; echo x > \"\$F\"" "path in a variable"
deny "true
echo x > tool" "second line, no .sh"
deny "bash -c 'echo x > run.sh'" "bash -c"
deny "htim wait-active --limit 1m -- tee run.sh" "behind htim"
deny "dd if=src.sh of=run.sh" "dd of="
deny "truncate -s 0 run.sh" "truncate"
deny "python3 -c 'open(\"run.sh\",\"w\").write(\"x\")'" "python -c open w"
deny "python3 - <<'EOF'
p = '$D/run.sh'
s = open(p).read()
open(p, 'w').write(s)
EOF" "python heredoc, path in a variable"
deny "python3 - <<'EOF'
from pathlib import Path
Path('run.sh').write_text('x')
EOF" "python write_text"
hook Bash command "cp src.sh run.sh"
[[ $ERR == *"swap-file $D/src.sh $D/run.sh"* ]] && ok "message gives the exact command" || bad "message: $ERR"

pass "bash run.sh > out.log 2>&1" "running it"
pass "cat run.sh; grep x run.sh >/dev/null" "reading it"
pass "cp run.sh copy.sh" "cp from it"
pass "echo x > idle.sh" "a script nobody runs"
pass "echo x > data.txt" "an open file that is no shell script"
pass "echo 'echo x > run.sh'" "quoted text"
pass "cat > note.md <<'EOF'
echo x > run.sh
EOF" "heredoc body of a note"
pass "python3 -c 'print(open(\"run.sh\").read())'" "python read"
pass "cp --remove-destination src.sh run.sh" "cp --remove-destination"

(cd "$D" && git init -q -b main repo && cd repo && git config user.name t && git config user.email t@t &&
  printf '#!/bin/bash\necho 1\n' >g.sh && git add g.sh && git commit -qm 1 && git checkout -qb two &&
  printf '#!/bin/bash\necho 2\n' >g.sh && git commit -qam 2 && git checkout -q main) || bad "git fixture"
newinode() {
  exec 8<"$2"
  local b
  b=$(ino "$2")
  hook Bash command "$3"
  is "allowed: $1" "$RC" 0
  (cd "$D" && eval "$3") >/dev/null 2>&1 || bad "$1 failed"
  [ "$(ino "$2")" != "$b" ] && ok "new inode: $1" || bad "same inode: $1"
  exec 8<&-
}
newinode "git checkout" "$D/repo/g.sh" "git -C repo checkout -q two"
git -C "$D/repo" checkout -q main
newinode "git merge" "$D/repo/g.sh" "git -C repo merge -q two"
newinode "sed -i" "$D/run.sh" "sed -i 's/OLD-END/OLD-END/' run.sh"
printf '#!/bin/bash\n' >"$D/m.sh"
newinode "mv" "$D/tool" "mv m.sh tool"
newinode "install" "$D/idle.sh" "install -m 750 src.sh idle.sh"
exec 8<"$D/idle.sh"
b=$(ino "$D/idle.sh")
cp "$D/src.sh" "$D/idle.sh"
is "control: cp keeps the inode" "$(ino "$D/idle.sh")" "$b"
exec 8<&-
kill "$R" "$T" 2>/dev/null
: >"$D/go"
wait "$R" "$T" 2>/dev/null
rm -f "$D/go"
exec 9<&-

out=$(echo 'not json' | python3 -I -S "$GUARD" 2>&1)
is "broken input: rc" "$?" 0
[[ $out == *WARNING* ]] && ok "broken input: warning" || bad "broken input: no warning"

mkscript "$D/slow.sh"
start "$D/slow.sh"
best=999999
printf '{"tool_name":"Bash","tool_input":{"command":"echo x > slow.sh"},"cwd":"%s"}' "$D" >"$D/in.json"
for _ in 1 2 3 4 5 6 7 8 9 10; do
  s=$(date +%s%N)
  python3 -I -S "$GUARD" <"$D/in.json" >/dev/null 2>&1
  e=$(date +%s%N)
  ms=$(((e - s) / 1000000))
  [ $ms -lt $best ] && best=$ms
done
finish
base=999999
for _ in 1 2 3 4 5 6 7 8 9 10; do
  s=$(date +%s%N)
  python3 -I -S -c pass
  e=$(date +%s%N)
  ms=$(((e - s) / 1000000))
  [ $ms -lt $base ] && base=$ms
done
best=$((best - base))
[ $best -lt 100 ] && ok "hook takes ${best} ms more than python itself" || bad "hook takes ${best} ms more than python itself"

printf '#!/bin/bash\necho keep\n' >"$D/keep.sh"
cp "$D/keep.sh" "$D/keep.orig"
mkdir "$D/k"
cp "$D/keep.sh" "$D/k/keep.sh"
intact() { if cmp -s "$2" "$D/keep.orig" && [ -z "$(find "$D" -name '.*.swap-*')" ]; then ok "intact: $1"; else bad "lost or leftover: $1"; fi; }
printf 'if then\n' >"$D/broken.sh"
"$SWAP" "$D/broken.sh" "$D/keep.sh" 2>/dev/null
is "bash -n refusal rc" "$?" 1
intact "syntax error" "$D/keep.sh"
"$SWAP" "$D/nope" "$D/keep.sh" 2>/dev/null
is "missing source rc" "$?" 1
intact "missing source" "$D/keep.sh"
head -c 200000 /dev/zero | tr '\0' '#' >"$D/big.sh"
(
  ulimit -f 8
  exec "$SWAP" "$D/big.sh" "$D/keep.sh"
) 2>/dev/null
is "write fails mid-way rc" "$?" 1
intact "write fails mid-way" "$D/keep.sh"
chmod 500 "$D/k"
"$SWAP" "$D/src.sh" "$D/k/keep.sh" 2>/dev/null
is "read-only dir rc" "$?" 1
chmod 700 "$D/k"
intact "read-only dir" "$D/k/keep.sh"
ln -s keep.sh "$D/link.sh"
"$SWAP" "$D/src.sh" "$D/link.sh"
[ -L "$D/link.sh" ] && cmp -s "$D/src.sh" "$D/keep.sh" && ok "symlink stays a symlink" || bad "symlink"

python3 - "$ROOT/.claude/settings.json" <<'PY' && ok "wired: .claude/settings.json" || bad "not wired: .claude/settings.json"
import json, sys
m = [h["matcher"].split("|") for h in json.load(open(sys.argv[1]))["hooks"]["PreToolUse"]
     if any("inplace-guard.py" in x["command"] for x in h["hooks"])]
sys.exit(not (m and {"Bash", "Edit", "Write"} <= set(m[0])))
PY
grep -q '^base\["hooks"\]\["PreToolUse"\]\.append.*"Bash|Edit|Write.*inplace-guard\.py' "$ROOT/bin/main-ops/claude-worker.sh" &&
  ok "wired: worker settings" || bad "not wired: worker settings"

if [ -z "${PLANTED:-}" ]; then
  sed 's/^        held = holders(path)$/        held = {}/' "$GUARD" >"$D/mutant.py"
  cmp -s "$GUARD" "$D/mutant.py" && bad "mutant not planted"
  if PLANTED=1 GUARD="$D/mutant.py" bash "$0" >"$D/mutant.log" 2>&1; then
    bad "planted fault stayed green"
  else ok "planted fault turns the test red ($(grep -c '^FAIL' "$D/mutant.log") FAIL lines)"; fi
fi
echo "inplace-guard: fails=$fails"
[ $fails = 0 ]
