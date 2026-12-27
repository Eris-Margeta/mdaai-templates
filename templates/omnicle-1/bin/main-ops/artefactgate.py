#!/usr/bin/env python3
# artefactgate.py: checks that screenshots or failing-test output asked for in a brief really exist.
# Called by the card gate after a worker reports, or by hand.
# Without it, a worker can report success without delivering the proof that was asked for.
import os
import re
import sys
from pathlib import Path

IMG = {".png", ".jpg", ".jpeg", ".webp", ".heic"}
KEY = re.compile(r"^[A-Z][A-Z0-9_-]*:")
IMGWORD = re.compile(r"(?i)\b(shots?|screenshots?|sbs|side-by-sides?|golden)\b")
REDWORD = re.compile(r"(?i)RED\.txt")


def asked(btxt):
    if re.search(r"(?mi)^ARTEFACT:\s*none\b", btxt):
        return False, False
    img = red = False
    cur = None
    for ln in btxt.splitlines():
        m = KEY.match(ln)
        if m:
            cur = m.group(0)[:-1] if m.group(0) in ("ACCEPT:", "DO:") else None
        elif not ln.startswith((" ", "\t")):
            cur = None
        if cur:
            img = img or bool(IMGWORD.search(ln))
            red = red or bool(REDWORD.search(ln))
    return img, red


def out_dir(btxt, cid):
    m = re.search(r"(?m)^OUT:\s*(\S+)", btxt)
    if m:
        return os.path.join(os.environ.get("ARTEFACT_ROOT", "/opt/mdaai/hq"), m.group(1))
    return os.path.join(os.environ.get("ARTEFACT_OUT_ROOT", "/opt/mdaai/hq/state/out"), cid)


def missing(btxt, out):
    img, red = asked(btxt)
    miss = []
    if img or red:
        has_img = has_red = False
        for root, _, fs in os.walk(out):
            for f in fs:
                if Path(f).suffix.lower() in IMG:
                    has_img = True
                if f == "RED.txt" and os.path.getsize(os.path.join(root, f)) > 0:
                    has_red = True
        if img and not has_img:
            miss.append("images (shots/sbs)")
        if red and not has_red:
            miss.append("RED.txt")
    return miss


def main(a):
    if len(a) < 2 or a[0] != "check":
        print("usage: artefactgate.py check <brief> [--out DIR] [--id ID]")
        return 2
    brief, out, cid = a[1], None, None
    if "--out" in a:
        out = a[a.index("--out") + 1]
    if "--id" in a:
        cid = a[a.index("--id") + 1]
    btxt = Path(brief).read_text(errors="replace")
    cid = cid or re.sub(r"\.brief\.md$", "", os.path.basename(brief))
    out = out or out_dir(btxt, cid)
    miss = missing(btxt, out)
    if miss:
        print("MISSING %s not in %s" % (", ".join(miss), out))
        return 1
    print("OK %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
