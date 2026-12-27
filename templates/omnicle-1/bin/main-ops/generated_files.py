#!/usr/bin/env python3
# generated_files.py: Files that a command writes, and the proof that it does.
import contextlib, hashlib, json, os, re, shutil, signal, subprocess, sys, tempfile, time, tomllib
from collections import namedtuple
from pathlib import Path
from urllib.parse import quote

D = "/opt/mdaai/hq"
OWN = ".mdaai-generated.tsv"
Row = namedtuple("Row", "path command tools roads step")
RELAUNCH_S = 600
OTHER = "the command gives another file"
LOCKS = set(
    "Cargo.lock bun.lock bun.lockb package-lock.json npm-shrinkwrap.json yarn.lock pnpm-lock.yaml deno.lock uv.lock "
    "poetry.lock Pipfile.lock Gemfile.lock Podfile.lock Package.resolved composer.lock go.sum flake.lock pubspec.lock "
    "gradle.lockfile".split()
)


def hq():
    return Path(os.environ.get("GENERATED_HQ", D))


def stamps():
    return Path(os.environ.get("CARDGATE_ROOT", D + "/state/cards")) / "generated"


def table():
    return Path(os.environ.get("GENERATED_TABLE", D + "/state/rules/GENERATED-FILES.tsv"))


