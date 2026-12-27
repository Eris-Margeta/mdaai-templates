# setup_paths.sh: sets the base folders and time zone, using the setup file when there is one.
# Shell programs such as bg load it.
# Without it, scripts can look for files in the wrong place on a different install.
setup_paths() {
  SETUP_HQ=/opt/mdaai/hq
  SETUP_WORK=/opt/mdaai/work
  SETUP_TZ=${TZ:-UTC}
  SETUP_FILE=
  local own link="" d vals
  own=$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd -P) || return 2
  [ -f "$own/.git" ] && link=$(sed -n 's|^gitdir: \(.*\)/\.git/worktrees/.*|\1|p' "$own/.git")
  for d in "$own" "$link" "$SETUP_HQ"; do
    [ -n "$d" ] || continue
    [ -e "$d/setup.toml" ] || [ -L "$d/setup.toml" ] || continue
    vals=$(python3 -I "$own/bin/lib/setup_paths.py" sh) || return 2
    eval "$vals"
    return 0
  done
}
