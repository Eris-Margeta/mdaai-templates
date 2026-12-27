# githyg.py: unstages generated files and deals with a leftover git lock in a worktree.
# The landing programs call it; it can also be run by hand.
# Prevents generated files from being committed and a dead lock from blocking a landing.
import fcntl
import fnmatch
import json
import os
import sys
import subprocess
import time
from pathlib import Path

LOCK_AGE = 180
STALE_AGE = 600
DERIVED = (
    "state/cards/*.tsv",
    "state/cards/*.json",
    "state/cards/lanes/*",
    "state/main/*",
    "private/main/ENTRY*.md",
    "private/main/entry-*.json",
    "private/main/handover-notes.md",
    "state/fleet/drift*",
    "state/fleet/DRIFT.md",
    "state/autoland/inbox.offset",
    "state/lanes/queue.tsv",
    "state/packs/*",
    "state/owner/WAITING.md",
    "handoff/DAY-STATE.md",
)


def is_derived(path):
    return any(fnmatch.fnmatchcase(path, g) for g in DERIVED)


def staged_paths(repo):
    return [p for p in _git(repo, "diff", "--cached", "--name-only", "-z").split("\0") if p]


def unstage_derived(repo):
    staged = staged_paths(repo)
    der = [p for p in staged if is_derived(p)]
    other = [p for p in staged if not is_derived(p)]
    done = []
    if der:
        r = subprocess.run(
            ["git", "-C", str(repo), "reset", "-q", "--no-refresh", "--", *der],
            capture_output=True,
            stdin=subprocess.DEVNULL,
            timeout=60,
        )
        if r.returncode == 0:
            done = der
        else:
            other += der
    return done, other


def commit_lock_free(repo):
    try:
        fd = os.open(str(Path(repo) / ".git/mdaai-commit.lock"), os.O_RDWR | os.O_CREAT, 0o644)
    except OSError:
        return False
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def _reset_ok(cmd, **kw):
    try:
        return subprocess.run(cmd, **kw).returncode == 0
    except subprocess.TimeoutExpired:
        return False


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    ).stdout


def git_alive(repo):
    repo = os.path.realpath(repo)
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            if (p / "comm").read_text().strip() != "git":
                continue
            cwd = os.path.realpath(os.readlink(p / "cwd"))
        except OSError:
            continue
        if cwd == repo or cwd.startswith(repo + "/"):
            return True
    return False


def lock_lines(repo, now):
    lock = Path(repo) / ".git/index.lock"
    try:
        age = int(now - lock.stat().st_mtime)
    except OSError:
        return []
    if age < LOCK_AGE or git_alive(repo):
        return []
    try:
        lock.unlink()
    except OSError:
        return []
    return [f"GITLOCK {repo} removed age={age}"]


def _lock_holder(lock):
    try:
        st = os.stat(lock)
    except OSError:
        return False
    for p in Path("/proc").iterdir():
        if not p.name.isdigit():
            continue
        try:
            for fd in (p / "fd").iterdir():
                try:
                    s2 = os.stat(fd)
                except OSError:
                    continue
                if (s2.st_ino, s2.st_dev) == (st.st_ino, st.st_dev):
                    return True
        except OSError:
            continue
    return False


def _unit_active(unit):
    try:
        if "*" in unit:
            out = subprocess.run(
                [
                    "systemctl",
                    "--user",
                    "list-units",
                    "--state=active",
                    "--no-legend",
                    "--plain",
                    unit,
                ],
                capture_output=True,
                text=True,
                timeout=20,
                stdin=subprocess.DEVNULL,
            ).stdout
            return bool(out.strip())
        return (
            subprocess.run(
                ["systemctl", "--user", "is-active", "--quiet", unit],
                timeout=20,
                stdin=subprocess.DEVNULL,
            ).returncode
            == 0
        )
    except (OSError, subprocess.SubprocessError):
        return False


