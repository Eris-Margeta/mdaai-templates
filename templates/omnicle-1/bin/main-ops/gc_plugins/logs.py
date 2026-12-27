# logs.py: finds old logs to compress or delete and keeps the system journal under a size cap.
# Loaded as a part of bin/main-ops/gc, the cleanup program that runs from a timer.
# Without it, logs grow until the disk is full.
import glob
import gzip
import os
import re
import shutil
import subprocess

from gc_plugins import Candidate

NAME = "logs"
STATE_OUT = "/opt/mdaai/hq/state/out"
DEFAULTS = {
    "mode": "apply",
    "min_age_h": 168,
    "cap_g": 20,
    "max_g": 100,
    "gz_d": 30,
    "del_d": 90,
    "work_gz_d": 14,
    "work_del_d": 60,
    "result_dir_d": 90,
    "journal_cap_g": 2,
    "roots": {"host-main": [STATE_OUT, "/opt/mdaai/work"]},
}
NEVER_EXCEPT = [
    STATE_OUT
]

MIN_D = 7.0
_LOGRX = re.compile(r"^(?:bg-.+\.(?:log|cpu)|.+\.log\.[0-9]+.*)$")
_EXCL_SUFFIX = (".tsv", ".md", ".json")
_EXCL_PREFIX = ("RESULT", "REPORT", "LAUNCH")
_RESULT_DIR = re.compile(r"^W[0-9A-Za-z]*-")


def _days(cfg, k):
    return max(MIN_D, float(cfg[k]))


def _stem(name):
    n = name[:-3] if name.endswith(".gz") else name
    n = re.sub(r"\.log\.[0-9]+.*$", "", n)
    return re.sub(r"\.(log|cpu)$", "", n)


def _is_log(name):
    base = name[:-3] if name.endswith(".gz") else name
    if base.endswith(_EXCL_SUFFIX) or base.startswith(_EXCL_PREFIX):
        return False
    return bool(_LOGRX.match(base))


def _tracked(root):
    r = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, timeout=120)
    if r.returncode != 0:
        if b"not a git repository" in r.stderr:
            return set()
        raise RuntimeError("git ls-files rc=%d" % r.returncode)
    return {os.path.join(root, x.decode("utf-8", "replace")) for x in r.stdout.split(b"\0") if x}


def _is_state_out(root):
    return root.rstrip("/").endswith("state/out")


def _scan_state_out(ctx, root, cands):
    cfg, now = ctx.cfg, ctx.now
    gz_s, del_s, res_s = (_days(cfg, k) * 86400 for k in ("gz_d", "del_d", "result_dir_d"))
    tracked = _tracked(root)
    dirs = [root]
    for n in sorted(os.listdir(root)):
        p = os.path.join(root, n)
        if n == "gc" or os.path.islink(p) or not os.path.isdir(p):
            continue
        dirs.append(p)
    for d in dirs:
        files = []
        for n in sorted(os.listdir(d)):
            p = os.path.join(d, n)
            if os.path.islink(p) or not os.path.isfile(p) or not _is_log(n):
                continue
            files.append((n, p, os.lstat(p).st_mtime))
        newest = {}
        for n, p, m in files:
            if not n.endswith(".gz"):
                s = _stem(n)
                if s not in newest or m > newest[s][1]:
                    newest[s] = (p, m)
        in_result = d != root and bool(_RESULT_DIR.match(os.path.basename(d)))
        for n, p, m in files:
            age = now - m
            if p in tracked:
                ctx.keep("GIT-TRACKED", p)
                continue
            if n.endswith(".gz"):
                if age > del_s:
                    cands.append(
                        Candidate(
                            p, reason="gz older than %gd -> delete" % (del_s / 86400), op="rm"
                        )
                    )
                continue
            if age <= gz_s:
                continue
            if newest[_stem(n)][0] == p:
                ctx.keep("NEWEST", p, "newest of " + _stem(n))
                continue
            if in_result and age <= res_s:
                ctx.keep("RESULT-DIR", p, "result dir younger than %gd" % (res_s / 86400))
                continue
            if os.path.lexists(p + ".gz"):
                ctx.keep("GZ-EXISTS", p)
                continue
            cands.append(
                Candidate(p, reason="log older than %gd -> gzip" % (gz_s / 86400), op="gzip")
            )


