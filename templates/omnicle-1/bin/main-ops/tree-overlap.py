#!/usr/bin/env python3
# tree-overlap.py: warns when a new worker's brief names files that a running worker is also changing.
# Called by claude-worker.sh when it starts a worker.
# Without it, two workers can edit the same file and get in each other's way.
import os, re, subprocess, sys

W = "/opt/mdaai/hq/state/workers"
TOK = re.compile(r"(?<![\w/.-])((?:bin|state|docs|\.claude|ops|private)/[\w./-]*\w)")
EXEMPT = ("state/inbox", "state/out", "state/workers", "state/main", "state/locks")

ABS = re.compile(r"/opt/mdaai/hq/((?:bin|state|docs|\.claude|ops|private)/[\w./-]*\w)")
ROOT = "/opt/mdaai/hq"


def paths(txt, rel=True):
    s = set()
    for ln in txt.splitlines():
        if re.search(r"CHANGE|^\s*DO\b|FILES|EDIT", ln):
            f = set(ABS.findall(ln))
            if rel:
                f |= set(TOK.findall(re.sub(r"/opt/mdaai/hq/", " ", ln)))
            s |= {m for m in f if not m.startswith(EXEMPT)}
    return s


def main():
    me, brief = sys.argv[1], sys.argv[2]
    mycwd = sys.argv[3] if len(sys.argv) > 3 else ROOT
    mine = paths(open(brief).read(), mycwd.rstrip("/") == ROOT)
    if not mine:
        return 0
    units = subprocess.run(
        [
            "systemctl",
            "--user",
            "list-units",
            "mdaai-w-*",
            "--state=active,activating",
            "--no-legend",
            "--plain",
        ],
        capture_output=True,
        text=True,
    ).stdout
    for ln in units.splitlines():
        m = re.match(r"mdaai-w-(\S+)\.service", ln)
        if not m or m.group(1) == me:
            continue
        try:
            rs = open(f"{W}/{m.group(1)}.run.sh").read()
            b = re.search(r'cat "([^"]+\.md)"; \[', rs)
            oc = re.search(r'^cd "([^"]+)"', rs, re.M)
            other = (
                paths(open(b.group(1)).read(), bool(oc) and oc.group(1).rstrip("/") == ROOT)
                if b
                else set()
            )
        except Exception:
            continue
        ov = sorted(mine & other)
        if ov:
            print(
                f"WARN TREEGUARD {me} overlaps running worker {m.group(1)} on: {' '.join(ov[:6])} (tree-guard hook will refuse the second writer)"
            )
    return 0


sys.exit(main())