def git(gitdir, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    return subprocess.run(["git", "--git-dir", str(gitdir), *a], capture_output=True, env=env)


class Repo:

    def __init__(self, path):
        r = subprocess.run(
            ["git", "-C", str(path), "rev-parse", "--path-format=absolute", "--git-common-dir"],
            capture_output=True,
            text=True,
        )
        if r.returncode:
            raise ValueError("%s is no git repository" % path)
        self.git = Path(r.stdout.strip())
        self.home = self.git.parent if self.git.name == ".git" else self.git
        self.key = self.home.name.removesuffix(".git")
        r = git(self.git, "rev-parse", "-q", "--verify", "HEAD^{commit}")
        self.head = r.stdout.decode().strip() if r.returncode == 0 else None

    def show(self, path, rev=None):
        r = git(self.git, "cat-file", "blob", "%s:%s" % (rev or self.head, path))
        return r.stdout if r.returncode == 0 else None

    def files(self):
        r = git(self.git, "ls-tree", "-r", "-z", "--name-only", self.head or "HEAD")
        return [f for f in r.stdout.decode(errors="replace").split("\0") if f]


def parse(text, where, ncols):
    out = []
    for n, ln in enumerate(text.splitlines(), 1):
        if not ln.strip() or ln.startswith("#"):
            continue
        cols = [c.strip() for c in ln.split("\t")]
        if len(cols) != ncols or not all(cols):
            raise ValueError("%s line %d: %d columns wanted" % (where, n, ncols))
        path = cols[-5]
        if path.startswith("/") or os.path.normpath(path) != path or path.split("/")[0] == "..":
            raise ValueError("%s line %d: %s is no path inside the project" % (where, n, path))
        out.append(cols)
    return out


def table_rows():
    return parse(table().read_text(), table(), 6) if table().is_file() else []


def declared(repo):
    own = repo.show(OWN) if repo.head else None
    if own is not None:
        rows = parse(own.decode(errors="replace"), "%s/%s" % (repo.home, OWN), 5)
    else:
        rows = [c[1:] for c in table_rows() if Path(c[0]).name == repo.key]
    return {c[0]: Row(*c) for c in rows}


def sha(*parts):
    h = hashlib.sha256()
    for p in parts:
        b = p if isinstance(p, bytes) else str(p).encode()
        h.update(b"%d:" % len(b) + b)
    return h.hexdigest()


def signature(repo, row):
    tools = []
    for t in filter(None, (x.strip() for x in row.tools.split(","))):
        if t.startswith(("/", "~/")):
            p = Path(os.path.expanduser(t))
            body = p.read_bytes() if p.is_file() else None
        else:
            body = repo.show(t)
        if body is None:
            raise ValueError("the tool %s is not there" % t)
        tools += [t, body]
    if not tools:
        raise ValueError("no tool is named")
    steps = []
    for r in filter(None, (x.strip() for x in row.roads.split(","))):
        name, eq, file = r.partition("=")
        if not eq:
            raise ValueError("no landing road runs the command")
        f = hq() / file
        lines = f.read_text(errors="replace").splitlines() if f.is_file() else []
        hit = [s for s in map(str.strip, lines) if row.step in s and not s.startswith("#")]
        if not hit:
            raise ValueError("the landing road %s (%s) does not run the command" % (name, file))
        steps += [name, *hit]
    if not steps:
        raise ValueError("no landing road is named")
    return {"declaration": sha(*row), "tools": sha(*tools), "step": sha(*steps)}


def can_verify(repo, row):
    try:
        return bool(signature(repo, row))
    except (OSError, ValueError):
        return False


def stamp_file(key, path):
    return stamps() / key / (quote(path, safe="") + ".stamp")


def why_not(repo, row):
    try:
        want = signature(repo, row)
    except (OSError, ValueError) as e:
        return str(e)
    try:
        have = json.loads(stamp_file(repo.key, row.path).read_text())
    except (OSError, ValueError):
        return "never verified"
    old = [k for k in want if not isinstance(have, dict) or have.get(k) != want[k]]
    return "changed since it was verified: " + ", ".join(old) if old else None


def free(path, repo):
    try:
        r = Repo(repo)
        row = declared(r).get(path)
        if row is None:
            return False, None
        why = why_not(r, row)
    except (OSError, ValueError) as e:
        return False, str(e)
    return why is None, why


def live(env, default):
    v = os.environ.get(env)
    return v or (None if os.environ.get("CARDGATE_ROOT") else default)


def report_wait(repo, path, why):
    r = Repo(repo)
    d = stamps() / r.key
    d.mkdir(parents=True, exist_ok=True)
    note = d / (quote(path, safe="") + ".waits")
    text = "%s\n%s\n" % (r.home, why)
    if note.is_file() and note.read_text() == text:
        return
    note.write_text(text)
    inbox = live("GENERATED_INBOX", D + "/state/inbox/inbox.tsv")
    if inbox:
        msg = "cards that share %s of %s wait again: %s; the next landing verifies it" % (
            path,
            r.home,
            " ".join(why.split()),
        )
        with open(inbox, "a") as f:
            f.write(
                "\t".join(
                    [time.strftime("%F %T"), "generated", r.key, "INFO", "rc=-", msg, str(note)]
                )
                + "\n"
            )


def after_landing(key):
    bg = live("GENERATED_BG", D + "/bin/main-ops/bg")
    if not bg:
        return
    homes = {c[0] for c in table_rows() if Path(c[0]).name == key}
    homes |= {n.read_text().split("\n")[0] for n in (stamps() / key).glob("*.waits")}
    for home in sorted(h for h in homes if os.path.isdir(h)):
        repo = Repo(home)
        if not any(why_not(repo, r) and can_verify(repo, r) for r in declared(repo).values()):
            continue
        mark = stamps() / key / "refresh.started"
        if mark.exists() and time.time() - mark.stat().st_mtime < RELAUNCH_S:
            continue
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
        me = os.path.realpath(__file__)
        subprocess.run(
            [bg, "generated-" + key, "--", "python3", "-I", me, "refresh", home],
            stdout=subprocess.DEVNULL,
            timeout=60,
        )


ROOM = 8 << 30
DEADLINE = [None]


def run(row, tree, log):
    limit = int(os.environ.get("GENERATED_TIMEOUT", "900"))
    left = DEADLINE[0] - time.monotonic() if DEADLINE[0] else limit
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    with open(log, "ab") as f:
        p = subprocess.Popen(
            ["bash", "-c", row.command],
            cwd=tree,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=f,
            start_new_session=True,
        )
        try:
            rc = p.wait(timeout=max(1, min(limit, left)))
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()
            if left < limit:
                raise TimeoutError("no time left to make %s" % row.path) from None
            return "the command ran longer than %d s" % limit
    if rc:
        tail = Path(log).read_text(errors="replace").strip().splitlines()[-1:]
        return "the command ended with rc %d: %s" % (rc, " ".join(tail)[:200])
    st = git(tree / ".git", "--work-tree", str(tree), "diff", "--name-only", "-z")
    other = [f for f in st.stdout.decode(errors="replace").split("\0") if f and f != row.path]
    return "the command also changes %s" % " ".join(other[:3]) if other else None


def tgit(tree, *a):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    cmd = ["git", "-C", str(tree), "-c", "core.hooksPath=/dev/null", *a]
    return subprocess.run(cmd, capture_output=True, env=env)


def workspace():
    root = Path(os.environ.get("GENERATED_TMP", "/dev/shm"))
    try:
        for old in root.glob("generated-[0-9]*-*"):
            pid = old.name.split("-")[1]
            if old.stat().st_uid == os.getuid() and not os.path.exists("/proc/" + pid):
                shutil.rmtree(old, ignore_errors=True)
        free = shutil.disk_usage(root).free
        mem = re.search(r"MemAvailable:\s+(\d+)", Path("/proc/meminfo").read_text())
        room = min(free, int(mem[1]) * 1024) > ROOM
    except (OSError, TypeError):
        room = False
    name = "generated-%d-" % os.getpid()
    return tempfile.TemporaryDirectory(
        prefix=name, dir=root if room else None, ignore_cleanup_errors=True
    )


def copy(repo, tree, rev):
    a = ["clone", "-q", "--shared", "--no-checkout", "--template=", str(repo.git), str(tree)]
    for r in (tgit(tree.parent, *a), tgit(tree, "checkout", "-q", "--detach", rev)):
        if r.returncode:
            raise ValueError("no scratch copy: " + r.stderr.decode(errors="replace").strip()[-200:])


def link(repo, tree):
    sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))
    import cardgate

    missing = cardgate.link_parts(tree, repo.key, str(tree.parent / "log"))
    if missing:
        raise ValueError(str(missing))


