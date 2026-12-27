#!/usr/bin/env python3
# running-script-guard.py: refuses an in-place edit of a script that is being executed right now.
# Runs as a hook of the AI session before every file edit or write.
# Without it, the running copy can read half-changed code and fail in strange ways.
import json, os, sys


def running_inodes():
    inodes = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            st = os.stat(f"/proc/{pid}/fd/255")
        except OSError:
            continue
        inodes.setdefault((st.st_dev, st.st_ino), []).append(pid)
    return inodes


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        return 0
    if data.get("tool_name") not in ("Edit", "Write", "MultiEdit"):
        return 0
    path = (data.get("tool_input") or {}).get("file_path") or ""
    try:
        st = os.stat(path)
    except OSError:
        return 0
    pids = running_inodes().get((st.st_dev, st.st_ino))
    if not pids:
        return 0
    print(
        f"RUNNING-SCRIPT-GUARD: {path} is being executed right now by pid(s) {','.join(pids[:6])}. "
        f"An in-place edit corrupts those runs. Do: cp {path} /tmp/x; edit /tmp/x; chmod --reference={path} /tmp/x; "
        f"mv /tmp/x {path}  (atomic, new inode; running processes keep the old bytes).",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
