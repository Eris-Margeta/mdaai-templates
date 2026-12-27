# wtcap_lib.py: answers questions about worktrees: is there room, is one in use, is a branch merged.
# Used by the worktree, landing and cleanup tools; also has a small command line.
# Without it, worktrees pile up, or one that still holds work gets removed.
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(os.environ.get("MDAAI_ROOT", Path(__file__).resolve().parents[2]))
TERMINAL = {"LANDED", "ABANDONED", "SUPERSEDED", "DONE", "OLD", "DIDNT"}


def git(*args, cwd=None):
    return subprocess.run(["git", *args], capture_output=True, text=True, cwd=cwd)


def cap_for(repo, rules=None):
    rules = Path(rules or os.environ.get("WORKTREE_CAP_FILE", ROOT / "state/rules/WORKTREE-CAP"))
    cap, repo = 20, str(Path(repo).resolve())
    try:
        lines = rules.read_text().splitlines()
    except OSError:
        return cap
    for ln in lines:
        p = ln.split("#")[0].split()
        if len(p) == 2 and p[1].isdigit():
            if p[0] == "default":
                cap = int(p[1])
            elif str(Path(p[0]).resolve()) == repo:
                return int(p[1])
    return cap


def age_hours(s):
    tot = 0.0
    for n, u in re.findall(r"(\d+)([dhms])", s or ""):
        tot += int(n) * {"d": 24, "h": 1, "m": 1 / 60, "s": 1 / 3600}[u]
    return tot


def ledger(path=None):
    path = Path(path or os.environ.get("CARD_LEDGER", ROOT / "state/cards/LEDGER.tsv"))
    out = {}
    try:
        for ln in path.read_text().splitlines():
            f = ln.split("\t")
            if len(f) >= 3 and not ln.startswith("#") and f[0] != "id":
                out[f[0]] = (f[1], age_hours(f[2]))
    except OSError:
        pass
    return out


def worktrees(repo):
    r = git("-C", str(repo), "worktree", "list", "--porcelain")
    res, cur = [], {}
    for ln in r.stdout.splitlines() + [""]:
        if not ln:
            if cur:
                res.append(cur)
            cur = {}
        elif " " in ln:
            k, v = ln.split(" ", 1)
            cur[k] = v
        else:
            cur[ln] = ""
    return [
        (w["worktree"], (w.get("branch") or "").replace("refs/heads/", "") or None) for w in res[1:]
    ]


def card_id(path, branch):
    if branch and branch.startswith("card/"):
        return branch[5:]
    return Path(path).name


def oldest_terminal(repo, n=5, led=None):
    led = led if led is not None else ledger()
    rows = []
    for p, b in worktrees(repo):
        cid = card_id(p, b)
        st = led.get(cid)
        if st and st[0] in TERMINAL:
            rows.append((st[1], cid, p))
    rows.sort(reverse=True)
    return rows[:n]


