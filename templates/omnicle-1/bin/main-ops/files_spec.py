# files_spec.py: parses and checks the list of files that a card may change.
# Used by cardgate.py and cutgate.py.
# Without it, a vague or too broad list makes file claims between cards meaningless.
import re
from pathlib import Path

OUT_RE = re.compile(r"^state/out/([^/*]+)(/.*)?$")


def parse(line):
    if isinstance(line, str):
        line = [line]
    out = []
    for x in line or []:
        out += [p[2:] if p.startswith("./") else p for p in re.split(r"[,\s]+", x.strip())]
    return [p for p in dict.fromkeys(out) if p]


SHARED_DIRS = ("docs", "docs/design", "tests", "scripts")


def broad(tok):
    t = tok[2:] if tok.startswith("./") else tok
    for suf in ("/**", "/*", "/"):
        if t.endswith(suf):
            t = t[: -len(suf)]
            break
    return t in SHARED_DIRS


def broad_tokens(line):
    return [t for t in parse(line) if broad(t)]


def bare_prose(tok, repo_dir=None):
    if any(ch in tok for ch in "/*.") and re.search(r"[A-Za-z0-9_]", tok):
        return False
    if repo_dir and re.fullmatch(r"[\w-]+", tok) and (Path(repo_dir) / tok).exists():
        return False
    return True


def validate(line, repo_dir=None, card_id=None):
    s = line if isinstance(line, str) else " ".join(line or [])
    toks = parse(line)
    if not toks or s.strip().lower() in ("-", "none") or re.fullmatch(r"\s*\(.*\)\s*", s):
        return toks, toks or ["<empty>"]
    bad = []
    for t in toks:
        if bare_prose(t, repo_dir):
            bad.append(t)
            continue
        m = OUT_RE.match(t)
        if m and card_id and m.group(1) != card_id:
            bad.append(t)
    return toks, bad


def refusal(bad):
    return (
        "FILES has prose tokens %s: write repo paths or globs (src/**, apps/x/*.ts), one per comma/space, no sentences; "
        "report-only card: FILES: state/out/<ID>/**" % bad
    )
