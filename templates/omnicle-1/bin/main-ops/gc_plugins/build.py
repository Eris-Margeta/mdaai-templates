# build.py: finds old build output and caches that are idle and not in use.
# The cleanup program loads it and decides what to remove.
# Prevents a full disk without deleting a build that is still running.
import fnmatch
import os
import stat
import subprocess

from gc_plugins import Candidate
from gc_plugins import caches as C
from gc_plugins import keep as K

NAME = "build"
DEFAULTS = {
    "mode": "dry",
    "min_age_h": 72,
    "cap_g": 30,
    "max_g": 200,
    "idle_h": 168,
    "inc_h": 72,
    "dep_h": 168,
    "shared_cap_g": 15,
    "shared": "ctarget-*,cargo-target",
    "kinds": "",
    "skip_dirs": "jobtmp,tmp,tools",
    "wide_n": 2000,
    "roots": {
        "host-main": ["/opt/mdaai/work"],
        "mac": ["/Users/user/build", "/Users/user/MDAAI-HQ"],
    },
    "machine": {
        "host-main": {"mode": "apply"},
        "mac": {"kinds": ".build,DerivedData"},
    },
}

MAX_DEPTH = 5
BASE_KINDS = ("target", "node_modules", ".turbo", ".next", "dist")
LOCKS = (
    "package-lock.json",
    "npm-shrinkwrap.json",
    "pnpm-lock.yaml",
    "yarn.lock",
    "bun.lockb",
    "bun.lock",
)
_orig_newest = K.newest_mtime


def _newest_any(d, cutoff):
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode):
        return st.st_mtime
    return _orig_newest(d, cutoff)


_orig_find_git = K.find_git


def _find_git_any(d, depth=4):
    return _orig_find_git(d, depth) if os.path.isdir(d) and not os.path.islink(d) else []


if K.newest_mtime is _orig_newest:
    K.newest_mtime = _newest_any
    K.find_git = _find_git_any

NOCARD = "~nocard~"
SKIP = {".git", "_cache"}
IDLE_MAX_ENTRIES = 300000


def _kinds(cfg):
    return set(BASE_KINDS) | set(
        x.strip() for x in str(cfg.get("kinds") or "").split(",") if x.strip()
    )


def _hours(cfg, key, minimum=2):
    v = float(cfg[key])
    if v < minimum:
        raise ValueError("%s=%s below %s" % (key, cfg[key], minimum))
    return v


def _fail(ctx, path, msg):
    ctx._emit("ERROR", ctx.cat, path, detail=msg)
    ctx.keep("CHECK", path, msg)


def _has_lock(start, root):
    d = start
    while True:
        if any(os.path.isfile(os.path.join(d, l)) for l in LOCKS):
            return True
        if os.path.realpath(d) == os.path.realpath(root) or os.path.dirname(d) == d:
            return False
        d = os.path.dirname(d)


def _repo_root(start, root):
    d = start
    while True:
        if os.path.lexists(os.path.join(d, ".git")):
            return d
        if os.path.realpath(d) == os.path.realpath(root) or os.path.dirname(d) == d:
            return None
        d = os.path.dirname(d)


