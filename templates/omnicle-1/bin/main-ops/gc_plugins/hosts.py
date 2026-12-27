# hosts.py: removes old, stopped throwaway virtual machines on remote hosts and trims disk.
# A plugin of the gc cleanup tool.
# Without it, leftover test machines slowly fill the shared storage until work fails.
import os
import re
import subprocess
import time

from gc_plugins import Candidate

NAME = "hosts"
DEFAULTS = {
    "mode": "apply",
    "min_age_h": 24,
    "cap_g": 1000,
    "max_g": 1000,
    "roots": {"hosts": ["/tmp"]},
}
EPH = re.compile(r"^(company-eph|ci-eph|shopapp-eph)-[A-Za-z0-9._-]*$")
HARD_KEEP = {int(x) for x in os.environ.get("GC_KEEP_GUESTS", "").split(",") if x}
MAX_DESTROY = 3
POOL_ALARM = 80.0
_KEY = os.path.expanduser("~/.ssh/id_ed25519")
HOSTS = [
    ("web-host", ["web-host"]),
    ("host-b", ["host-b"]),
    ("STORE", ["-i", _KEY, "-o", "IdentitiesOnly=yes", "user@192.0.2.4"]),
]
POOL_HOST = "web-host"
_STATE = {}


def _ssh(host, cmd, timeout=60):
    args = dict(HOSTS)[host]
    try:
        r = subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=10"] + args + [cmd],
            capture_output=True,
            timeout=timeout,
        )
        return r.returncode, r.stdout.decode("utf-8", "replace")
    except Exception as e:
        return 255, "ssh failed: %r" % (e,)


def _pool(host):
    rc, out = _ssh(host, "lvs --noheadings -o data_percent vg0/data")
    try:
        return float(out.strip().splitlines()[-1].strip()) if rc == 0 else None
    except (ValueError, IndexError):
        return None


def _is_thick(host):
    rc, out = _ssh(host, "lvs --noheadings -o lv_name,segtype vg0")
    if rc != 0:
        return False
    return not any(
        ln.split()[:1] == ["data"] and "thin-pool" in ln for ln in out.splitlines() if ln.strip()
    )


def _guests(out, ct):
    rows = []
    for ln in out.splitlines():
        f = ln.split()
        if not f or not f[0].isdigit():
            continue
        if ct:
            rows.append((int(f[0]), f[1], f[-1]))
        else:
            rows.append((int(f[0]), f[2] if len(f) > 2 else "?", f[1]))
    return rows


def _ctime(host, vmid):
    rc, out = _ssh(host, "qm config %d" % vmid)
    if rc != 0:
        raise RuntimeError("qm config %d rc=%d" % (vmid, rc))
    m = re.search(r"^meta:.*\bctime=(\d+)", out, re.M)
    if not m:
        raise RuntimeError("qm config %d has no meta ctime" % vmid)
    return int(m.group(1))


def _err(ctx, host, what, detail):
    ctx._emit("ERROR", ctx.cat, "%s:%s" % (host, what), detail=detail)


def _plan_host(ctx, host, cands, min_age_s):
    rc, out = _ssh(host, "qm list")
    if rc != 0:
        _err(ctx, host, "qm", "qm list rc=%d: host KEEP" % rc)
        return
    for vmid, st, name in _guests(out, False):
        p = "%s:vm%d" % (host, vmid)
        if vmid in HARD_KEEP:
            ctx.keep("PIN", p, "hard-coded KEEP id %d (%s)" % (vmid, name))
        elif not EPH.match(name):
            ctx.keep("PIN", p, "not an eph name (%s)" % name)
        elif st != "stopped":
            ctx.keep("ACTIVE", p, "%s is %s" % (name, st))
        else:
            try:
                age = ctx.now - _ctime(host, vmid)
            except Exception as e:
                _err(ctx, host, "vm%d" % vmid, "age check: %s: KEEP" % (e,))
                ctx.keep("CHECK", p, "age unknown")
                continue
            if age < min_age_s:
                ctx.keep("YOUNG", p, "%s age %.1fh" % (name, age / 3600.0))
                continue
            cands.append(
                Candidate(
                    p,
                    bytes=0,
                    reason="stopped eph VM %s age %.0fh: qm destroy --purge 0"
                    % (name, age / 3600.0),
                    virtual=True,
                    src="destroy",
                    host=host,
                    vmid=vmid,
                    name=name,
                    age=age,
                )
            )
    rc, out = _ssh(host, "pct list")
    if rc == 0:
        for vmid, st, name in _guests(out, True):
            ctx.keep(
                "PIN",
                "%s:ct%d" % (host, vmid),
                "CT %s: list only%s"
                % (name, " (eph name, never auto-destroyed)" if EPH.match(name) else ""),
            )
    rc, out = _ssh(
        host,
        "find /var/tmp -mindepth 1 -maxdepth 1 -mtime +14 2>/dev/null; "
        "find /root -mindepth 1 -maxdepth 1 -name '*.tmp' -mtime +14 2>/dev/null",
    )
    if rc == 0:
        for ln in out.splitlines()[:20]:
            if ln.startswith("/"):
                ctx.keep("LIST", "%s:%s" % (host, ln), "leftover > 14 d: list only, never deleted")


