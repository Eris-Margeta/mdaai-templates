#!/bin/bash
# test-tree-guard.sh: tests the guard for the shared working tree. Run it by hand.
# It protects against two sessions changing the same files at the same time.
G=/opt/mdaai/hq/bin/gate/tree-guard.py
T=$(mktemp -d /opt/mdaai/work/tmp/treeguard-test.XXXX 2>/dev/null || mktemp -d)
export TREEGUARD_LOCKDIR=$T/locks
n=0
ok=0
chk() {
  n=$((n + 1))
  if [ "$2" = "$3" ]; then ok=$((ok + 1)); else echo "FAIL $1: want $2 got $3"; fi
}
run() {
  EXAMPLETOOL_CALLER=$1 python3 -I $G <<<"$2" 2>/dev/null
  echo $?
}
E() { echo "{\"tool_name\":\"Edit\",\"tool_input\":{\"file_path\":\"$1\"}}"; }
B() { echo "{\"tool_name\":\"Bash\",\"cwd\":\"/opt/mdaai/hq\",\"tool_input\":{\"command\":\"$1\"}}"; }
F=/opt/mdaai/hq/bin/gate/ctx-gate.py
chk first-ok 0 "$(run WA "$(E $F)")"
chk second-refused 2 "$(run WB "$(E $F)")"
chk same-holder-ok 0 "$(run WA "$(E $F)")"
chk other-file-ok 0 "$(run WB "$(E /opt/mdaai/hq/bin/gate/ctx-meter)")"
chk exempt-inbox 0 "$(run WB "$(E /opt/mdaai/hq/state/inbox/inbox.tsv)")"
chk exempt-wt 0 "$(run WB "$(E /opt/mdaai/hq/.wt-X/a.py)")"
chk outside-tree 0 "$(run WB "$(E /tmp/zz)")"
chk bash-sed-refused 2 "$(run WB "$(B "sed -i s/a/b/ bin/gate/ctx-gate.py")")"
chk bash-redirect-refused 2 "$(run WB "$(B "echo x >> bin/gate/ctx-gate.py")")"
chk bash-mv-refused 2 "$(run WB "$(B "mv /tmp/x bin/gate/ctx-gate.py")")"
chk bash-untracked-ok 0 "$(run WB "$(B "echo x > bin/gate/brand-new-untracked")")"
chk bash-readonly-ok 0 "$(run WB "$(B "cat bin/gate/ctx-gate.py")")"
chk release 0 "$(run WA '{"hook_event_name":"Stop"}')"
chk after-release-ok 0 "$(run WB "$(E $F)")"
for f in $T/locks/tree-*.json; do python3 -I -c "import json,sys;f=sys.argv[1];d=json.load(open(f));d['ts']-=700;json.dump(d,open(f,'w'))" $f; done
chk ttl-expired-ok 0 "$(run WA "$(E $F)")"
rm -rf $T
echo "tests=$ok/$n"
[ $ok = $n ]
