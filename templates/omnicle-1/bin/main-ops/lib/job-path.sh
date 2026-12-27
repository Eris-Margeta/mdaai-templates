# job-path.sh
job_path() {
  local p="" l
  while IFS= read -r l; do
    case $l in PATH=*) p=${l#PATH=} ;; esac
  done < <(XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)} timeout 10 systemctl --user show-environment 2>/dev/null)
  [ -n "$p" ] || p=$HOME/.local/bin:$HOME/.cargo/bin:$HOME/.bun/bin:/opt/homebrew/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
  printf '%s\n' "$p"
}
