# caches.py: trims tool and build caches that grew over their size limit, oldest entries first.
# A plugin of the cleanup tool; it leaves a cache alone while its tool is busy.
# Without it, caches fill the disk, or a manual wipe breaks a build that is running.
import glob
import json
import os
import re
import shutil
import subprocess
import time

from gc_plugins import Candidate

NAME = "caches"
WALK_LIMIT = 500000
YOUNG_H = 24
G = 1e9


def _home():
    return os.path.expanduser("~")


def _subdirs(base, skip=()):
    try:
        return sorted(
            os.path.join(base, n)
            for n in os.listdir(base)
            if n not in skip
            and os.path.isdir(os.path.join(base, n))
            and not os.path.islink(os.path.join(base, n))
        )
    except OSError:
        return []


def _caps():
    h = _home()
    j = os.path.join
    h1 = {
        j(h, ".cache", n): 8
        for n in ("bun", "pnpm", "npm", "uv", "pip", "go-build", "puppeteer", "sccache")
    }
    h1[j(h, ".cache", "ms-playwright")] = 20
    h1[j(h, ".cargo", "registry", "cache")] = 5
    h1[j(h, ".gradle", "caches")] = 10
    for d in _subdirs("/opt/mdaai/work/cache", skip=("acceptor",)):
        h1[d] = 10
    h3 = {j(h, ".gradle", "caches"): 5}
    return {"host-main": h1, "host-b": {j(h, ".cache"): 5}, "host-c": h3}


_CAPS = _caps()


def _roots(m):
    return [r for r in sorted(_CAPS.get(m, {})) if os.path.isdir(r)]


DEFAULTS = {
    "mode": "dry",
    "min_age_h": YOUNG_H,
    "cap_g": None,
    "max_g": 200,
    "norow_h": 0,
    "roots": {m: _roots(m) for m in ("host-main", "host-b", "host-c")},
    "caps": _CAPS,
    "machine": {"host-main": {"mode": "apply"}, "host-c": {"mode": "apply"}},
}


def _cap_for(ctx, root):
    c = ctx.cfg.get("caps", {}).get(ctx.machine, {}).get(root)
    if c is None:
        c = ctx.cfg.get("default_cap_g")
    try:
        c = float(c)
    except (TypeError, ValueError):
        raise ValueError("cap for %s missing/invalid (%r)" % (root, c))
    if not c > 0:
        raise ValueError("cap_g for %s must be > 0 (got %r)" % (root, c))
    return c


def _disk(st):
    return st.st_blocks * 512


def _walk(path, limit=WALK_LIMIT):
    st = os.lstat(path)
    newest = (
        st.st_mtime
        if os.path.isdir(path) and not os.path.islink(path)
        else max(st.st_atime, st.st_mtime)
    )
    size = 0 if os.path.isdir(path) and not os.path.islink(path) else _disk(st)
    n = 0
    stack = [path] if os.path.isdir(path) and not os.path.islink(path) else []
    while stack:
        d = stack.pop()
        with os.scandir(d) as it:
            for e in it:
                n += 1
                if n > limit:
                    raise OverflowError("more than %d files" % limit)
                s = e.stat(follow_symlinks=False)
                isd = e.is_dir(follow_symlinks=False)
                newest = max(newest, s.st_mtime) if isd else max(newest, s.st_atime, s.st_mtime)
                if not isd:
                    size += _disk(s)
                if isd:
                    stack.append(e.path)
    return size, newest


_TOOL = re.compile(
    r"gradle|cargo|rustc|bun|pnpm|npm|node|yarn|uv |pip|go |sccache|java|python|playwright|chrom|firefox|webkit"
)


def _procs():
    root = os.environ.get("GC_PROC_ROOT") or "/proc"
    me = str(os.getpid()) if root == "/proc" else None
    out = []
    uid = os.getuid()
    for pid in os.listdir(root):
        if not pid.isdigit() or pid == me:
            continue
        pd = os.path.join(root, pid)
        try:
            if os.stat(pd).st_uid != uid and not os.environ.get("GC_PROC_ROOT"):
                continue
        except OSError:
            continue
        try:
            cmd = (
                open(os.path.join(pd, "cmdline"), "rb")
                .read()
                .replace(b"\0", b" ")
                .decode("utf-8", "replace")
            )
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            cmd = ""
        out.append(cmd)
        try:
            out.append(os.path.realpath(os.readlink(os.path.join(pd, "cwd"))))
            fd = os.path.join(pd, "fd")
            for n in os.listdir(fd):
                try:
                    out.append(os.readlink(os.path.join(fd, n)))
                except (FileNotFoundError, ProcessLookupError):
                    pass
        except (FileNotFoundError, ProcessLookupError):
            continue
        except PermissionError:
            if _TOOL.search(cmd) or not cmd:
                raise
    return out


