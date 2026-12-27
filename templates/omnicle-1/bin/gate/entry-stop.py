#!/usr/bin/env python3
# entry-stop.py: asks for a fresh handover entry document when the state files have changed.
# Runs as a hook of the main AI session when it stops.
# Without it, the next session can start from notes that are out of date.
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(os.environ.get("MDAAI_ROOT") or Path(__file__).resolve().parents[2])
INPUTS = (
    "state/main/NOW",
    "state/main/QUEUE.md",
    "state/main/version",
    "state/owner/PROMISES.md",
    "state/owner/WAITING.md",
    "state/owner/CORRECTIONS.md",
    "private/orders/INDEX.md",
    "private/chat",
    "state/inbox/cursor",
    "state/rules/MODE",
    "state/cards/LEDGER.tsv",
    "private/main/handover-notes.md",
)
MIN_AGE = 20


def main():
    try:
        sys.stdin.read()
    except OSError:
        pass
    if (
        os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli"
        or os.environ.get("MDAAI_ROLE") == "helper"
    ):
        return 0
    try:
        entry = (ROOT / "private/main/ENTRY.md").stat().st_mtime
    except OSError:
        entry = 0
    if time.time() - entry < MIN_AGE:
        return 0
    newest = 0.0
    today = datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC")).strftime(
        "%Y%m%d"
    )
    for rel in INPUTS + (f"private/chat/{today}.md",):
        try:
            newest = max(newest, (ROOT / rel).stat().st_mtime)
        except OSError:
            continue
    if newest <= entry:
        return 0
    cmd = os.environ.get(
        "ENTRY_STOP_CMD", "systemctl --user start --no-block mdaai-entry-doc.service"
    ).split()
    try:
        subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=3,
        )
    except (OSError, subprocess.SubprocessError):
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