def scratch(repo, tree, rev=None):
    copy(repo, tree, rev or repo.head)
    link(repo, tree)


def attempt(repo, row, tree, start, rev=None):
    f = tree / row.path
    if start is None:
        f.unlink(missing_ok=True)
    else:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(start)
    bad = run(row, tree, tree.parent / "log")
    if bad:
        return bad
    if not f.is_file():
        return "the command does not write the file"
    return None if f.read_bytes() == repo.show(row.path, rev) else OTHER


def formers(repo, path):
    r = git(repo.git, "log", "-20", "--format=%H", repo.head, "--", path)
    for rev in r.stdout.decode().split()[1:]:
        old = repo.show(path, rev)
        if old is not None:
            yield old


def prove(repo, row, tree, whole):
    now = repo.show(row.path)
    if now is None:
        return "the file is not committed"
    if not whole:
        return attempt(repo, row, tree, now)
    bad = attempt(repo, row, tree, None)
    if bad != OTHER:
        return bad
    keeps = attempt(repo, row, tree, now)
    if keeps:
        return keeps
    for old in formers(
        repo, row.path
    ):
        failed = attempt(repo, row, tree, old)
        if failed in (None, OTHER) and (tree / row.path).read_bytes() != old:
            return None
    return bad


def work(path, only, whole, stale_only=False):
    repo = Repo(path)
    rows = [r for p, r in declared(repo).items() if only in (None, p)]
    if not rows or not repo.head:
        print("REFUSED %s declares no generated file%s" % (repo.home, " " + only if only else ""))
        return 2
    rc = 0
    for row in rows:
        if stale_only and why_not(repo, row) is None:
            print("OK %s %s: the stamp is valid" % (repo.key, row.path))
            continue
        t0, sig = time.time(), None
        with workspace() as t:
            tree = Path(t) / repo.key
            try:
                sig = signature(repo, row) if whole else None
                scratch(repo, tree)
                bad = prove(repo, row, tree, whole)
            except (OSError, ValueError) as e:
                bad = str(e)
        st = stamp_file(repo.key, row.path)
        if bad:
            rc = 1
            if whole:
                st.unlink(missing_ok=True)
        elif whole:
            st.parent.mkdir(parents=True, exist_ok=True)
            tmp = st.with_suffix(".tmp%d" % os.getpid())
            body = dict(
                sig, repo=str(repo.home), path=row.path, commit=repo.head, at=time.strftime("%F %T")
            )
            tmp.write_text(json.dumps(body, indent=1) + "\n")
            tmp.replace(st)
            st.with_suffix(".waits").unlink(missing_ok=True)
        print(
            "%s %s %s at %s in %.1f s%s"
            % (
                "RED" if bad else "OK",
                repo.key,
                row.path,
                repo.head[:9],
                time.time() - t0,
                ": " + bad if bad else "",
            )
        )
    return rc