def card_lock(worktree, card, now=None, max_age=600, active=None):
    now = time.time() if now is None else now
    out = subprocess.run(
        ["git", "-C", str(worktree), "rev-parse", "--absolute-git-dir"],
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
    ).stdout.strip()
    lock = Path(out or str(worktree)) / "index.lock"
    try:
        age = int(now - lock.stat().st_mtime)
    except OSError:
        return "NONE", str(lock), 0
    if age < max_age:
        return "YOUNG", str(lock), age
    if _lock_holder(lock) or git_alive(worktree):
        return "HELD", str(lock), age
    act = active or _unit_active
    if (
        act("mdaai-w-%s.service" % card)
        or act("mdaai-bg-%s-*.service" % card)
        or act("mdaai-bg-%s.service" % card)
    ):
        return "LIVE", str(lock), age
    try:
        lock.unlink()
    except OSError:
        return "HELD", str(lock), age
    return "REMOVED", str(lock), age


def stale_paths(repo):
    out = []
    for path in _git(repo, "diff", "--cached", "--name-only", "-z").split("\0"):
        if not path:
            continue
        staged = _git(repo, "ls-files", "-s", "--", path).split()
        head = _git(repo, "rev-parse", "-q", "--verify", f"HEAD:{path}").strip()
        wt = Path(repo) / path
        work = _git(repo, "hash-object", "--", str(wt)).strip() if wt.is_file() else ""
        if len(staged) >= 2 and staged[1] != head and staged[1] != work:
            out.append(path)
    return out


def unstage_derived_only(repo, paths):
    if _reset_ok(
        ["git", "-C", str(repo), "reset", "-q", "--no-refresh", "--", *paths],
        capture_output=True,
        stdin=subprocess.DEVNULL,
        timeout=20,
    ):
        return list(paths)
    return []


def index_lines(repo, now):
    seenf = Path(repo) / ".git/githyg-seen.json"
    try:
        seen = json.loads(seenf.read_text())
    except (OSError, ValueError):
        seen = {}
    cur = stale_paths(repo)
    seen = {p: seen.get(p, now) for p in cur}
    tmp = seenf.with_suffix(".tmp")
    tmp.write_text(json.dumps(seen))
    os.replace(tmp, seenf)
    old = sorted(p for p, t in seen.items() if now - t >= STALE_AGE)
    out = []
    fixed = []
    if old and not git_alive(repo):
        der = [p for p in old if is_derived(p)]
        if der and commit_lock_free(repo):
            fixed += [p for p in der if p in unstage_derived_only(repo, der)]
        for path in [p for p in old if p not in fixed]:
            head = _git(repo, "rev-parse", "-q", "--verify", f"HEAD:{path}").strip()
            wt = Path(repo) / path
            work = _git(repo, "hash-object", "--", str(wt)).strip() if wt.is_file() else ""
            if (
                head
                and work == head
                and _reset_ok(
                    ["git", "-C", str(repo), "reset", "-q", "--no-refresh", "--", path],
                    capture_output=True,
                    stdin=subprocess.DEVNULL,
                    timeout=20,
                )
            ):
                fixed.append(path)
    if fixed:
        out.append("GITSTALEINDEX repaired " + " ".join(fixed)[:280])
    rest = [p for p in old if p not in fixed]
    if rest:
        out.append("GITSTALEINDEX " + " ".join(rest)[:300])
    return out


def lines(repos, now=None, index_repo=None):
    now = time.time() if now is None else now
    out = []
    for r in repos:
        if (Path(r) / ".git").is_dir():
            out += lock_lines(r, now)
    if index_repo and (Path(index_repo) / ".git").is_dir():
        out += index_lines(index_repo, now)
    return out


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "unstage-derived":
        done, other = unstage_derived(sys.argv[2])
        if done:
            print("UNSTAGED " + " ".join(done))
        if other:
            print("STALEINDEX " + " ".join(other))
            sys.exit(3)
        sys.exit(0)
    if len(sys.argv) >= 4 and sys.argv[1] == "gitlock":
        ma = 600
        if "--max-age" in sys.argv:
            ma = int(sys.argv[sys.argv.index("--max-age") + 1])
        st, lp, ag = card_lock(sys.argv[2], sys.argv[3], max_age=ma)
        print("%s %s age=%d" % (st, lp, ag))
        sys.exit(0 if st in ("REMOVED", "NONE") else 1)
    print(
        "usage: githyg.py unstage-derived <repo> | gitlock <worktree> <card> [--max-age S]",
        file=sys.stderr,
    )
    sys.exit(2)