def _in_use(targets, path):
    base = os.path.realpath(path)
    for t in targets:
        if t == base or t.startswith(base + os.sep) or path in t or base in t:
            return True
    return False


_KIND_TOOLS = {
    "go": ("go",),
    "cargo": ("cargo", "rustc"),
}


def _cache_kind(path):
    parts = [p.lower() for p in os.path.normpath(path).split(os.sep) if p]
    base = parts[-1] if parts else ""
    if base == "go-build" or "go-build" in parts:
        return "go"
    if (
        ".cargo" in parts
        or base == "cargo"
        or base.startswith("cargo-")
        or base.startswith("cargo_")
    ):
        return "cargo"
    return None


def _tool_from_proc(cmdline_bytes, comm_text=""):
    parts = [p for p in cmdline_bytes.split(b"\0") if p]
    exe = ""
    if parts:
        first = parts[0].decode("utf-8", "replace").strip()
        exe = first.split()[0] if first else ""
    base = os.path.basename(exe) if exe else ""
    if not base and comm_text:
        base = comm_text.strip()
    if base == "go" or ("/go/pkg/tool/" in exe and base in ("compile", "link", "asm", "cgo")):
        return "go"
    if base == "cargo" or base.startswith("cargo-"):
        return "cargo"
    if base in ("rustc", "rustdoc"):
        return "rustc"
    return None