def _git(args, cwd):
    r = subprocess.run(["git", "-C", cwd] + args, capture_output=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError("git %s rc=%d" % (" ".join(args[:2]), r.returncode))
    return r.stdout


def _idle_newest(d, skip_names, cutoff):
    st = os.lstat(d)
    best = st.st_mtime
    for g in ("HEAD", "index", "FETCH_HEAD", "logs/HEAD"):
        try:
            best = (
                max(best, os.lstat(os.path.join(d, ".git", g)).st_mtime)
                if os.path.isdir(os.path.join(d, ".git"))
                else best
            )
        except FileNotFoundError:
            pass
    if best > cutoff:
        return best
    dev = st.st_dev
    stack = [d]
    n = 0
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for e in it:
                n += 1
                if n > IDLE_MAX_ENTRIES:
                    raise RuntimeError("tree too big (> %d entries)" % IDLE_MAX_ENTRIES)
                if e.name in skip_names:
                    continue
                s = e.stat(follow_symlinks=False)
                if s.st_mtime > best:
                    best = s.st_mtime
                    if best > cutoff:
                        return best
                if stat.S_ISDIR(s.st_mode) and s.st_dev == dev:
                    stack.append(e.path)
    return best


def _busy(d, only=None):
    proc_root = os.environ.get("GC_PROC_ROOT") or "/proc"
    if not os.path.isdir(proc_root) or (proc_root == "/proc" and not os.path.isdir("/proc/self")):
        raise RuntimeError("no /proc: cannot prove the target dir idle")
    base = os.path.realpath(d)
    me = os.getpid() if proc_root == "/proc" else None
    uid = os.getuid()
    for pid in os.listdir(proc_root):
        if not pid.isdigit() or (me is not None and int(pid) == me):
            continue
        if only is not None and pid not in only:
            continue
        try:
            if proc_root == "/proc" and os.stat(os.path.join(proc_root, pid)).st_uid != uid:
                continue
            for what, fn in (("env", "environ"), ("cwd", "cwd"), ("cmd", "cmdline")):
                p = os.path.join(proc_root, pid, fn)
                if fn == "cwd":
                    if proc_root != "/proc" and not os.path.lexists(p):
                        continue
                    vals = [os.readlink(p)]
                else:
                    if proc_root != "/proc" and not os.path.exists(p):
                        continue
                    with open(p, "rb") as f:
                        raw = f.read().decode("utf-8", "replace")
                    vals = (
                        [x for x in raw.split("\0") if x.startswith("CARGO_TARGET_DIR=")]
                        if fn == "environ"
                        else [raw]
                    )
                for v in vals:
                    v = v.split("=", 1)[1] if v.startswith("CARGO_TARGET_DIR=") else v
                    if fn == "cmdline":
                        if base in v or d in v:
                            return "cmdline pid %s" % pid
                    elif K._under(os.path.realpath(v), base):
                        return "%s pid %s" % (what, pid)
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            try:
                with open(os.path.join(proc_root, pid, "cmdline"), "rb") as f:
                    cl = f.read().decode("utf-8", "replace")
            except OSError:
                raise RuntimeError("pid %s unreadable" % pid)
            if any(
                w in cl
                for w in ("cargo", "rustc", "build-script", "build_script", "cc ", "clang", "link")
            ):
                raise RuntimeError("pid %s (%s) unreadable" % (pid, cl[:40]))
    return None


def _cargo_using(d):
    live = C.live_tool_procs()
    pids = set(live.get("cargo", ())) | set(live.get("rustc", ()))
    if not pids:
        return None
    hit = _busy(d, only=pids)
    if not hit:
        return None
    pid = hit.rsplit(" ", 1)[-1]
    tool = "cargo" if pid in live.get("cargo", ()) else "rustc"
    return "live %s process using target (%s)" % (tool, hit)


def _shared_plan(ctx, d, cands):
    cfg = ctx.cfg
    try:
        live = _cargo_using(d)
        reason = None if live else _busy(d)
    except Exception as e:
        _fail(ctx, d, "proc scan: %r" % (e,))
        return
    if live:
        ctx.keep("SKIP-BUSY", d, live)
        return
    if reason:
        ctx.keep("ACTIVE", d, reason)
        return
    cap = float(cfg["shared_cap_g"])
    if cap <= 0:
        raise ValueError("shared_cap_g must be > 0")
    total = K.tree_size(d)[0]
    excess = total - cap * 1e9
    if excess <= 0:
        return
    inc_cut = ctx.now - _hours(cfg, "inc_h") * 3600
    dep_cut = ctx.now - _hours(cfg, "dep_h") * 3600
    inc, dep = [], []
    base = d.rstrip(os.sep).count(os.sep)
    for dp, dns, _ in os.walk(d, followlinks=False):
        depth = dp.count(os.sep) - base
        keepdirs = []
        for n in dns:
            full = os.path.join(dp, n)
            if os.path.islink(full):
                continue
            kind = (
                "inc"
                if n == "incremental"
                else "dep"
                if n in ("deps", "build") and depth >= 1
                else None
            )
            if kind:
                bucket, cut = (inc, inc_cut) if kind == "inc" else (dep, dep_cut)
                for ent in sorted(os.listdir(full)):
                    p = os.path.join(full, ent)
                    mt = K.newest_mtime(p, cut)
                    if mt <= cut:
                        bucket.append((mt, K.tree_size(p)[0], p, kind + "/" + n))
            elif n not in (".fingerprint", ".git") and depth < 3:
                keepdirs.append(n)
        dns[:] = keepdirs
    for bucket in (inc, dep):
        for mt, sz, p, tag in sorted(bucket):
            if excess <= 0:
                break
            cands.append(
                Candidate(
                    p,
                    bytes=sz,
                    reason="shared cargo target trim (%s untouched, dir %.1fG > cap %gG)"
                    % (tag, total / 1e9, cap),
                    card_ids=[NOCARD],
                    cargo_cache=True,
                    shared_dir=d,
                )
            )
            excess -= sz


def plan(ctx):
    cfg = ctx.cfg
    idle_cut = ctx.now - _hours(cfg, "idle_h") * 3600
    kinds = _kinds(cfg)
    shared = [x.strip() for x in str(cfg.get("shared") or "").split(",") if x.strip()]
    skips = set(x.strip() for x in str(cfg.get("skip_dirs") or "").split(",") if x.strip())
    skip_names = kinds | SKIP
    cands = []
    idle_cache = {}
    live_cache = {}
    led = ctx.keeper.led
    for root in ctx.roots:
        root = root.rstrip(os.sep) or root
        rdev = os.lstat(root).st_dev
        rbase = root.count(os.sep)
        for dp, dns, _ in os.walk(root, followlinks=False):
            depth = dp.count(os.sep) - rbase
            keep = []
            if len(dns) > int(cfg["wide_n"]):
                ctx.keep("WIDE", dp, "%d subdirs, not walked" % len(dns))
                dns[:] = []
                continue
            for n in sorted(dns):
                full = os.path.join(dp, n)
                if n in SKIP or n in skips:
                    continue
                if any(fnmatch.fnmatch(n, pat) for pat in shared) and not os.path.islink(full):
                    if os.path.isfile(os.path.join(full, "CACHEDIR.TAG")) or os.path.isfile(
                        os.path.join(full, ".rustc_info.json")
                    ):
                        try:
                            _shared_plan(ctx, full, cands)
                        except Exception as e:
                            if isinstance(e, ValueError):
                                raise
                            _fail(ctx, full, "shared plan: %r" % (e,))
                    continue
                if n in kinds:
                    if depth + 1 <= MAX_DEPTH:
                        try:
                            _artefact(
                                ctx,
                                root,
                                dp,
                                n,
                                full,
                                cands,
                                idle_cut,
                                idle_cache,
                                live_cache,
                                skip_names,
                                led,
                            )
                        except Exception as e:
                            if isinstance(e, ValueError):
                                raise
                            _fail(ctx, full, "%r" % (e,))
                    continue
                try:
                    if os.path.islink(full) or os.lstat(full).st_dev != rdev:
                        continue
                except OSError:
                    continue
                if depth + 1 < MAX_DEPTH:
                    keep.append(n)
            dns[:] = keep
    return cands


def _artefact(
    ctx, root, parent, name, path, cands, idle_cut, idle_cache, live_cache, skip_names, led
):
    if os.path.islink(path):
        ctx.keep("SYMLINK", path)
        return
    has = lambda f: os.path.isfile(os.path.join(parent, f))
    if name == "target":
        if not (
            os.path.isfile(os.path.join(path, "CACHEDIR.TAG"))
            or os.path.isfile(os.path.join(path, ".rustc_info.json"))
        ):
            return
    elif name == "node_modules":
        if not has("package.json"):
            return
    elif name == ".build":
        if not has("Package.swift"):
            return
    elif name == "DerivedData":
        pass
    else:
        if not has("package.json") or not _has_lock(parent, root):
            return
    repo = _repo_root(parent, root)
    if name == "dist" and repo is None:
        ctx.keep("NOGIT", path, "dist outside a git repo: tracked state unknown")
        return
    if repo is not None and name in ("dist", ".next", ".turbo"):
        if _git(["ls-files", "-z", "--", os.path.relpath(path, repo)], repo)[:1]:
            ctx.keep("GIT-TRACKED", path)
            return
    idle_dir = repo or parent
    if idle_dir not in idle_cache:
        idle_cache[idle_dir] = _idle_newest(idle_dir, skip_names, idle_cut) > idle_cut
    if idle_cache[idle_dir]:
        ctx.keep("PARENT-YOUNG", path, "source in %s newer than idle_h" % idle_dir)
        return
    rel = os.path.relpath(parent, root).split(os.sep) + os.path.basename(root).split(os.sep)
    ids = set()
    for comp in rel + [os.path.basename(idle_dir)]:
        ids |= set(i for i in K.card_ids(comp, led) if i in led)
    if repo is not None and os.path.isfile(os.path.join(repo, ".git")):
        if repo not in live_cache:
            listed = [
                ln.split(" ", 1)[1]
                for ln in _git(["worktree", "list", "--porcelain"], repo)
                .decode("utf-8", "replace")
                .splitlines()
                if ln.startswith("worktree ")
            ]
            live_cache[repo] = os.path.realpath(repo) in [os.path.realpath(x) for x in listed]
        done = ids and all(led[i][0] in K.TERMINAL for i in ids)
        if not done:
            ctx.keep(
                "LIVE-WORKTREE",
                path,
                "linked worktree, card not terminal"
                + ("" if live_cache[repo] else " (not listed)"),
            )
            return
    cands.append(
        Candidate(
            path,
            reason="stale %s (owner idle > %gh)" % (name, float(ctx.cfg["idle_h"])),
            card_ids=sorted(ids) or [NOCARD],
            owner=idle_dir,
        )
    )


def _owner_busy(keeper, cand, cfg):
    owner = cand.meta.get("owner")
    if not owner:
        return None
    base = os.path.realpath(owner)
    cwds, cmds = keeper.procs()
    if any(K._under(c, base) for c in cwds):
        return ("ACTIVE", "cwd in owner repo")
    if any(base in c or owner in c for c in cmds):
        return ("ACTIVE", "cmdline names owner repo")
    return None


def _cargo_busy_check(keeper, cand, cfg):
    if not cand.meta.get("cargo_cache"):
        return None
    busy = _cargo_using(cand.meta.get("shared_dir") or cand.path)
    if busy:
        return ("SKIP-BUSY", busy)
    return None


EXTRA_CHECKS = [_owner_busy, _cargo_busy_check]