def plan(ctx):
    _STATE.clear()
    cands = []
    min_age_s = float(ctx.cfg.get("min_age_h", 24)) * 3600
    for host, _ in HOSTS:
        _plan_host(ctx, host, cands, min_age_s)
    pool = _pool(POOL_HOST)
    _STATE["pool_before"] = pool
    if pool is None and _is_thick(POOL_HOST):
        ctx.keep(
            "THICK",
            POOL_HOST + ":pool",
            "%s is thick (no vg0/data thin pool): pool read skipped" % POOL_HOST,
        )
    elif pool is None:
        _err(ctx, POOL_HOST, "pool", "vg0/data data%% unreadable (trim still planned)")
    elif pool > POOL_ALARM:
        ctx._emit(
            "ALARM", ctx.cat, "", detail="thin pool vg0/data %.1f%% > %d%%" % (pool, POOL_ALARM)
        )
    if len(cands) > MAX_DESTROY:
        ctx._emit(
            "DIDNT",
            ctx.cat,
            "",
            why="BUDGET",
            detail="%d eph guests > max %d destroys per run" % (len(cands), MAX_DESTROY),
        )
        _err(
            ctx,
            "hosts",
            "budget",
            "%d destroy candidates > %d: nothing destroyed" % (len(cands), MAX_DESTROY),
        )
        cands = []
    cands.append(
        Candidate(
            "trim:host-main",
            bytes=0,
            reason="fstrim /opt/mdaai/data + / on host-main; vg0/data now %s%%"
            % ("%.1f" % pool if pool is not None else "?"),
            virtual=True,
            src="trim",
        )
    )
    return cands


def _extra_age(keeper, c, cfg):
    if c.meta.get("src") != "destroy":
        return None
    vmid, name = c.meta["vmid"], c.meta["name"]
    if vmid in HARD_KEEP or not EPH.match(name):
        return ("PIN", "hard-coded KEEP")
    if c.meta["age"] < float(cfg.get("min_age_h", 24)) * 3600:
        return ("YOUNG", "younger than min_age_h")
    return None


EXTRA_CHECKS = [_extra_age]


def _poollog(pool):
    f = os.environ.get("GC_HOSTS_POOLLOG") or "/opt/mdaai/hq/state/out/pool.log"
    with open(f, "a") as fh:
        fh.write(
            "%s pool %s%%\n"
            % (
                time.strftime("%F %T", time.localtime()),
                ("%g" % pool) if pool is not None else "?",
            )
        )


def act(ctx, c):
    if c.meta["src"] == "trim":
        n = 0
        for mnt in ("/opt/mdaai/data", "/"):
            cmd = ["sudo", "-n", "fstrim", "-v", mnt]
            if os.path.exists("/usr/bin/ionice"):
                cmd = ["ionice", "-c3"] + cmd
            r = subprocess.run(cmd, capture_output=True, timeout=3000)
            if r.returncode != 0:
                raise RuntimeError(
                    "fstrim %s rc=%d %s"
                    % (mnt, r.returncode, r.stderr.decode("utf-8", "replace")[-150:])
                )
            for m in re.finditer(
                r"\((\d+)\s*bytes\)\s*trimmed", r.stdout.decode("utf-8", "replace")
            ):
                n += int(m.group(1))
        after = _pool(POOL_HOST)
        _STATE["pool_after"] = after
        _poollog(after)
        ctx._emit(
            "WARN",
            ctx.cat,
            c.path,
            detail="pool %s%%->%s%% trimmed %.1fG (discard of free blocks, nothing deleted)"
            % (_STATE.get("pool_before"), after, n / 2**30),
        )
        return 0
    host, vmid = c.meta["host"], c.meta["vmid"]
    _STATE["destroy_pool_before"] = _pool(host)
    rc, out = _ssh(host, "qm destroy %d --purge 0" % vmid, timeout=600)
    if rc != 0:
        raise RuntimeError("qm destroy %d rc=%d" % (vmid, rc))
    return 0


def verify(ctx, c):
    if c.meta["src"] == "trim":
        b, a = _STATE.get("pool_before"), _STATE.get("pool_after")
        return a is None or b is None or a <= b + 0.5
    host, vmid = c.meta["host"], c.meta["vmid"]
    rc, out = _ssh(host, "qm list")
    if rc != 0 or any(i == vmid for i, _, _ in _guests(out, False)):
        return False
    b, a = _STATE.get("destroy_pool_before"), _pool(host)
    return not (b is not None and a is not None and a > b + 0.5)