def live_tool_procs(proc_root=None):
    root = proc_root or os.environ.get("GC_PROC_ROOT") or "/proc"
    found = {}
    if os.path.isdir(root):
        me = str(os.getpid()) if root == "/proc" else None
        for pid in os.listdir(root):
            if not pid.isdigit() or pid == me:
                continue
            pd = os.path.join(root, pid)
            raw = b""
            comm = ""
            try:
                with open(os.path.join(pd, "cmdline"), "rb") as f:
                    raw = f.read()
            except OSError:
                pass
            if not raw:
                try:
                    with open(
                        os.path.join(pd, "comm"), "r", encoding="utf-8", errors="replace"
                    ) as f:
                        comm = f.read()
                except OSError:
                    pass
            tool = _tool_from_proc(raw, comm)
            if tool:
                found.setdefault(tool, []).append(pid)
        return found
    if root != "/proc":
        return found
    try:
        r = subprocess.run(["ps", "-eo", "pid=,comm="], capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            me_s = str(os.getpid())
            for ln in r.stdout.splitlines():
                parts = ln.strip().split(None, 1)
                if len(parts) == 2 and parts[0].isdigit() and parts[0] != me_s:
                    tool = _tool_from_proc(parts[1].encode("utf-8", "replace"))
                    if tool:
                        found.setdefault(tool, []).append(parts[0])
    except OSError:
        pass
    return found


def _busy_reason(kind, live_tools):
    hits = []
    for t in _KIND_TOOLS.get(kind, ()):
        pids = live_tools.get(t)
        if pids:
            hits.append("%s(pid %s)" % (t, ",".join(sorted(pids)[:3])))
    if not hits:
        return None
    return "live %s process" % " ".join(hits)


_KIND = re.compile(r"^(.*?)[-_]?(\d+)$")


def _pw_pins_file():
    env = os.environ.get("GC_PLAYWRIGHT_PINS")
    if env is not None:
        return env
    root = os.environ.get("MDAAI_ROOT") or os.path.dirname(
        os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    )
    return os.path.join(root, "state", "rules", "GC-PLAYWRIGHT-PINS")


def _pw_dirs_from_json(path):
    out = set()
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return out
    if not isinstance(data, dict):
        return out
    browsers = data.get("browsers")
    if not isinstance(browsers, list):
        return out
    for b in browsers:
        if not isinstance(b, dict):
            continue
        name = b.get("name")
        if not isinstance(name, str) or not name:
            continue
        dir_prefix = name.replace("-", "_")
        revs = []
        rev = b.get("revision")
        if rev is not None and str(rev).strip():
            revs.append(str(rev).strip())
        overrides = b.get("revisionOverrides")
        if isinstance(overrides, dict):
            for ov in overrides.values():
                if ov is not None and str(ov).strip():
                    revs.append(str(ov).strip())
        for r in revs:
            out.add("%s-%s" % (dir_prefix, r))
    return out


def _pw_pinned(pins_file=None):
    path = _pw_pins_file() if pins_file is None else pins_file
    if not path:
        return set()
    try:
        with open(path, "r", encoding="utf-8") as f:
            lines = f.read().splitlines()
    except OSError:
        return set()
    pinned = set()
    for raw in lines:
        ln = raw.strip()
        if not ln or ln.startswith("#"):
            continue
        checkout = os.path.expanduser(ln)
        direct = os.path.join(checkout, "node_modules", "playwright-core", "browsers.json")
        if os.path.isfile(direct):
            pinned.update(_pw_dirs_from_json(direct))
        pnpm_glob = os.path.join(
            checkout,
            "node_modules",
            ".pnpm",
            "playwright-core@*",
            "node_modules",
            "playwright-core",
            "browsers.json",
        )
        for p in glob.glob(pnpm_glob):
            if os.path.isfile(p):
                pinned.update(_pw_dirs_from_json(p))
    return pinned


def _pw_old(entries, pinned=None):
    if pinned is None:
        pinned = _pw_pinned()
    kinds = {}
    for n in entries:
        m = _KIND.match(n)
        if m:
            kinds.setdefault(m.group(1), []).append((int(m.group(2)), n))
    old = set()
    for lst in kinds.values():
        lst.sort()
        old.update(n for _, n in lst[:-1] if n not in pinned)
    return old


def plan(ctx):
    cands = []
    caps = [(root, _cap_for(ctx, root) * G) for root in ctx.roots]
    try:
        targets = _procs()
    except PermissionError as e:
        for root, _ in caps:
            ctx.keep("PERM", root, "unreadable proc: %s" % (e.filename or "/proc"))
        return cands
    live_tools = live_tool_procs()
    now = ctx.now
    for root, cap in caps:
        rkind = _cache_kind(root)
        if rkind:
            busy = _busy_reason(rkind, live_tools)
            if busy:
                ctx.keep("SKIP-BUSY", root, busy)
                continue
        ents = []
        try:
            names = sorted(os.listdir(root))
        except FileNotFoundError:
            ctx.keep("GONE", root, "vanished")
            continue
        except PermissionError as e:
            ctx.keep("PERM", root, "unreadable: %s" % (e.filename or root))
            continue
        for n in names:
            p = os.path.join(root, n)
            if os.path.islink(p):
                ctx.keep("SYMLINK", p)
                continue
            if not os.path.isdir(p):
                ctx.keep("FILE", p, "loose file at cache top level")
                continue
            if not rkind:
                ekind = _cache_kind(p)
                if ekind:
                    busy = _busy_reason(ekind, live_tools)
                    if busy:
                        ctx.keep("SKIP-BUSY", p, busy)
                        continue
            try:
                size, newest = _walk(p)
            except FileNotFoundError:
                ctx.keep("GONE", p, "vanished")
                continue
            except PermissionError as e:
                ctx.keep("PERM", p, "unreadable: %s" % (e.filename or p))
                continue
            except Exception as e:
                ctx.keep("CHECK", p, "walk: %r" % (e,))
                size, newest = 0, now
            ents.append([n, p, size, newest])
        total = sum(e[2] for e in ents)
        if not ents:
            continue
        ents.sort(key=lambda e: (e[3], e[0]))
        newest_name = ents[-1][0]
        pw_pinned = _pw_pinned() if os.path.basename(root) == "ms-playwright" else set()
        pw = (
            _pw_old([e[0] for e in ents], pinned=pw_pinned)
            if os.path.basename(root) == "ms-playwright"
            else set()
        )
        young = now - YOUNG_H * 3600
        order = [e for e in ents if e[0] in pw] + [e for e in ents if e[0] not in pw]
        sel = []
        for n, p, size, newest in order:
            if n not in pw and total <= cap:
                break
            if n in pw_pinned:
                ctx.keep("PIN", p, "playwright pin")
                continue
            if n == newest_name:
                ctx.keep("NEWEST", p)
                continue
            if newest > young:
                ctx.keep("YOUNG", p, "touched < %dh" % YOUNG_H)
                continue
            if _in_use(targets, p):
                ctx.keep("OPEN", p, "open/cwd/argv of a process")
                continue
            sel.append((n, p, size))
            total -= size
        if total > cap and os.path.basename(root) != "ms-playwright":
            ctx._emit(
                "WARN",
                ctx.cat,
                root,
                detail="cap %gG not reachable: %.1fG kept (young/active)" % (cap / G, total / G),
            )
        for i, (n, p, size) in enumerate(sel):
            cands.append(
                Candidate(
                    p,
                    reason="LRU %s over cap %gG" % (os.path.basename(root), cap / G)
                    if n not in pw
                    else "older browser build",
                    root=root,
                    cap=cap,
                    last=(i == len(sel) - 1),
                )
            )
    return cands


def _cache_busy_check(keeper, cand, cfg):
    kind = _cache_kind(cand.meta.get("root") or cand.path) or _cache_kind(cand.path)
    if not kind:
        return None
    busy = _busy_reason(kind, live_tool_procs())
    if busy:
        return ("SKIP-BUSY", busy)
    return None


EXTRA_CHECKS = [_cache_busy_check]


def act(ctx, cand):
    if os.path.islink(cand.path):
        os.unlink(cand.path)
    elif os.path.isdir(cand.path):
        shutil.rmtree(cand.path)
    else:
        os.unlink(cand.path)
