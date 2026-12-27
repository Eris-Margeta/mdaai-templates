# mac.py: lists what can be cleaned on the remote macOS build machine, using dry runs.
# The cleanup program loads it. It does nothing while that machine is busy, and it
# skips pinned paths and paths outside its allow list, so needed files are not removed.
import os
import re
import shlex
import subprocess
import sys
import time

from gc_plugins import Candidate
from gc_plugins import keep as K

NAME = "mac"
DEFAULTS = {
    "mode": "apply",
    "min_age_h": 24,
    "cap_g": 60,
    "max_g": 150,
    "norow_h": 72,
    "roots": {"mac": ["/tmp"]},
}
ALLOW = re.compile(
    r"^/Users/[^/]+/(Library/Developer/Xcode/DerivedData/[^/]+|Library/Developer/CoreSimulator/Devices/[0-9A-Fa-f-]{36}"
    r"|build/(heavy|shopapp)/[^/]+|build/warm/[^/]+|build/[A-Za-z0-9][A-Za-z0-9._-]*|\.android/avd/[^/]+\.avd)$"
)
DENY = (
    "/Desktop",
    "/Documents",
    "/Downloads",
    "/Public",
    "/MDAAI-HQ",
    "Keychains",
    "/Archives",
    "DeviceSupport",
    "Xcode.app",
    "/build/spm-cache",
    "/build/do-not-delete",
)
SKIP_BUILD = {"warm", "shopapp", "heavy", "spm-cache", "do-not-delete"}
NAME_OK = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,80}$")
_STATE = {}


def _bin():
    return os.environ.get("GC_MAC_BIN") or os.path.join(
        os.environ.get("MDAAI_ROOT") or "/opt/mdaai/hq", "bin/main-ops"
    )


def _sh(argv, timeout=1900):
    r = subprocess.run(argv, capture_output=True, timeout=timeout)
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _busy():
    d = os.environ.get("MAC_SLOT_DIR") or "/tmp/mac-ios-slots"
    try:
        names = os.listdir(d)
    except OSError:
        return None
    for n in names:
        if re.match(r"^hold\.\d+\.\d+$", n) or re.match(r"^holder\.\d+$", n):
            pid = n.rsplit(".", 1)[1]
            if os.path.isdir("/proc/" + pid):
                return n
    return None


def _macrun(label, script):
    rc, out = _sh(
        [
            os.path.join(_bin(), "mac-run.sh"),
            label,
            "--wall",
            "1800",
            "--",
            "bash -c " + shlex.quote(script),
        ]
    )
    last = out.strip().splitlines()[-1] if out.strip() else ""
    return (rc == 0 and last.startswith("OK ")), out


def _prelude():
    rc, out = _sh([os.path.join(_bin(), "mac-keep-prelude")], 120)
    if rc != 0 or "mk_decide" not in out:
        raise RuntimeError("mac-keep-prelude failed rc=%d" % rc)
    return out


def _allowed(p):
    return bool(ALLOW.match(p)) and not any(x in p for x in DENY) and ".." not in p


def _pins():
    f = os.environ.get("GC_MAC_KEEP") or "/opt/mdaai/hq/state/fleet/mac-keep.txt"
    out = []
    try:
        for ln in open(f).read().splitlines():
            ln = ln.strip().rstrip("/")
            if ln and not ln.startswith("#"):
                out.append(ln)
    except OSError:
        pass
    return out


def _pinned(p, pins):
    n = os.path.basename(p)
    return any(
        t == n or p.endswith("/" + t.lstrip("~/")) or ("/" + t.lstrip("~/") + "/") in p + "/"
        for t in pins
    )


def _df():
    ok, out = _macrun("GC-mac-df", "df -k /System/Volumes/Data | awk 'NR==2{print \"DF\\t\"$4}'")
    m = re.search(r"^DF\t(\d+)", out, re.M)
    return int(m.group(1)) / 1048576.0 if ok and m else None


def _record_df(ctx, tag, g):
    ld = os.environ.get("GC_LOG_DIR") or "/opt/mdaai/hq/state/out/gc"
    try:
        os.makedirs(ld, exist_ok=True)
        with open(os.path.join(ld, "mac.df.tsv"), "a") as f:
            f.write(
                "%s\t%s\t%s\n"
                % (
                    time.strftime("%F %TZ", time.gmtime()),
                    tag,
                    "%.1fG" % g if g is not None else "unknown",
                )
            )
    except OSError:
        pass
    ctx.keep("REPORT", "mac:df", "%s free=%s" % (tag, "%.1fG" % g if g is not None else "unknown"))


def _parse_clean(out):
    rows = []
    for ln in out.splitlines():
        m = re.match(
            r"^MKDECISION (DELETE|KEEP) (\S+(?: \S+)*?) (/\S+|sim:\S+|avd:\S+)$", ln.strip()
        )
        if m:
            rows.append((m.group(1), m.group(2), m.group(3)))
    return rows


