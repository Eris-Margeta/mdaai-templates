#!/bin/bash
# install.sh: switches on the timer that starts the main session again when it is gone.
# Run by hand; mdaai-setup apply units does the same from setup.toml.
# Without it, a crash leaves the setup without its main session.
set -e
d=$HOME/.config/systemd/user
mkdir -p "$d"
for x in service timer; do cp "$(dirname "$0")/mdaai-main.$x" "$d/"; done
systemctl --user daemon-reload && systemctl --user enable --now mdaai-main.timer
systemctl --user list-timers mdaai-main.timer --no-pager | head -2
