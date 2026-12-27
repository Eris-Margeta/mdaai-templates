#!/usr/bin/env python3
# card-lint.py: checks a task card against the repository before work starts: required fields, tier,
# file paths and reused ids. Run it with the repository path and the card file.
# Without it, a worker can start on a card that is broken or cannot be carried out.
import resource as _r

_r.setrlimit(
    _r.RLIMIT_AS, (6 << 30, 6 << 30)
)
import importlib.machinery
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from r2_evidence import admission, check_paths, covered, glob_match

PREFIX = Path(__file__).resolve().parents[1] / "state/jobs/prompts/src/_PREFIX.md"
FIELD = re.compile(
    r"^[ \t]*(?:#{1,6}[ \t]+)?(?:\*\*)?"
    r"(ID|TITLE|REPO|TIER|CHANGE|CHECK|DO|CONTEXT|STOP|NOTE|RULES)"
    r"(?:\*\*)?(?::(?:\*\*)?[ \t]*|[ \t]+)([^\n]*)$",
    re.M,
)

_EXPLICIT_TIER_RE = re.compile(
    r"^(?:"
    r"(?:sol|astra)-(?:low|medium|high|xhigh)"
    r"|(?:haiku|sonnet|opus|fable)(?:-(?:low|medium|high))?"
    r"|claude-[a-z0-9.-]+"
    r"|extlane-(?:gemini|claude|gpt-oss)-[a-z0-9.-]+"
    r"|gemini-(?:lite|flash|pro)"
    r"|free(?:-t[123])?"
    r"|openlane-[a-z0-9/.-]+"
    r"|nightlane(?:-[a-z0-9-]+)?"
    r")$",
    re.I,
)
_LEVEL_TIER_RE = re.compile(r"^level-(haiku|sonnet|opus|fable)$", re.I)
_LADDER_MOD = None


def _load_ladder():
    global _LADDER_MOD
    if _LADDER_MOD is not None:
        return _LADDER_MOD
    for candidate in (
        Path(__file__).resolve().parent / "main-ops/ladder",
        Path("/opt/mdaai/hq/bin/main-ops/ladder"),
    ):
        if candidate.is_file():
            loader = importlib.machinery.SourceFileLoader("mdaai_ladder", str(candidate))
            spec = importlib.util.spec_from_loader(loader.name, loader)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[loader.name] = mod
            loader.exec_module(mod)
            _LADDER_MOD = mod
            return mod
    return None


def validate_tier(tier_text):
    line = tier_text.splitlines()[0].strip() if tier_text else ""
    if not line:
        return False, "empty TIER"
    if "WHY:" in line:
        head, why = line.split("WHY:", 1)
        token = head.strip().split()[0] if head.strip() else ""
        why = why.strip()
    else:
        parts = line.split()
        token = parts[0] if parts else ""
        why = " ".join(parts[1:])
    if not token:
        return False, "empty TIER"
    tok_low = token.lower()
    if tok_low.startswith("level-"):
        if not _LEVEL_TIER_RE.fullmatch(tok_low):
            return (
                False,
                f"unknown TIER level '{token}' (expected level-haiku|level-sonnet|level-opus|level-fable)",
            )
        ladder = _load_ladder()
        if ladder is not None:
            try:
                return True, ladder.resolve_tier(line)
            except ValueError as e:
                return False, str(e)
        if (
            tok_low == "level-fable"
            and os.environ.get("FABLE_AUTH") != "1"
            and not re.search(r"owner\s+(auth|approv|order)|authorized", why, re.I)
        ):
            return False, "level-fable requires owner authorization (WHY: owner authorized ...)"
        return True, {"mode": "level", "tier": tok_low, "level": tok_low[6:]}
    if _EXPLICIT_TIER_RE.fullmatch(tok_low):
        if (
            "fable" in tok_low
            and os.environ.get("FABLE_AUTH") != "1"
            and not re.search(r"owner\s+(auth|approv|order)|authorized", why, re.I)
        ):
            return False, "fable requires owner authorization (WHY: owner authorized ...)"
        ladder = _load_ladder()
        if ladder is not None:
            try:
                return True, ladder.resolve_tier(line)
            except ValueError:
                pass
        return True, {"mode": "explicit", "tier": token}
    return False, f"unrecognized TIER '{token}'"


def fields(text):
    matches = list(FIELD.finditer(text))
    return {
        m[1]: (
            m[2] + text[m.end() : matches[i + 1].start() if i + 1 < len(matches) else len(text)]
        ).strip()
        for i, m in enumerate(matches)
    }


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True)


