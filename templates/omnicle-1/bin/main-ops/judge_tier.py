#!/usr/bin/env python3
# judge_tier.py: decides how strong a reviewer a change needs, or if it needs none, from the files
# it touches and its size. Called by autoland before it asks for a review.
# Without it, a risky change could get a light review, or plain text a costly one.
import os, re, subprocess, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("MDAAI_ROOT") or HERE.parent.parent)
MAX_LINES = 40
DOCS = ("*.md", "docs/**", "state/rules/*.md")


def rx(glob):
    out, i = "", 0
    while i < len(glob):
        if glob.startswith("**/", i):
            out += "(?:.*/)?"
            i += 3
        elif glob.startswith("**", i):
            out += ".*"
            i += 2
        elif glob[i] == "*":
            out += "[^/]*"
            i += 1
        elif glob[i] == "?":
            out += "[^/]"
            i += 1
        else:
            out += re.escape(glob[i])
            i += 1
    return re.compile("^" + out + "$")


def match(path, glob):
    if "/" not in glob:
        return bool(rx(glob).match(os.path.basename(path)))
    return bool(rx(glob).match(path))


def rows(name):
    p = ROOT / "state/rules" / name
    try:
        lines = p.read_text().splitlines()
    except OSError:
        return []
    return [l.split("\t") for l in lines if l.strip() and not l.startswith("#") and "\t" in l]


def full_paths():
    try:
        m = re.search(r"^FULL_PATHS = \((.*?)\)", (HERE / "ci_local_core.py").read_text(), re.M)
        return tuple(re.findall(r'"([^"]+)"', m.group(1)))
    except (OSError, AttributeError):
        return ()


def risky(path, repo):
    if any(match(path, g) for t, g, *_ in rows("JUDGE-TIERS.tsv") if t == "opus"):
        return True
    for r in rows("UI-FILES.tsv"):
        if len(r) >= 2 and match(repo, r[0]) and match(path, r[1]):
            return True
    return path.startswith(full_paths())


def crunch():
    try:
        for l in (ROOT / "state/rules/MODE").read_text().splitlines():
            if l.strip() and not l.startswith("#"):
                return l.split()[0] == "CRUNCH"
    except OSError:
        pass
    return False


def tier(repo, base, head):
    p = subprocess.run(
        ["git", "-C", repo, "diff", "--numstat", base, head], capture_output=True, text=True
    )
    if p.returncode:
        return "opus"
    files, lines = [], 0
    for l in p.stdout.splitlines():
        a, d, f = l.split("\t", 2)
        files.append(f)
        lines += (int(a) if a.isdigit() else MAX_LINES + 1) + (int(d) if d.isdigit() else 0)
    if not files:
        return "opus"
    if all(any(match(f, g) for g in DOCS) for f in files):
        return "none"
    name = os.path.basename(os.path.abspath(repo))
    if lines > MAX_LINES or any(risky(f, name) for f in files):
        return "opus"
    return "sonnet" if crunch() else "opus"


def names_of(repo):
    p = subprocess.run(
        [
            "git",
            "-C",
            repo,
            "rev-parse",
            "--path-format=absolute",
            "--show-toplevel",
            "--git-common-dir",
        ],
        capture_output=True,
        text=True,
    )
    out = p.stdout.splitlines()
    if p.returncode or len(out) != 2:
        raise OSError("not a work tree: " + repo)
    paths = {os.path.realpath(repo), os.path.realpath(out[0])}
    if os.path.basename(out[1]) == ".git":
        paths.add(os.path.realpath(os.path.dirname(out[1])))
    return paths


def whole_table(name, columns):
    lines = [l.split("\t") for l in (ROOT / "state/rules" / name).read_text().splitlines()]
    lines = [l for l in lines if "\t".join(l).strip() and not l[0].startswith("#")]
    return bool(lines) and all(
        len(l) >= columns and all(c.strip() for c in l[:columns]) for l in lines
    )


def strict_globs(here):
    text = (ROOT / "state/rules/FLOW-STRICT-PATHS").read_text()
    lines = [l.split("\t") for l in text.splitlines() if l.strip() and not l.startswith("#")]
    if not lines or any(len(l) != 2 or not l[0].strip() or not l[1].strip() for l in lines):
        return None
    return [g.strip() for r, g in lines if r.strip() == "*" or os.path.realpath(r.strip()) in here]


def road(repo, base, head):
    try:
        here = names_of(repo)
        globs = strict_globs(here)
        if (
            globs is None
            or not whole_table("JUDGE-TIERS.tsv", 2)
            or not whole_table("UI-FILES.tsv", 2)
        ):
            return "strict"
        p = subprocess.run(
            [
                "git",
                "-C",
                repo,
                "diff",
                "--name-only",
                "--no-renames",
                "--no-relative",
                "-z",
                base,
                head,
                "--",
            ],
            capture_output=True,
            text=True,
        )
    except (OSError, ValueError):
        return "strict"
    files = [f for f in p.stdout.split("\0") if f]
    if p.returncode or not files or not full_paths():
        return "strict"
    if any("\n" in f for f in files):
        return "strict"
    names = {os.path.basename(h) for h in here}
    if any(any(risky(f, n) for n in names) or any(match(f, g) for g in globs) for f in files):
        return "strict"
    return "fast"


if __name__ == "__main__":
    if len(sys.argv) == 5 and sys.argv[1] == "--road":
        print(road(*sys.argv[2:]))
        sys.exit(0)
    if len(sys.argv) != 4:
        sys.exit("usage: judge_tier.py <repo> <base> <head>")
    print(tier(*sys.argv[1:]))
