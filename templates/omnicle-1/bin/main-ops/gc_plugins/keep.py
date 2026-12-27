# keep.py: decides what cleanup must never delete: secrets, data, backups, work in use.
# Used by the gc cleanup tool and its plugins before anything is removed.
# Without it, a cleanup can erase something that cannot be rebuilt.
import os
import re
import stat
import subprocess
import sys
import time

try:
    import wtcap_lib as _L
except Exception:
    _L = None

TERMINAL = set(_L.TERMINAL) if _L else {"LANDED", "ABANDONED", "SUPERSEDED", "DONE", "OLD", "DIDNT"}
MAX_ENTRIES = 5000000
SNAP_TTL = 20.0


def _under(p, base):
    return p == base or p.startswith(base.rstrip(os.sep) + os.sep)


def never_dirs():
    h = os.path.expanduser("~")
    j = os.path.join
    return [
        "/opt/mdaai/data", "/opt/mdaai/hq",
        "/etc",
        "/usr",
        "/bin",
        "/sbin",
        "/boot",
        "/lib",
        "/lib64",
        "/var/lib/docker/volumes",
        "/var/lib/vz/dump",
        "/var/lib/postgresql",
        "/var/lib/mysql",
        "/var/lib/dokploy", "/var/lib/libvirt", "/var/lib/lxd", "/data/coolify",
        "/etc/dokploy", "/etc/dokku", "/etc/coolify",
        "/opt/mdaai/archive",
        "/Applications/Xcode.app",
        j(h, ".ssh"),
        j(h, ".secrets"),
        j(h, ".config", "mdaai"),
        j(h, ".gnupg"),
        j(h, "Desktop"),
        j(h, "Documents"),
        j(h, "Downloads"),
        j(h, "Library"),
        j(h, ".rustup"),
        j(h, ".nvm"),
        j(h, ".bun", "bin"),
        j(h, ".cargo", "bin"),
        j(h, "android-sdk"),
        j(h, "android-cache"),
        j(h, "Library", "Keychains"),
    ]


NEVER_COMPONENTS = {
    "deliverables",
    "xcode.app",
    "android-sdk",
    "android-cache",
    "pgdata",
    "dokploy",
    "coolify",
    "dokku",
    "keychains",
    ".ssh",
    ".gnupg",
}
NEVER_SUBSTR = ("backup", "archive")


def never(path, allow=()):
    p = os.path.realpath(path)
    low = p.lower()
    parts = [x for x in p.split(os.sep) if x]
    if len(parts) < 3:
        return "too shallow"
    base = os.path.basename(low)
    if (
        base.endswith((".db", ".sql", ".dump", ".p8", ".env"))
        or ".sqlite" in base
        or ".db-" in base
        or base == ".env"
    ):
        return "data/secret file name"
    for s in NEVER_SUBSTR:
        if s in low:
            return "path contains '%s'" % s
    for c in parts:
        if c.lower() in NEVER_COMPONENTS:
            return "component %s" % c
    allow = [os.path.realpath(a) for a in allow]
    for n in never_dirs():
        n = os.path.realpath(n)
        if _under(p, n):
            if any(_under(p, a) and _under(a, n) for a in allow):
                continue
            return "inside %s" % n
        if _under(n, p):
            return "contains %s" % n
    return None


def card_ids(name, led):
    ids = {name.split(".")[0]}
    best = ""
    for cid in led:
        if name.startswith(cid) and len(cid) > len(best):
            if len(name) == len(cid) or name[len(cid)] in ".-_":
                best = cid
    if best:
        ids.add(best)
    return ids


def newest_mtime(d, cutoff):
    st = os.lstat(d)
    best = st.st_mtime
    if best > cutoff or not stat.S_ISDIR(st.st_mode):
        return best
    dev = st.st_dev
    stack = [d]
    n = 0
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for e in it:
                n += 1
                if n > MAX_ENTRIES:
                    raise RuntimeError("tree too big (> %d entries)" % MAX_ENTRIES)
                s = e.stat(follow_symlinks=False)
                if s.st_mtime > best:
                    best = s.st_mtime
                    if best > cutoff:
                        return best
                if stat.S_ISDIR(s.st_mode) and s.st_dev == dev:
                    stack.append(e.path)
    return best


def tree_size(d):
    st = os.lstat(d)
    total = st.st_blocks * 512
    if not stat.S_ISDIR(st.st_mode):
        return total, False
    dev = st.st_dev
    mount = False
    stack = [d]
    n = 0
    while stack:
        cur = stack.pop()
        with os.scandir(cur) as it:
            for e in it:
                n += 1
                if n > MAX_ENTRIES:
                    raise RuntimeError("tree too big (> %d entries)" % MAX_ENTRIES)
                s = e.stat(follow_symlinks=False)
                total += s.st_blocks * 512
                if stat.S_ISDIR(s.st_mode):
                    if s.st_dev != dev:
                        mount = True
                    else:
                        stack.append(e.path)
    return total, mount