def examplelib_mirror(repo):
    config = Path(
        os.environ.get("EXAMPLELIB_PLACES")
        or Path(__file__).resolve().parents[1] / "ops/examplelib-places.json"
    )
    try:
        places = json.loads(config.read_text())
    except (OSError, ValueError):
        return None
    for place in places.values() if isinstance(places, dict) else ():
        try:
            workdir = (config.parent.parent / place["workdir"]).resolve()
            mirror = (config.parent.parent / place["mirror"]).resolve()
        except (TypeError, KeyError):
            continue
        if Path(repo).resolve() in (workdir, mirror):
            return mirror
    return None


def legacy_place(repo):
    config = Path(
        os.environ.get("EXAMPLELIB_PLACES")
        or Path(__file__).resolve().parents[1] / "ops/examplelib-places.json"
    )
    try:
        places = json.loads(config.read_text())
    except (OSError, ValueError):
        return None
    for key, place in places.items() if isinstance(places, dict) else ():
        legacy = place.get("legacy", []) if isinstance(place, dict) else []
        for path in legacy if isinstance(legacy, list) else ():
            try:
                if Path(repo).resolve() == (config.parent.parent / path).resolve():
                    return key, place.get("workdir", "?")
            except TypeError:
                continue
    return None


def state_dir():
    return Path(
        os.environ.get("CARD_LINT_STATE") or Path(__file__).resolve().parents[1] / "state/jobs"
    )


def precreated(repo, cid, porcelain):
    entries = porcelain.decode("utf-8", "replace").split("\0")
    paths = [e[9:] for e in entries if e.startswith("worktree ") and Path(e[9:]).name == cid]
    if len(paths) != 1 or f"branch refs/heads/card/{cid}" not in entries:
        return False
    wt = paths[0]
    if (state_dir() / f"{cid}.log").exists():
        return False
    ahead = git(repo, "rev-list", "--count", f"HEAD..refs/heads/card/{cid}")
    dirty = git(wt, "status", "--porcelain", "--untracked-files=no")
    return (
        ahead.returncode == 0
        and ahead.stdout.strip() == b"0"
        and dirty.returncode == 0
        and not dirty.stdout.strip()
    )


IDENTIFIER = r"[A-Za-z_]\w*(?:(?:::|\.)[A-Za-z_]\w*)*"
EXCLUDED = {"archive", "lanes", "results", "state", "handoff", "target", "node_modules", ".git"}


def seams(text, files):
    paths = set()
    file_names = set(files)
    quoted_tokens = re.findall(r"`([^`\n]+)`", text)
    existing = set(file_names)
    existing.update(parent.as_posix() for f in files for parent in Path(f).parents)
    for token in re.findall(r"(?<![\w/])[\w.*?!^\[\]/-]+", text) + quoted_tokens:
        token = token.rstrip(".")
        if not token or token.startswith("/") or ".." in Path(token).parts:
            continue
        if (
            not any(c in token for c in "/.*?[")
            and token not in quoted_tokens
            and token not in file_names
        ):
            continue
        path = Path(token).as_posix()
        if path in existing or (
            any(c in path for c in "*?[") and any(covered(f, [path]) for f in files)
        ):
            paths.add(path)
    symbols = set()
    for quoted in quoted_tokens:
        match = re.fullmatch(rf"({IDENTIFIER})(\([^\n]*\))?", quoted)
        if not match or covered(match[1], paths):
            continue
        name = match[1]
        humps = re.findall(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z]+|\d+", name)
        if len(name) >= 4 and (
            "_" in name
            or "::" in name
            or ("." in name and match[2])
            or sum(h[0].isupper() for h in humps) >= 2
        ):
            symbols.add(name)
    symbols.update(
        name
        for name in re.findall(rf"(?<![\w/.:_-])({IDENTIFIER})\s*\(", text)
        if not covered(name, paths)
    )
    return paths, symbols


def code_use(symbols):
    names = "|".join(re.escape(s) for s in sorted(symbols))
    return re.compile(
        rf"(?<!\w)(?:{names})\s*(?:\(|(?::[^=\n]+)?=(?!=))|"
        rf"\b(?:def|class|fn|function|struct|enum|trait|interface|type|"
        rf"module|mod|const|static|let|var|val)\s+(?:mut\s+)?"
        rf"(?:{names})(?!\w)"
    )


def one_line(message):
    message = " ".join(message.splitlines())
    return message if len(message) < 400 else message[:395] + " ..."


