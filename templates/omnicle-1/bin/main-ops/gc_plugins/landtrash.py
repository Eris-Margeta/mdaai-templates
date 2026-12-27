# landtrash.py: tells the cleanup program which old leftover folders from landing may be removed.
# Loaded by gc as one of its plugins.
# Without it, those leftovers pile up and fill the disk.
import os

from gc_plugins import Candidate

NAME = "land-trash"
DEFAULTS = {
    "mode": "dry",
    "min_age_h": 6,
    "cap_g": 60,
    "max_g": 400,
    "roots": {"host-main": ["/opt/mdaai/work/worktrees/.land-trash"]},
    "machine": {"host-main": {"mode": "apply"}},
}


def plan(ctx):
    cands = []
    for root in ctx.roots:
        if not os.path.isdir(root) or os.path.islink(root):
            continue
        for name in sorted(os.listdir(root)):
            p = os.path.join(root, name)
            if os.path.islink(p):
                ctx.keep("SYMLINK", p)
                continue
            if os.path.isdir(p):
                cands.append(Candidate(p, reason="aged land trash"))
    return cands