def packages(lock):
    keys = ("name", "version", "source", "checksum")
    return {tuple(p.get(k) for k in keys) for p in tomllib.loads(lock.decode()).get("package", [])}


def union(ours, base, theirs, folder):
    names = []
    for n, body in (("o", ours), ("b", base or b""), ("t", theirs)):
        names.append(str(Path(folder) / ("union." + n)))
        Path(names[-1]).write_bytes(body)
    r = subprocess.run(["git", "merge-file", "-p", "--union", *names], capture_output=True)
    return r.stdout


def remake(repo, row, tree, starts, sides):
    f, why = tree / row.path, "nothing to start from"
    for start in starts:
        f.write_bytes(start)
        why = run(row, tree, tree.parent / "log")
        if not why and not f.is_file():
            why = "the command does not write the file"
        if why:
            continue
        made = f.read_bytes()
        if f.name == "Cargo.lock":
            new = packages(made) - packages(sides[0]) - packages(sides[1])
            if new:
                names = sorted("%s %s" % p[:2] for p in new)
                why = "a version neither side had: " + ", ".join(names[:3])
                continue
        return made, None
    return None, why


MERGE = "generated_files.merge("
WHO = ()
KEEP_S = 14 * 86400
SPENT = [0.0]


class Join:

    def __init__(self, path, ours, theirs):
        self.repo = repo = Repo(path)
        self.revs = []
        for rev in (ours, theirs):
            r = git(repo.git, "rev-parse", "-q", "--verify", rev + "^{commit}")
            if r.returncode:
                raise ValueError("%s is no commit of %s" % (rev, repo.home))
            self.revs.append(r.stdout.decode().strip())
        r = git(repo.git, "merge-base", "--all", *self.revs)
        if r.returncode:
            raise ValueError("%s and %s have no common commit" % (ours, theirs))
        self.bases = r.stdout.decode().split()
        self.base = self.bases[0]

    def rows(self):
        repo = self.repo
        return {p: row for p, row in declared(repo).items() if why_not(repo, row) is None}

    def kept(self, rows):
        trees = [git(self.repo.git, "rev-parse", r + "^{tree}").stdout.strip() for r in self.revs]
        sigs = [
            json.dumps([p, signature(self.repo, rows[p])], sort_keys=True) for p in sorted(rows)
        ]
        key = sha(*sorted(trees), *sorted(self.bases), *sigs)
        return stamps() / self.repo.key / "merges" / key

    def commit(self, tree, message):
        g = self.repo.git
        if git(g, "cat-file", "-e", tree + "^{tree}").returncode:
            return None
        two = [x for r in self.revs for x in ("-p", r)]
        r = git(g, *WHO, "commit-tree", tree, *two, "-m", message)
        if r.returncode:
            raise ValueError("git commit-tree: " + r.stderr.decode(errors="replace").strip()[-200:])
        return r.stdout.decode().strip()


def read_kept(f):
    try:
        d = json.loads(f.read_text())
        return d if d.get("tree") or d.get("why") else None
    except (OSError, ValueError, AttributeError):
        return None


def keep(f, **d):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name("%s.tmp%d" % (f.name, os.getpid()))
    tmp.write_text(json.dumps(d) + "\n")
    tmp.replace(f)
    for old in f.parent.iterdir():
        with contextlib.suppress(OSError):
            if old.stat().st_mtime < time.time() - KEEP_S:
                old.unlink()


