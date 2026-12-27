# env.sh: puts the guarded commands of this folder in front for the shells of the main session.
# Loaded by one line in the shell start file, which mdaai-setup apply shell writes.
# Without it, the main session can stop programs by a name pattern.
case ":$PATH:" in *:/opt/mdaai/hq/bin/shadow:*) ;; *) PATH=/opt/mdaai/hq/bin/shadow:$PATH ;; esac
kill() { /opt/mdaai/hq/bin/gate/safe-kill "$@"; }
export TZ=${TZ:-UTC}