def find_git(d, depth=4):
    base = str(d).rstrip(os.sep).count(os.sep)
    out = []
    for dp, dns, fns in os.walk(d, followlinks=False, onerror=_raise):
        if ".git" in dns or ".git" in fns:
            out.append(dp)
        if dp.count(os.sep) - base >= depth - 1:
            dns[:] = []
    return out


def _raise(e):
    raise e


def git_state(repo):
    try:
        r = subprocess.run(
            ["git", "-C", repo, "log", "--branches", "--not", "--remotes", "-n1", "--oneline"],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if r.returncode != 0:
            return "unknown"
        if r.stdout.strip():
            return "unpushed"
        r = subprocess.run(
            ["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True, timeout=30
        )
        if r.returncode != 0:
            return "unknown"
        return "dirty" if r.stdout.strip() else "clean"
    except Exception:
        return "unknown"


def collect_ledger():
    if _L:
        return {k: [v[0], v[1]] for k, v in _L.ledger().items()}
    p = os.environ.get("CARD_LEDGER") or os.path.join(
        os.environ.get("MDAAI_ROOT", "."), "state/cards/LEDGER.tsv"
    )
    out = {}
    try:
        for ln in open(p).read().splitlines():
            f = ln.split("\t")
            if len(f) >= 3 and not ln.startswith("#") and f[0] != "id":
                t = 0.0
                for n, u in re.findall(r"(\d+)([dhms])", f[2]):
                    t += int(n) * {"d": 24, "h": 1, "m": 1 / 60.0, "s": 1 / 3600.0}[u]
                out[f[0]] = [f[1], t]
    except OSError:
        pass
    return out


def collect_blob():
    fake = os.environ.get("GC_UNITS")
    if fake is not None:
        return fake, None
    try:
        r = subprocess.run(
            [
                "systemctl",
                "--user",
                "list-units",
                "--state=active,activating",
                "--plain",
                "--no-legend",
                "--no-pager",
                "mdaai-*",
            ],
            capture_output=True,
            text=True,
            timeout=60,
        )
        if r.returncode:
            return "", "systemctl list-units rc=%d: %s" % (r.returncode, r.stderr.strip()[:100])
        units = [ln.split()[0] for ln in r.stdout.splitlines() if ln.split()]
        if not units:
            return "", None
        if _L:
            return _L.active_blob(units), None
        return "\n".join(units), None
    except Exception as e:
        return "", "units: %r" % (e,)


_PATH_RE = re.compile(r"/(?:[\w.@+%:=-]+/)*[\w.@+%:=-]+")
_RT_FILE_MAX = 512 * 1024


def _scan_file(fp, out):
    try:
        if os.path.getsize(fp) > _RT_FILE_MAX:
            return
        with open(fp, "rb") as f:
            txt = f.read().decode("utf-8", "replace")
    except OSError:
        return
    for m in _PATH_RE.findall(txt):
        if m.count("/") >= 3:
            out.add(m)


def runtime_paths(root=None, home=None):
    root = (
        root
        or os.environ.get("MDAAI_ROOT")
        or os.path.abspath(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "..")
        )
    )
    home = home or os.path.expanduser("~")
    files = []
    for d in (os.path.join(root, "bin"), os.path.join(root, "bin", "main-ops")):
        try:
            files += [e.path for e in os.scandir(d) if e.is_file()]
        except OSError:
            pass
    ud = os.path.join(home, ".config", "systemd", "user")
    try:
        files += [e.path for e in os.scandir(ud) if e.is_file() and e.name.endswith(".service")]
    except OSError:
        pass
    files += [
        os.path.join(root, ".claude", "settings.json"),
        os.path.join(home, ".claude", "settings.json"),
    ]
    out = set()
    for fp in files:
        _scan_file(fp, out)
    return set(os.path.normpath(p) for p in out)


def without_own(cmd, own):
    if "/" not in own:
        return cmd
    i = cmd.find(own)
    if i < 0:
        return cmd
    j = i + len(own)
    if (i and cmd[i - 1] not in " \t\"'") or (j < len(cmd) and cmd[j] not in " \t\"'"):
        return cmd
    return cmd[:i] + cmd[j:]


class Keeper(object):
    def __init__(self, req, home=None):
        self.led = {k: (v[0], float(v[1])) for k, v in (req.get("ledger") or {}).items()}
        self.blob = req.get("blob") or ""
        self.blob_error = req.get("blob_error")
        self.pins = [os.path.realpath(p) for p in (req.get("pins") or []) if p.strip()]
        self.now = time.time()
        self._snap = None
        self._snap_t = 0.0
        self._files = set()
        self._rt = None
        self._rt_root = req.get("runtime_root")
        self._rt_home = home

    def procs(self):
        if self._snap is not None and time.time() - self._snap_t < SNAP_TTL:
            return self._snap
        cwds, cmds, files = [], [], set()
        me = str(os.getpid())
        own = " ".join(sys.argv[1:])
        if os.path.isdir("/proc/self"):
            for d in os.listdir("/proc"):
                if not d.isdigit() or d == me:
                    continue
                try:
                    cwds.append(os.path.realpath(os.readlink("/proc/%s/cwd" % d)))
                except OSError:
                    pass
                try:
                    with open("/proc/%s/cmdline" % d, "rb") as f:
                        cmd = f.read().replace(b"\0", b" ").decode("utf-8", "replace")
                    cmds.append(without_own(cmd, own))
                except OSError:
                    pass
                links = ["/proc/%s/exe" % d]
                try:
                    links += ["/proc/%s/fd/%s" % (d, n) for n in os.listdir("/proc/%s/fd" % d)]
                except OSError:
                    pass
                for ln in links:
                    try:
                        t = os.readlink(ln)
                    except OSError:
                        continue
                    if t.startswith("/"):
                        files.add(t[: -len(" (deleted)")] if t.endswith(" (deleted)") else t)
        else:
            r = subprocess.run(["lsof", "-nP", "-Ffn"], capture_output=True, text=True, timeout=60)
            if r.returncode not in (0, 1) or not r.stdout:
                raise RuntimeError("lsof rc=%d" % r.returncode)
            fd = ""
            for ln in r.stdout.splitlines():
                if ln.startswith("f"):
                    fd = ln[1:]
                elif ln.startswith("n/"):
                    if fd == "cwd":
                        cwds.append(os.path.realpath(ln[1:]))
                    else:
                        files.add(ln[1:])
            r = subprocess.run(
                ["ps", "-axo", "command"], capture_output=True, text=True, timeout=60
            )
            if r.returncode:
                raise RuntimeError("ps rc=%d" % r.returncode)
            cmds = [without_own(c, own) for c in r.stdout.splitlines()]
        self._files = files
        self._snap, self._snap_t = (cwds, cmds), time.time()
        return self._snap

    def c_never(self, cand, cfg, allow=()):
        r = never(cand.path, allow)
        return ("NEVER", r) if r else None

    def c_pin(self, cand, cfg):
        p = os.path.realpath(cand.path)
        for pin in self.pins:
            if _under(p, pin) or _under(pin, p):
                return ("PIN", pin)
        return None

    def c_runtime(self, cand, cfg):
        if self._rt is None:
            self._rt = runtime_paths(self._rt_root, self._rt_home)
        p = os.path.realpath(cand.path)
        for r in self._rt:
            if _under(r, p) or _under(os.path.realpath(r), p):
                return ("RUNTIME", r)
        return None

    def c_young(self, cand, cfg):
        cutoff = self.now - cfg["min_age_h"] * 3600
        if newest_mtime(cand.path, cutoff) > cutoff:
            return ("YOUNG", "")
        return None

    def c_card(self, cand, cfg):
        name = os.path.basename(cand.path.rstrip(os.sep))
        ids = set(cand.meta.get("card_ids") or card_ids(name, self.led))
        rows = [self.led[i] for i in ids if i in self.led]
        if rows:
            if not all(st in TERMINAL and a > cfg["min_age_h"] for st, a in rows):
                return ("CARD", "not terminal > %gh" % cfg["min_age_h"])
        else:
            age_h = (self.now - os.lstat(cand.path).st_mtime) / 3600.0
            if age_h <= cfg["norow_h"]:
                return ("CARD", "no ledger row, age %dh" % age_h)
        return None

    def c_active(self, cand, cfg):
        if self.blob_error:
            raise RuntimeError("active units unknown: %s" % self.blob_error)
        name = os.path.basename(cand.path.rstrip(os.sep))
        ids = set(cand.meta.get("card_ids") or card_ids(name, self.led))
        if self.blob and (
            name in self.blob or cand.path in self.blob or any(i in self.blob for i in ids)
        ):
            return ("ACTIVE", "unit")
        base = os.path.realpath(cand.path)
        cwds, cmds = self.procs()
        if any(_under(c, base) for c in cwds):
            return ("ACTIVE", "cwd")
        if any(_under(f, base) for f in self._files):
            return ("ACTIVE", "open file")
        needles = [cand.path, base] + [i for i in ids if len(i) >= 6]
        if any(n in c for c in cmds for n in needles):
            return ("ACTIVE", "cmdline")
        return None

    def c_git(self, cand, cfg):
        if not os.path.isdir(cand.path) or os.path.islink(cand.path):
            return None
        repos = find_git(cand.path)
        if repos:
            cand.git = [(r, git_state(r)) for r in repos]
            return ("GIT", ",".join(sorted(set(s for _, s in cand.git))))
        return None

    def checks(self, allow=()):
        return [
            ("never", lambda c, g: self.c_never(c, g, allow)),
            ("pin", self.c_pin),
            ("runtime", self.c_runtime),
            ("young", self.c_young),
            ("card", self.c_card),
            ("active", self.c_active),
            ("git", self.c_git),
        ]
