# mdaai-path.sh: sets the search path for programs and checks that the core tools are there.
# Loaded by main-handover.sh, so a missing tool stops it early with a clear message.
MDAAI_PATH="$HOME/.cargo/bin:/opt/swift/usr/bin:$HOME/.local/bin:/opt/homebrew/bin:$HOME/go/bin:/usr/local/go/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
export PATH="$MDAAI_PATH"
export EXTLANE_CLI_DISABLE_AUTO_UPDATE=true
mdaai_path_check() {
  local t rc=0
  for t in git node python3 tmux claude; do command -v "$t" >/dev/null 2>&1 || {
    echo "MISSING $t"
    rc=1
  }; done
  return $rc
}
