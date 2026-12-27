# scratch.py: lists stale temporary work folders as candidates for cleanup.
# Loaded by the gc program as one of its plugins.
# Without it, leftover scratch folders can slowly fill up the disk.
import os
import re

from gc_plugins import Candidate

NAME = "scratch"
DEFAULTS = {
    "mode": "dry",
    "min_age_h": 24,
    "cap_g": 30,
    "max_g": 200,
    "norow_h": 72,
    "name_re": None,
    "roots": {
        "host-main": ["/opt/mdaai/work/tmp"],
        "host-b": ["/opt/mdaai/work/ci-local"],
        "host-c": ["/tmp"],
    },
    "machine": {
        "host-b": {"min_age_h": 8, "norow_h": 8, "name_re": r"^[^_].*\.[0-9]+$"},
        "host-c": {"min_age_h": 8, "norow_h": 8, "name_re": r"^ci-local-"},
    },
}


def plan(ctx):
    cands = []
    rx = re.compile(ctx.cfg["name_re"]) if ctx.cfg.get("name_re") else None
    for root in ctx.roots:
        try:
            names = sorted(os.listdir(root))
        except FileNotFoundError:
            ctx.keep("GONE", root, "vanished")
            continue
        except PermissionError as e:
            ctx.keep("PERM", root, "unreadable: %s" % (e.filename or root))
            continue
        for name in names:
            p = os.path.join(root, name)
            if rx and not rx.search(name):
                continue
            if os.path.islink(p):
                ctx.keep("SYMLINK", p)
                continue
            if not os.path.isdir(p):
                continue
            if "cache" in name.lower():
                ctx.keep("CACHE", p)
                continue
            cands.append(Candidate(p, reason="stale scratch"))
    return cands