def lint(repo, card, prefix=PREFIX):
    try:
        expected, raw = Path(prefix).read_bytes(), card.read_bytes()
    except OSError:
        return 1, "FAIL cannot read card or canonical _PREFIX.md"
    if not expected or not raw.startswith(expected):
        return 1, "FAIL prefix drift"
    try:
        body = raw[len(expected) :].decode("utf-8")
    except UnicodeError:
        return 1, "FAIL card is not UTF-8"
    data = fields(body)
    for name in ("CHECK", "CHANGE"):
        if not data.get(name):
            return 1, f"FAIL missing {name}"
    cid = data.get("ID", "").splitlines()[0] if data.get("ID") else ""
    if not cid:
        title = re.search(r"^\s*(?:#{1,6}\s*)?(?:\*\*)?([A-Z][A-Z0-9]*-[A-Z0-9-]+)\b", body, re.M)
        cid = title[1] if title else ""
    if not re.fullmatch(r"[A-Z][A-Z0-9-]*", cid):
        return 1, "FAIL missing or invalid ID"
    if not data.get("REPO"):
        return 1, "FAIL missing REPO"
    if "TIER" in data:
        ok_tier, tier_info = validate_tier(data["TIER"])
        if not ok_tier:
            return 1, one_line(f"FAIL invalid TIER: {tier_info}")
    scope = [p.strip("`") for p in re.split(r"[,\s]+", data["CHANGE"]) if p.strip("`")]
    if scope and scope[-1] != "." and scope[-1].endswith("."):
        scope[-1] = scope[-1][:-1].strip("`")
    if not scope or any(p.startswith("/") or ".." in Path(p).parts for p in scope):
        return 1, "FAIL invalid CHANGE paths"
    for path in scope:
        target = repo / path
        for directory in (target, *target.parents):
            if directory == repo:
                break
            marker = directory / ".git"
            if marker.is_dir() or marker.is_file():
                return 1, f"FAIL nested repo: {path} belongs to {directory}, set REPO to it"
    legacy = legacy_place(repo)
    if legacy:
        return (
            1,
            f"FAIL REPO is the old git repository of examplelib place {legacy[0]}; launch on {legacy[1]}",
        )
    gitrepo = examplelib_mirror(repo) or repo
    worktrees = git(gitrepo, "worktree", "list", "--porcelain", "-z")
    branches = git(gitrepo, "for-each-ref", "--format=%(refname)", f"refs/heads/card/{cid}")
    if worktrees.returncode or branches.returncode:
        return 1, "FAIL cannot inspect repository"
    if os.environ.get("ROUND") != "2" and not precreated(gitrepo, cid, worktrees.stdout):
        if f"refs/heads/card/{cid}".encode() in branches.stdout.splitlines():
            return 1, f"FAIL duplicate card id {cid}: branch exists"
        for entry in worktrees.stdout.decode("utf-8", "replace").split("\0"):
            if (
                entry.startswith("worktree ") and Path(entry[9:]).name == cid
            ) or entry == f"branch refs/heads/card/{cid}":
                return 1, f"FAIL duplicate card id {cid}: worktree exists"
    revision = git(gitrepo, "rev-parse", "HEAD")
    if revision.returncode:
        return 1, "FAIL cannot resolve admission base"
    try:
        admission(dict(data, ID=cid, scope=scope, base=revision.stdout.decode().strip()), repo)
    except (ValueError, KeyError, TypeError, OSError) as e:
        return 1, "FAIL " + str(e)
    if (
        gitrepo != repo
    ):
        listing = git(gitrepo, "ls-tree", "-r", "-z", "--name-only", "HEAD")
    else:
        listing = git(repo, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    if listing.returncode:
        return 1, "FAIL cannot list repository files"
    files = [f for f in listing.stdout.decode("utf-8").split("\0") if f and (repo / f).is_file()]
    do = data.get("DO", "")
    for m in re.finditer(
        r'(?:\b(?:write|writes|save|saves)\b[^.\n]{0,60}?|\binto\s+)(/(?:srv|home|tmp|opt|var)/[^\s,;)`"\']+)',
        do,
        re.I,
    ):
        target = m.group(1).rstrip(".")
        if not str(Path(target).resolve()).startswith(str(repo)):
            return 1, one_line(
                f"FAIL OUTSIDE-WRITE card tells the worker to write {target} outside REPO {repo}; write inside the worktree and let MAIN copy"
            )
    present = set(files)
    for p in scope:
        m = re.match(r"(.*migrations/)(\d{3,})_[^/]+$", p)
        if not m:
            continue
        mdir, num = m.group(1), int(m.group(2))
        if (
            num > 9999
        ):
            continue
        have = {
            int(x.group(1))
            for f in present
            if f.startswith(mdir)
            for x in [re.match(r"(\d{3,})_", f[len(mdir) :])]
            if x
        }
        missing = [n for n in range(1, num) if n not in have]
        if missing:
            return 1, one_line(
                f"FAIL DEPENDS {p}: migrations {','.join(f'{n:03d}' for n in missing)} not in REPO yet; land the predecessor card first"
            )
    paths, symbols = seams(do, files)
    excluded = EXCLUDED | (set() if re.search(r"\bdocs\b", do, re.I) else {"docs"})

    def eligible(path):
        return (
            not excluded.intersection(Path(path).parts[:-1])
            and (repo / path).resolve() != card.resolve()
            and not covered(path, scope)
        )

    found = {f for f in files if f and any(covered(f, [p]) for p in paths)}
    if symbols:
        terms = [arg for term in sorted(symbols) for arg in ("-e", term)]
        pathspec = ["--", ".", *[f":(glob,exclude)**/{name}/**" for name in sorted(excluded)]]
        if gitrepo != repo:
            result = git(gitrepo, "grep", "-l", "-z", "-I", "-w", "-F", *terms, "HEAD", *pathspec)
        else:
            result = git(
                repo,
                "grep",
                "--untracked",
                "--exclude-standard",
                "-l",
                "-z",
                "-I",
                "-w",
                "-F",
                *terms,
                *pathspec,
            )
        if result.returncode not in (0, 1):
            return 1, "FAIL seam grep failed"
        usage = code_use(symbols)
        for path in result.stdout.decode("utf-8").split("\0"):
            path = path[5:] if gitrepo != repo and path.startswith("HEAD:") else path
            if path and eligible(path) and usage.search((repo / path).read_text(errors="replace")):
                found.add(path)
    outside = sorted(f for f in found if eligible(f))
    if outside:
        evidence_id = cid + (".r2" if os.environ.get("ROUND") == "2" else "")
        report = state_dir() / f"{evidence_id}.lint.txt"
        try:
            report.parent.mkdir(parents=True, exist_ok=True)
            report.write_text("\n".join(outside) + "\n")
        except OSError:
            return 1, "FAIL cannot write seam report"
        preview = " ".join(outside[:8]) + (" ..." if len(outside) > 8 else "")
        return 2, one_line(f"WIDEN {len(outside)} files: {preview}")
    return 0, f"PASS {cid}"


def main(argv):
    if len(argv) == 2 and argv[0] == "--resolve-tier":
        try:
            text = Path(argv[1]).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            print("FAIL cannot read card")
            return 1
        data = fields(text)
        if "TIER" not in data:
            print("FAIL missing TIER")
            return 1
        ok_tier, info = validate_tier(data["TIER"])
        if not ok_tier:
            print(one_line(f"FAIL invalid TIER: {info}"))
            return 1
        print(json.dumps(info))
        return 0
    if len(argv) != 2:
        print("FAIL usage: card-lint.py <repo> <card.md>")
        return 1
    try:
        if any(l.startswith("DEPS ") and "," in l for l in Path(argv[1]).read_text().splitlines()):
            print("FAIL DEPS line uses commas: separate ids with spaces")
            return 1
        rc, message = lint(Path(argv[0]).resolve(), Path(argv[1]).resolve())
    except (OSError, UnicodeError):
        rc, message = 1, "FAIL cannot inspect card or repository"
    cut_notice(Path(argv[1]))
    print(one_line(message))
    return rc


def cut_notice(card):
    try:
        card = card.resolve()
        if (
            card.parent.name != "src"
            or card.parent.parent.name != "prompts"
            or card.suffix != ".md"
        ):
            return
        ident = card.stem
        root = card.parents[4]
        tool = Path(__file__).resolve().parent / "main-ops" / "card-ledger"
        out = subprocess.run(
            [str(tool), "--id", ident],
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            env=dict(os.environ, MDAAI_ROOT=str(root)),
        ).stdout
        if out.split("\t")[1:2] == ["CUT"]:
            print(
                f"CUT {ident}: launch it now (bin/main-ops/card-launch.sh <repo> {ident} / bin/main-ops/claude-worker.sh) "
                "or add 'HOLD: <owner reason>' to the src; card-ledger alarms after 30 min"
            )
    except (OSError, subprocess.SubprocessError, IndexError):
        pass


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