def any_row(path):
    try:
        return any(MERGE in row.step for row in declared(Repo(path)).values())
    except (OSError, ValueError):
        return False


def ask(path, ours, theirs, budget=None):
    try:
        j = Join(path, ours, theirs)
        both = []
        for p, row in declared(j.repo).items():
            was, a, b = (j.repo.show(p, x) for x in (j.base, *j.revs))
            if MERGE in row.step and a != b and was not in (a, b):
                both.append(p)
        rows = j.rows() if both else {}
        if not any(p in rows for p in both):
            return "git"
        m = git(
            j.repo.git,
            *WHO,
            "merge-tree",
            "--write-tree",
            "--name-only",
            "--no-messages",
            "-z",
            *j.revs,
        )
        if m.returncode not in (0, 1) or any(
            f and f not in rows for f in m.stdout.decode(errors="replace").split("\0")[1:]
        ):
            return "git"
        old = read_kept(j.kept(rows))
    except (OSError, ValueError):
        return (
            "git"
        )
    if old:
        return "merge" if old.get("tree") else "clash"
    return "late" if budget is not None and SPENT[0] >= budget else "merge"


def merge(path, ours, theirs, message=None, limit=None):
    t0 = time.monotonic()
    DEADLINE[0] = t0 + limit if limit else None
    try:
        return join(Join(path, ours, theirs), message or "Merge %s" % theirs)
    finally:
        DEADLINE[0] = None
        SPENT[0] += time.monotonic() - t0


def join(j, message):
    repo, revs, base = j.repo, j.revs, j.base
    if base == revs[1]:
        return revs[0], None, []
    rows = j.rows()
    kept = j.kept(rows)
    old = read_kept(kept)
    if old and old.get("why"):
        return None, old["why"], old["files"]
    new = j.commit(old["tree"], message) if old else None
    if new:
        return new, None, []
    with workspace() as t:
        tree = Path(t) / repo.key
        copy(repo, tree, revs[0])
        m = tgit(tree, *WHO, "merge", "-q", "--no-ff", "--no-commit", revs[1])
        r = tgit(tree, "diff", "--name-only", "--diff-filter=U", "-z")
        clash = [f for f in r.stdout.decode(errors="replace").split("\0") if f]
        if m.returncode and not clash:
            raise ValueError("git merge: " + m.stderr.decode(errors="replace").strip()[-200:])
        source = [f for f in clash if f not in rows]
        if source:
            return None, "both sides changed it", source
        todo = []
        for p, row in rows.items():
            was, sides = repo.show(p, base), [repo.show(p, x) for x in revs]
            if sides == [was, was]:
                continue
            if None in sides:
                if p in clash or was is not None:
                    return None, "one side has no such file", [p]
                continue
            text = None if p in clash else (tree / p).read_bytes()
            starts = [text] if text is not None else [union(sides[0], was, sides[1], t), *sides]
            (tree / p).write_bytes(starts[0])
            tgit(tree, "add", "--", p)
            todo.append((row, was, sides, text, starts))
        if todo:
            link(repo, tree)
        for row, was, sides, text, starts in todo:
            made, why = remake(repo, row, tree, starts, sides)
            if why:
                return None, why, [row.path]
            tgit(tree, "add", "--", row.path)
            if made == text:
                continue
            for rev, body in zip(revs, sides):
                if body == was:
                    continue
                with tempfile.TemporaryDirectory(prefix="side-", dir=t) as s:
                    side = Path(s) / repo.key
                    scratch(repo, side, rev)
                    why = attempt(repo, row, side, body, rev)
                if why:
                    if why == OTHER:
                        why = "changed by hand in %s" % rev[:9]
                        keep(kept, why=why, files=[row.path])
                    return None, why, [row.path]
        r = tgit(tree, *WHO, "commit", "-q", "--no-verify", "-m", message)
        if r.returncode:
            raise ValueError("git commit: " + r.stderr.decode(errors="replace").strip()[-200:])
        new = tgit(tree, "rev-parse", "HEAD").stdout.decode().strip()
        fetch = ("fetch", "-q", "--no-tags", "--no-write-fetch-head", "--no-auto-gc")
        r = git(repo.git, *fetch, str(tree), "HEAD")
        if r.returncode or git(repo.git, "cat-file", "-e", new + "^{commit}").returncode:
            raise ValueError("git fetch: " + r.stderr.decode(errors="replace").strip()[-200:])
        keep(kept, tree=tgit(tree, "rev-parse", "HEAD^{tree}").stdout.decode().strip())
        return new, None, []