def plan(ctx):
    if (
        sys.platform == "darwin"
    ):
        return []
    busy = _busy()
    if busy:
        ctx.keep("BUSY", "mac:slots", "Mac slot held (%s): no GC while a Mac job runs" % busy)
        return []
    _STATE.clear()
    _STATE["pre_df"] = _df()
    _record_df(ctx, "before", _STATE["pre_df"])
    b = _bin()
    rc, out = _sh([os.path.join(b, "mac-clean.sh"), "--dry"], 600)
    if rc != 0 or "CLEAN dry" not in out:
        raise RuntimeError("mac-clean.sh --dry failed rc=%d: %s" % (rc, out.strip()[-200:]))
    keepl = sorted(i for i, (st, _a) in ctx.keeper.led.items() if st not in K.TERMINAL)
    rc, eout = _sh(
        [os.path.join(b, "mac-epoch-clean")]
        + (["--keep", ",".join(keepl)] if keepl else [])
        + ["--main"],
        600,
    )
    if rc != 0 or "EPOCHCLEAN main dry" not in eout:
        raise RuntimeError("mac-epoch-clean dry failed rc=%d: %s" % (rc, eout.strip()[-200:]))
    pins = _pins()
    cands, seen = [], set()

    def add(p, why, mb=None, src="clean", **meta):
        if p in seen:
            return
        seen.add(p)
        if not _allowed(p):
            ctx.keep("ALLOWLIST", "mac:" + p, "not in mac.py allow-list")
        elif _pinned(p, pins):
            ctx.keep("PIN", "mac:" + p, "mac-keep.txt")
        else:
            cands.append(
                Candidate(
                    "mac:" + p,
                    bytes=None if mb is None else mb * 1048576,
                    reason=why,
                    virtual=True,
                    src=src,
                    macpath=p,
                    **meta,
                )
            )

    for kind, why, p in _parse_clean(out):
        if not p.startswith("/"):
            continue
        if kind == "DELETE":
            add(p, "mac-clean.sh mk_decide: " + why)
        else:
            ctx.keep("MACKEEP", "mac:" + p, why)
    for ln in eout.splitlines():
        m = re.match(r"^\s+would-del (/\S+) (\d+)MB$", ln)
        if m:
            add(m.group(1), "mac-epoch-clean would-del", int(m.group(2)), "epoch")
        else:
            m = re.match(r"^\s+keep\((.*?)\) (\S+)$", ln)
            if m:
                ctx.keep("MACKEEP", "mac:" + m.group(2), m.group(1))
    need = [c.meta["macpath"] for c in cands if c.bytes is None]
    body = (
        'for p in %s; do printf \'SZ\\t%%s\\t%%s\\n\' "$p" "$(du -sk "$p" 2>/dev/null | cut -f1)"; done\n'
        % " ".join(shlex.quote(p) for p in need)
        + 'cd "$HOME/build" 2>/dev/null && for d in */; do d=${d%/}\n'
        "  case $d in warm|shopapp|heavy|spm-cache|do-not-delete) continue;; esac\n"
        '  [ -L "$d" ] && continue\n'
        '  kb=$(du -sk "$d" 2>/dev/null | cut -f1); nw=$(find "$d" -type f -exec stat -f %m {} + 2>/dev/null | sort -n | tail -1)\n'
        '  g=0; for gd in $(find "$d" -maxdepth 4 -name .git -prune 2>/dev/null); do r=${gd%/.git}\n'
        '    n=$(git -C "$r" log --branches --not --remotes --oneline 2>/dev/null | wc -l); g=$((g+n))\n'
        '    [ -n "$(git -C "$r" status --porcelain 2>/dev/null | head -1)" ] && g=$((g+1000000)); done\n'
        '  printf \'BD\\t%s\\t%s\\t%s\\t%s\\t%s\\n\' "$d" "${kb:-0}" "${nw:-0}" "$g" "$(mk_decide "$HOME/build/$d")"\n'
        "done\n"
    )
    ok, sout = _macrun("GC-mac-scan", _prelude() + "\n" + body)
    if not ok:
        raise RuntimeError("mac-run scan failed: %s" % sout.strip()[-200:])
    sizes = {}
    for ln in sout.splitlines():
        f = ln.split("\t")
        if f[0] == "SZ" and len(f) >= 3 and f[2].isdigit():
            sizes[f[1]] = int(f[2]) * 1024
    keepc = []
    for c in list(cands):
        if c.bytes is None:
            if c.meta["macpath"] in sizes:
                c.bytes = sizes[c.meta["macpath"]]
            else:
                ctx.keep("SIZE", c.path, "size unknown (already gone?)")
                cands.remove(c)
    now = time.time()
    unp = []
    for ln in sout.splitlines():
        f = ln.split("\t")
        if f[0] != "BD" or len(f) < 6:
            continue
        name, kb, newest, g, dec = f[1], int(f[2] or 0), float(f[3] or 0), int(f[4] or 0), f[5]
        if not NAME_OK.match(name):
            ctx.keep("NAME", "mac:build/" + name, "unexpected name")
            continue
        if g:
            unp.append((name, g, kb))
            ctx.keep("GIT", "mac:build/" + name, "unpushed/dirty (%d)" % g)
            continue
        if not dec.startswith("DELETE"):
            ctx.keep("MACKEEP", "mac:build/" + name, dec)
            continue
        if _pinned("/build/" + name, pins):
            ctx.keep("PIN", "mac:build/" + name, "mac-keep.txt")
            continue
        ids = K.card_ids(name, ctx.keeper.led)
        rows = [ctx.keeper.led[i] for i in ids if i in ctx.keeper.led]
        if not rows:
            ctx.keep("CARD", "mac:build/" + name, "no ledger row")
            continue
        if not all(st in K.TERMINAL and a > ctx.cfg["min_age_h"] for st, a in rows):
            ctx.keep("CARD", "mac:build/" + name, "not terminal > %gh" % ctx.cfg["min_age_h"])
            continue
        if newest and now - newest < ctx.cfg["min_age_h"] * 3600:
            ctx.keep("YOUNG", "mac:build/" + name, "modified < %gh" % ctx.cfg["min_age_h"])
            continue
        if kb <= 0 and not newest:
            continue
        cands.append(
            Candidate(
                "mac:~/build/" + name,
                bytes=kb * 1024,
                reason="terminal card dir > %gh" % ctx.cfg["min_age_h"],
                virtual=True,
                src="build",
                macpath="build/" + name,
                name=name,
            )
        )
    _unpushed(unp)
    _STATE["left"] = len(cands)
    return cands