def _scan_work(ctx, root, cands):
    cfg, now = ctx.cfg, ctx.now
    gz_s, del_s = (_days(cfg, k) * 86400 for k in ("work_gz_d", "work_del_d"))
    for n in sorted(os.listdir(root)):
        p = os.path.join(root, n)
        base = n[:-3] if n.endswith(".gz") else n
        if os.path.islink(p) or not os.path.isfile(p) or not base.endswith((".log", ".out")):
            continue
        age = now - os.lstat(p).st_mtime
        if n.endswith(".gz"):
            if age > del_s:
                cands.append(
                    Candidate(p, reason="gz older than %gd -> delete" % (del_s / 86400), op="rm")
                )
        elif age > gz_s:
            if os.path.lexists(p + ".gz"):
                ctx.keep("GZ-EXISTS", p)
            else:
                cands.append(
                    Candidate(p, reason="log older than %gd -> gzip" % (gz_s / 86400), op="gzip")
                )


def _journal_bytes():
    r = subprocess.run(
        ["journalctl", "--user", "--disk-usage"], capture_output=True, text=True, timeout=60
    )
    if r.returncode != 0:
        raise RuntimeError("journalctl --disk-usage rc=%d" % r.returncode)
    m = re.search(r"take up ([0-9.]+)([KMGT]?)", r.stdout)
    if not m:
        raise RuntimeError("journalctl output not understood")
    return (
        float(m.group(1)) * {"": 1, "K": 1024, "M": 1024**2, "G": 1024**3, "T": 1024**4}[m.group(2)]
    )


def _scan_journal(ctx, cands):
    cap = float(ctx.cfg["journal_cap_g"])
    size = _journal_bytes()
    if size <= cap * 1024**3:
        return
    uid = os.getuid()
    jd = os.environ.get("GC_JOURNAL_DIR")
    pats = (
        [os.path.join(jd, "*", "user-%d@*.journal" % uid)]
        if jd
        else [
            "/var/log/journal/*/user-%d@*.journal" % uid,
            "/run/log/journal/*/user-%d@*.journal" % uid,
        ]
    )
    files = sorted((f for pt in pats for f in glob.glob(pt)), key=os.path.getmtime)
    if not files:
        ctx.keep(
            "JOURNAL",
            "journal",
            "%.1fG > %gG but no archived user journal found" % (size / 1024**3, cap),
        )
        return
    cands.append(
        Candidate(
            files[0],
            reason="user journal %.2fG > %gG: journalctl --user --vacuum-size=%gG (oldest archive goes first)"
            % (size / 1024**3, cap, cap),
            op="journal",
        )
    )


def plan(ctx):
    cands = []
    for root in ctx.roots:
        if _is_state_out(root):
            _scan_state_out(ctx, root, cands)
        else:
            _scan_work(ctx, root, cands)
    if ctx.machine == "host-main":
        _scan_journal(ctx, cands)
    return cands


def _gzip_verified(p):
    tmp = p + ".gz.tmp"
    st = os.lstat(p)
    try:
        with open(p, "rb") as src, gzip.open(tmp, "wb", 6) as dst:
            shutil.copyfileobj(src, dst)
        r = subprocess.run(["gzip", "-t", tmp], capture_output=True, timeout=600)
        if r.returncode != 0:
            raise RuntimeError("gzip -t failed rc=%d" % r.returncode)
        with open(p, "rb") as a, gzip.open(tmp, "rb") as b:
            while True:
                x, y = a.read(1 << 20), b.read(1 << 20)
                if x != y:
                    raise RuntimeError("gz content differs from original")
                if not x:
                    break
        if os.lstat(p).st_mtime != st.st_mtime or os.lstat(p).st_size != st.st_size:
            raise RuntimeError("original changed while compressing")
        os.utime(tmp, (st.st_atime, st.st_mtime))
        os.rename(tmp, p + ".gz")
    except BaseException:
        if os.path.lexists(tmp):
            os.remove(tmp)
        raise


def act(ctx, c):
    op = c.meta.get("op")
    if op == "gzip":
        _gzip_verified(c.path)
        os.remove(c.path)
    elif op == "rm":
        if not c.path.endswith(".gz") or os.path.islink(c.path):
            raise RuntimeError("refuse rm of non-gz")
        os.remove(c.path)
    elif op == "journal":
        r = subprocess.run(
            ["journalctl", "--user", "--vacuum-size=%gG" % float(ctx.cfg["journal_cap_g"])],
            capture_output=True,
            timeout=300,
        )
        if r.returncode != 0:
            raise RuntimeError("vacuum rc=%d" % r.returncode)
    else:
        raise RuntimeError("unknown op %r" % (op,))