def active_units(patterns=("mdaai-w-*", "mdaai-bg-*")):
    try:
        r = subprocess.run(
            [
                "systemctl",
                "--user",
                "list-units",
                "--all",
                "--plain",
                "--no-legend",
                "--no-pager",
                *patterns,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return []
    act = []
    for ln in r.stdout.splitlines():
        p = ln.split()
        if len(p) >= 4 and p[2] in ("active", "activating", "reloading"):
            act.append(p[0])
    return act


def is_place_mirror(repo):
    import json

    try:
        data = json.loads(
            Path(os.environ.get("EXAMPLELIB_PLACES") or ROOT / "ops/examplelib-places.json").read_text()
        )
        me = os.path.realpath(str(repo))
        return any(
            isinstance(v, dict) and v.get("mirror") and os.path.realpath(v["mirror"]) == me
            for v in data.values()
        )
    except (OSError, ValueError, AttributeError):
        return False


def _origin_is_bundle(repo):
    r = git("-C", str(repo), "remote", "get-url", "origin")
    return r.returncode == 0 and r.stdout.strip().endswith(".bundle")


def _has_linked_worktrees(repo):
    r = git("-C", str(repo), "worktree", "list", "--porcelain")
    return (
        r.returncode == 0 and r.stdout.count("\nworktree ") + r.stdout.startswith("worktree ") > 1
    )


def target_ref(repo):
    if not _origin_is_bundle(repo):
        for ref in ("origin/develop", "origin/main", "origin/master"):
            if git("-C", str(repo), "rev-parse", "-q", "--verify", ref).returncode == 0:
                return ref
    if (
        is_place_mirror(repo)
        and git("-C", str(repo), "rev-parse", "-q", "--verify", "refs/heads/main").returncode == 0
    ):
        return "refs/heads/main"
    if (Path(repo) / ".git").is_dir() and _has_linked_worktrees(repo):
        r = git("-C", str(repo), "symbolic-ref", "-q", "HEAD")
        ref = r.stdout.strip()
        if (
            r.returncode == 0
            and ref
            and git("-C", str(repo), "rev-parse", "-q", "--verify", ref).returncode == 0
        ):
            return ref
    return None


def active_blob(units=None):
    root = ROOT
    parts = []
    for u in units if units is not None else active_units():
        parts.append(u)
        m = re.match(r"mdaai-(?:w|bg)-(.+?)(?:\.service)?$", u)
        if m:
            for sub in ("state/workers", "state/out"):
                for f in (root / sub).glob(f"{m.group(1)}.brief.md"):
                    try:
                        parts.append(f.read_text(errors="replace"))
                    except OSError:
                        pass
        r = subprocess.run(
            ["systemctl", "--user", "show", "-p", "ExecStart", "-p", "Description", u],
            capture_output=True,
            text=True,
        )
        parts.append(r.stdout)
    return "\n".join(parts)


def _inside(candidate, base):
    if not candidate:
        return False
    c = os.path.realpath(str(candidate))
    return c == base or c.startswith(base + os.sep)


_SCRIPT_READ_LIMIT = 65536
_EXEC_ARGV_RE = re.compile(
    r"argv\[\]=(.*?)(?:\s+;\s+(?:ignore_errors|start_time|stop_time|pid|code|status)=|\s*}\s*$|$)"
)
_EXEC_PATH_RE = re.compile(r"(?:^|[{\s;])path=([^;]*?)\s*;")


def _unit_props():
    fix = os.environ.get("WTCAP_UNIT_WD_FIXTURE")
    if fix is not None:
        if not fix:
            return []
        out = []
        try:
            for ln in Path(fix).read_text().splitlines():
                parts = ln.split("\t", 2)
                if len(parts) < 2:
                    continue
                u = parts[0].strip()
                wd = parts[1].strip()
                if wd == "-":
                    wd = ""
                ex = parts[2].strip() if len(parts) == 3 else ""
                if u and (wd or ex):
                    out.append((u, wd, [ex] if ex else []))
        except OSError:
            pass
        return out
    units = active_units(("mdaai-*.service",))
    if not units:
        return []
    try:
        r = subprocess.run(
            [
                "systemctl",
                "--user",
                "show",
                "-p",
                "Id",
                "-p",
                "WorkingDirectory",
                "-p",
                "ExecStart",
                "--",
                *units,
            ],
            check=False,
            capture_output=True,
            text=True,
        )
    except OSError:
        return []
    out = []
    cur_id, cur_wd, cur_exec = "", "", []
    for ln in r.stdout.splitlines() + [""]:
        if not ln.strip():
            if cur_wd or cur_exec:
                out.append(
                    (
                        cur_id or (units[0] if len(units) == 1 else "unknown"),
                        cur_wd,
                        cur_exec,
                    )
                )
            cur_id, cur_wd, cur_exec = "", "", []
        elif ln.startswith("Id="):
            cur_id = ln[3:].strip()
        elif ln.startswith("WorkingDirectory="):
            wd = ln[17:].strip()
            if wd.startswith(("!/", "-/")):
                wd = wd[1:]
            cur_wd = wd
        elif ln.startswith("ExecStart="):
            ex = ln[10:].strip()
            if ex:
                cur_exec.append(ex)
    return out


def _unit_working_dirs():
    return [(u, wd) for u, wd, _ in _unit_props() if wd]


def _parse_execstart(ex):
    if "argv[]=" in ex:
        mp = _EXEC_PATH_RE.search(ex)
        ma = _EXEC_ARGV_RE.search(ex)
        return (mp.group(1).strip() if mp else ""), (ma.group(1).strip() if ma else "")
    return "", ex.strip()


def _compile_path_re(bases):
    alts = [re.escape(b.rstrip("/")) for b in bases if b.rstrip("/")]
    if not alts:
        return None
    return re.compile(
        r"""(?<![^\s"'`=:,(\[{;&|<>])(?:""" + "|".join(alts) + r""")(?![^/\s"'`;:,()\[\]{}&|<>=])"""
    )


def _argv_candidates(tok):
    c = tok.strip("\"'`;,()[]{}")
    if not c:
        return
    yield c
    if "=" in c:
        rhs = c.split("=", 1)[1].strip("\"'`;,()[]{}")
        if rhs:
            yield rhs


def _argv_matches(argv_str, wd, base, path_re):
    if path_re and path_re.search(argv_str):
        return True
    wd_abs = wd if wd and os.path.isabs(wd) else ""
    for tok in argv_str.split():
        for cand in _argv_candidates(tok):
            if os.path.isabs(cand):
                if _inside(cand, base):
                    return True
            elif wd_abs and os.sep in cand and _inside(os.path.join(wd_abs, cand), base):
                return True
    return False


def _read_script_head(path, cache):
    rp = os.path.realpath(path)
    if rp in cache:
        return cache[rp]
    if rp.startswith(("/dev/", "/proc/", "/sys/")) or not os.path.isfile(rp):
        cache[rp] = None
        return None
    try:
        with open(rp, "rb") as f:
            data = f.read(_SCRIPT_READ_LIMIT)
    except OSError:
        cache[rp] = None
        return None
    if not data or data.startswith(b"\x7fELF") or b"\x00" in data:
        cache[rp] = None
        return None
    text = data.decode("utf-8", errors="replace")
    cache[rp] = text
    return text


def _script_matches(ep, argv_str, wd, path_re, script_cache):
    if not path_re:
        return ""
    wd_abs = wd if wd and os.path.isabs(wd) else ""
    cands = [ep] if ep else []
    for tok in argv_str.split():
        cands.extend(_argv_candidates(tok))
    for cand in cands:
        if not cand or cand.startswith("-") or "://" in cand:
            continue
        if os.path.isabs(cand):
            p = cand
        elif wd_abs:
            p = os.path.join(wd_abs, cand)
        else:
            continue
        text = _read_script_head(p, script_cache)
        if text and path_re.search(text):
            return p
    return ""


def _proc_mdaai_unit(proc_dir):
    try:
        cg = (proc_dir / "cgroup").read_text(errors="replace")
    except OSError:
        return ""
    m = re.search(r"(mdaai-[^/\s]+\.service)", cg)
    return m.group(1) if m else ""


def inuse(path):
    if not path:
        return ""
    base = os.path.realpath(str(path))
    orig = os.path.abspath(str(path))
    bases = [base] if orig == base else [base, orig]
    path_re = _compile_path_re(bases)
    units = _unit_props()
    parsed = []
    for u, wd, execs in units:
        if wd and _inside(wd, base):
            return f"unit {u} WorkingDirectory"
        parsed.append((u, wd, [_parse_execstart(ex) for ex in execs]))
    for u, wd, exs in parsed:
        for ep, argv_str in exs:
            if ep and _inside(ep, base):
                return f"unit {u} ExecStart"
            if argv_str and _argv_matches(argv_str, wd, base, path_re):
                return f"unit {u} ExecStart"
    script_cache = {}
    for u, wd, exs in parsed:
        for ep, argv_str in exs:
            hit = _script_matches(ep, argv_str, wd, path_re, script_cache)
            if hit:
                return f"unit {u} ExecStart script {hit}"
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            c = os.path.realpath(os.readlink(d / "cwd"))
        except OSError:
            continue
        if c == base or c.startswith(base + os.sep):
            unit = _proc_mdaai_unit(d)
            return f"pid {d.name} ({unit})" if unit else f"pid {d.name}"
    return ""


def cwd_inside(path):
    base = os.path.realpath(str(path))
    for d in Path("/proc").iterdir():
        if not d.name.isdigit():
            continue
        try:
            c = os.path.realpath(os.readlink(d / "cwd"))
        except OSError:
            continue
        if c == base or c.startswith(base + os.sep):
            return True
    return False


BRANCH_OK = {"LANDED-EQUIV", "SUPERSEDED", "BAD", "LANDED"}
LEDGER_FILES = {"shopapp": "BRANCHES-shopapp.tsv"}


def branch_ledger_path(repo):
    d = Path(os.environ.get("BRANCH_LEDGER_DIR", ROOT / "state/cards"))
    name = os.environ.get("BRANCH_LEDGER_FILE") or LEDGER_FILES.get(Path(repo).resolve().name)
    return d / name if name else None


def branch_classes(repo):
    p = branch_ledger_path(repo)
    if not p or not p.is_file():
        return None
    out = {}
    for ln in p.read_text().splitlines()[1:]:
        f = ln.split("\t")
        if len(f) >= 4 and f[0]:
            out[f[0]] = f[3].strip()
    return out


def _base_refs(repo):
    t = target_ref(repo)
    refs = [t] if t else []
    if git("-C", str(repo), "rev-parse", "-q", "--verify", "refs/heads/develop").returncode == 0:
        refs.append("refs/heads/develop")
    return refs


def branch_ahead(repo, branch):
    args = ["rev-list", "--count", branch] + ["^" + r for r in _base_refs(repo)]
    r = git("-C", str(repo), *args)
    return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else -1


def branch_reconciled(repo, branch):
    flag = ROOT / "state" / "main" / "branch-guard-off"
    try:
        reason = flag.read_text().splitlines()[0].strip() if flag.is_file() else ""
    except (OSError, IndexError):
        reason = ""
    if reason:
        return True, f"guard off by MAIN flag: {reason}"
    if target_ref(repo) is None:
        return (
            False,
            "NO-TARGET-REF: no origin/develop, origin/main or origin/master to compare against",
        )
    if not branch:
        return True, "no branch"
    ahead = None
    if is_place_mirror(repo):
        ahead = branch_ahead(repo, branch)
        if ahead == 0:
            return True, "landed (in local main of place mirror)"
    cls = branch_classes(repo)
    if cls is None:
        if ahead is None:
            ahead = branch_ahead(repo, branch)
        if ahead == 0:
            st = ledger().get(card_id("", branch))
            if st and st[0] in TERMINAL:
                return True, f"merged and terminal in card ledger ({st[0]})"
        if ahead is not None and ahead > 0:
            return (
                False,
                f"NO-LEDGER: repo has no branch ledger ({ahead} commits ahead of {target_ref(repo)})",
            )
        return False, "NO-LEDGER: repo has no branch ledger"
    if ahead is None:
        ahead = branch_ahead(repo, branch)
    if ahead == 0:
        return True, "landed (in develop)"
    if ahead < 0:
        return False, f"UNRECONCILED {branch}: cannot compute ahead"
    c = cls.get(branch)
    if c in BRANCH_OK:
        return True, f"class {c}"
    return (
        False,
        f"UNRECONCILED {branch}: {ahead} commits ahead of develop, class {c or 'none'} (needs LANDED-EQUIV/SUPERSEDED/BAD in {branch_ledger_path(repo).name})",
    )


def unreconciled(repo):
    cls = branch_classes(repo)
    if cls is None:
        return []
    r = git(
        "-C",
        str(repo),
        "for-each-ref",
        "--format=%(refname:short)",
        "refs/heads/card",
        "refs/heads/wip",
    )
    return [b for b in r.stdout.split() if b not in cls and branch_ahead(repo, b) > 0]


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 4 and sys.argv[1] == "guard":
        ok, why = branch_reconciled(sys.argv[2], sys.argv[3])
        print(why)
        sys.exit(0 if ok else 3)
    if len(sys.argv) == 3 and sys.argv[1] == "unreconciled":
        u = unreconciled(sys.argv[2])
        print(len(u), *u)
        sys.exit(0)
    if len(sys.argv) == 3 and sys.argv[1] == "inuse":
        why = inuse(sys.argv[2])
        if why:
            print(why)
            sys.exit(3)
        sys.exit(0)
    print(
        "usage: wtcap_lib.py guard <repo> <branch> | unreconciled <repo> | inuse <path>",
        file=sys.stderr,
    )
    sys.exit(2)