def _unpushed(rows):
    ld = os.environ.get("GC_LOG_DIR") or "/opt/mdaai/hq/state/out/gc"
    try:
        os.makedirs(ld, exist_ok=True)
        with open(os.path.join(ld, "mac.build-unpushed.tsv"), "w") as f:
            f.write("dir\tunpushed_or_dirty\tKB\n")
            for n, g, kb in rows:
                f.write("~/build/%s\t%d\t%d\n" % (n, g, kb))
    except OSError:
        pass


def _tool_once(ctx, which):
    if which in _STATE:
        if _STATE[which] is not True:
            raise RuntimeError(_STATE[which])
        return
    b = _bin()
    if which == "clean":
        tool = shlex.quote(os.path.join(b, "mac-clean.sh"))
    else:
        keepl = sorted(i for i, (st, _a) in ctx.keeper.led.items() if st not in K.TERMINAL)
        tool = (
            shlex.quote(os.path.join(b, "mac-epoch-clean"))
            + " --apply --main"
            + (" --keep " + shlex.quote(",".join(keepl)) if keepl else "")
        )
    script = ". %s; mac_slot_acquire GC-mac-%s || exit 3; trap mac_slot_release EXIT; %s" % (
        shlex.quote(os.path.join(b, "mac-slot.sh")),
        which,
        tool,
    )
    if _busy():
        _STATE[which] = "Mac slot held by a running job: nothing deleted"
        raise RuntimeError(_STATE[which])
    rc, out = _sh(["bash", "-c", script], 1900)
    want = "CLEAN before=" if which == "clean" else "EPOCHCLEAN main apply"
    if (rc != 0 and which != "clean") or want not in out:
        _STATE[which] = "%s failed rc=%d: %s" % (tool, rc, out.strip()[-200:])
        raise RuntimeError(_STATE[which])
    _STATE[which] = True


def _done(ctx):
    _STATE["left"] = _STATE.get("left", 1) - 1
    if _STATE["left"] <= 0:
        _record_df(ctx, "after", _df())


def act(ctx, c):
    try:
        return _act(ctx, c)
    except Exception:
        _done(ctx)
        raise


def _act(ctx, c):
    src = c.meta["src"]
    if src in ("clean", "epoch"):
        _tool_once(ctx, src)
        return c.bytes
    name = c.meta["name"]
    if not NAME_OK.match(name) or _busy():
        raise RuntimeError("refused (bad name or Mac slot busy)")
    ok, out = _macrun("GC-mac", _prelude() + '\nmk_rm "$HOME/build/%s"; echo MKRC=$?\n' % name)
    if not ok or "MKRC=0" not in out:
        raise RuntimeError("mk_rm refused/failed: %s" % out.strip()[-160:])
    return c.bytes


def verify(ctx, c):
    p = c.meta["macpath"]
    if p.startswith("/"):
        q = shlex.quote(p)
    else:
        q = '"$HOME/%s"' % p
    ok, out = _macrun("GC-mac-ver", "[ -e %s ] && echo PRESENT || echo GONE" % q)
    good = ok and "GONE" in out and "PRESENT" not in out
    _done(ctx)
    return good
