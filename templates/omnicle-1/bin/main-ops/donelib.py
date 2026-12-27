#!/usr/bin/env python3
# donelib.py: reads the list of finished topics and finds text that brings one of them up again.
# Used by state-now.py, entry-doc, claude-worker.sh and cutgate.py.
# Without it, work that is already done can be picked up and done a second time.
import os, re, sys
from pathlib import Path

PATH = Path(os.environ.get("DONE_FILE", "/opt/mdaai/hq/state/main/DONE.md"))


def entries(path=None):
    out = []
    try:
        text = Path(path or PATH).read_text()
    except OSError:
        return out
    for line in text.splitlines():
        if not line.startswith("- "):
            continue
        parts = [p.strip() for p in line[2:].split("|")]
        if len(parts) < 3 or not parts[1]:
            continue
        pats = [
            re.compile(r"(?<![a-z])" + re.escape(k.strip().lower()) + r"(?![a-z])")
            for k in parts[2].split(",")
            if k.strip()
        ]
        out.append((parts[1], pats))
    return out


def match(text, ents=None):
    low = text.lower()
    for key, pats in entries() if ents is None else ents:
        if any(p.search(low) for p in pats):
            return key
    return None


def keys_line():
    ks = [k for k, _ in entries()]
    return "DONE (never mention): " + ", ".join(ks) if ks else ""


def filter_lines(lines):
    ents = entries()
    return [l for l in lines if not match(l, ents)]


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "keys":
        print(keys_line())
    elif cmd == "match":
        k = match(" ".join(sys.argv[2:]))
        if k:
            print(k)
        sys.exit(0 if k else 1)
    elif cmd == "filter":
        sys.stdout.write("".join(filter_lines(sys.stdin.read().splitlines(True))))
    else:
        sys.exit("usage: donelib.py keys|match <text>|filter")