def cmd_merge(path, ours, theirs, message=None):
    new, why, files = merge(path, ours, theirs, message)
    print("MERGED %s" % new if new else "CONFLICT %s: %s" % (" ".join(files), why))
    return 0 if new else 1


def looks_generated(path):
    parts = path.split("/")
    return (
        parts[-1] in LOCKS
        or any(p in ("generated", "__generated__") for p in parts[:-1])
        or re.search(r"\.(generated|gen)\.[A-Za-z0-9]+$", parts[-1]) is not None
    )


def clone_of(project, slug):
    base = slug.split("/")[-1]
    for root in os.environ.get(
        "GENERATED_CLONES", "%s:/opt/mdaai/work:/opt/mdaai/data:/opt/mdaai/work/clients" % D
    ).split(":"):
        for name in dict.fromkeys((base, base.removesuffix("-mdaai"), project)):
            p = Path(root) / name
            for q in (p, p / "fork", p / "repo"):
                if (q / ".git").exists():
                    return q
    return None


def cmd_list():
    f = Path(os.environ.get("GENERATED_REPOS", D + "/state/ISSUE-REPOS.tsv"))
    todo = []
    for ln in f.read_text().splitlines()[1:]:
        c = ln.split("\t")
        if len(c) > 1 and not ln.startswith("#"):
            todo.append((c[0], clone_of(c[0], c[1])))
    seen = {str(p) for _, p in todo}
    for home in dict.fromkeys(c[0] for c in table_rows()):
        if home not in seen:
            todo.append((Path(home).name, Path(home) if os.path.isdir(home) else None))
    total = [0, 0]
    for project, home in todo:
        if home is None:
            print("%s\tno local clone" % project)
            continue
        try:
            repo = Repo(home)
            rows = declared(repo)
        except (OSError, ValueError) as e:
            print("%s\t%s\tBAD %s" % (project, home, e))
            continue
        groups = {}
        for p in repo.files() if repo.head else []:
            if p not in rows and looks_generated(p):
                own = p.split("/")[-1] in LOCKS
                groups.setdefault(p if own else os.path.dirname(p) + "/", []).append(p)
        print(
            "%s\t%s\tdeclared %d, not declared %d"
            % (project, home, len(rows), sum(map(len, groups.values())))
        )
        for p, row in rows.items():
            why = why_not(repo, row)
            print("  declared\t%s\t%s" % (p, "waits: " + why if why else "no wait"))
        for g, ps in sorted(groups.items()):
            print(
                "  NOT declared\t%s" % (ps[0] if len(ps) == 1 else "%s (%d files)" % (g, len(ps)))
            )
        total[0] += len(rows)
        total[1] += sum(map(len, groups.values()))
    print("TOTAL declared %d, not declared %d" % tuple(total))
    return 0


def main(av):
    os.umask(0o022)
    verb, rest = (av[0] if av else ""), av[1:]
    try:
        if verb == "list" and not rest:
            return cmd_list()
        if verb in ("verify", "check") and len(rest) in (1, 2):
            return work(rest[0], rest[1] if len(rest) == 2 else None, verb == "verify")
        if verb == "merge" and len(rest) in (3, 4):
            return cmd_merge(*rest)
        if verb == "refresh" and len(rest) == 1:
            return work(rest[0], None, True, stale_only=True)
    except (OSError, ValueError) as e:
        print("REFUSED %s" % e)
        return 2
    print(
        "usage: generated_files.py verify|check <repo> [<path>] | merge <repo> <ours> <theirs> [<message>] | refresh <repo> | list",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
