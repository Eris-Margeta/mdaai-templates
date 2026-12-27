#!/usr/bin/env python3
# regmerge.py: merges shared list files by joining the entries that both branches added.
# Runs as a git merge driver that land-card.sh sets up while landing a card.
# Without it, two cards that each add a line to the same list end in a merge conflict.
import json
import re
import subprocess
import sys
from pathlib import Path


class Conflict(Exception):
    pass


_MISSING = object()


def _jkey(val):
    return json.dumps(val, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def merge_json(base, ours, theirs):
    ko, kt = _jkey(ours), _jkey(theirs)
    if ko == kt:
        return ours
    if base is not _MISSING:
        kb = _jkey(base)
        if ko == kb:
            return theirs
        if kt == kb:
            return ours

    if isinstance(ours, dict) and isinstance(theirs, dict):
        if base is not _MISSING and not isinstance(base, dict):
            raise Conflict("base is not dict while both sides are dict")
        bdict = base if isinstance(base, dict) else {}
        out = {}
        seen_keys = list(ours)
        for k in theirs:
            if k not in ours:
                seen_keys.append(k)
        for k in seen_keys:
            in_b = k in bdict
            in_o = k in ours
            in_t = k in theirs
            if in_o and in_t:
                out[k] = merge_json(bdict[k] if in_b else _MISSING, ours[k], theirs[k])
            elif in_o:
                if not in_b:
                    out[k] = ours[k]
                elif _jkey(ours[k]) == _jkey(bdict[k]):
                    continue
                else:
                    raise Conflict(f"edit vs delete on key {k!r}")
            else:
                if not in_b:
                    out[k] = theirs[k]
                elif _jkey(theirs[k]) == _jkey(bdict[k]):
                    continue
                else:
                    raise Conflict(f"delete vs edit on key {k!r}")
        return out

    if isinstance(ours, list) and isinstance(theirs, list):
        if base is not _MISSING and not isinstance(base, list):
            raise Conflict("base is not list while both sides are list")
        res = list(ours)
        seen = {_jkey(x) for x in ours}
        for item in theirs:
            k = _jkey(item)
            if k not in seen:
                res.append(item)
                seen.add(k)
        return res

    raise Conflict("scalar or type conflict")


def _detect_indent(text):
    for line in text.splitlines():
        m = re.match(r"^([ \t]+)\S", line)
        if m:
            return m.group(1)
    return 2


def merge_json_files(base_p, ours_p, theirs_p):
    try:
        base_txt = Path(base_p).read_text(encoding="utf-8")
        ours_txt = Path(ours_p).read_text(encoding="utf-8")
        theirs_txt = Path(theirs_p).read_text(encoding="utf-8")
        base_v = json.loads(base_txt) if base_txt.strip() else _MISSING
        ours_v = json.loads(ours_txt)
        theirs_v = json.loads(theirs_txt)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
        print(f"regmerge: json parse error: {e}", file=sys.stderr)
        return 1
    try:
        merged = merge_json(base_v, ours_v, theirs_v)
    except Conflict as e:
        print(f"regmerge: conflict: {e}", file=sys.stderr)
        return 1
    indent = _detect_indent(ours_txt)
    out = json.dumps(merged, indent=indent, ensure_ascii=False) + "\n"
    Path(ours_p).write_text(out, encoding="utf-8")
    return 0


def merge_line_files(base_p, ours_p, theirs_p):
    r = subprocess.run(
        ["git", "merge-file", "--union", str(ours_p), str(base_p), str(theirs_p)],
        check=False,
        capture_output=True,
        text=True,
    )
    if r.returncode != 0:
        if r.stderr:
            print(r.stderr.strip(), file=sys.stderr)
        return 1
    return 0


def main(argv):
    if len(argv) < 4:
        print("usage: regmerge.py <base> <ours> <theirs> [path]", file=sys.stderr)
        return 2
    base_p, ours_p, theirs_p = argv[0], argv[1], argv[2]
    path = argv[3] if len(argv) > 3 else ""
    if path.lower().endswith(".json"):
        return merge_json_files(base_p, ours_p, theirs_p)
    return merge_line_files(base_p, ours_p, theirs_p)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
