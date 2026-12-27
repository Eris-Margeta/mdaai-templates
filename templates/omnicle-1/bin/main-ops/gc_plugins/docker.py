# docker.py: finds old container build cache and unused images that can be removed.
# A plugin of the gc cleanup program. By default it only reports on the main machine.
# Without it, old images and cache can fill the disk.
import json
import os
import re
import shutil
import subprocess
import time

from gc_plugins import Candidate

NAME = "docker"
BUILDER_UNTIL = "72h"
IMAGE_UNTIL = "168h"
ACTIONS = {
    "builder-cache": ["docker", "builder", "prune", "-f", "--filter", "until=" + BUILDER_UNTIL],
    "images": ["docker", "image", "prune", "-a", "-f", "--filter", "until=" + IMAGE_UNTIL],
}
ACTIVE_PREFIXES = ("shopapp-eph", "ci-")
DEFAULTS = {
    "mode": "dry",
    "min_age_h": 24,
    "max_g": 40,
    "roots": {"host-main": ["/var/tmp"], "host-b": ["/var/tmp"], "host-c": ["/var/tmp"]},
    "machine": {"host-b": {"mode": "apply"}, "host-c": {"mode": "apply"}},
}
_UNITS = {"B": 1, "KB": 1e3, "MB": 1e6, "GB": 1e9, "TB": 1e12}


def _run(args):
    return subprocess.run(
        args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=300
    )


def _size(s):
    m = re.match(r"^\s*([0-9.]+)\s*([kKMGT]?B)\s*$", s or "")
    if not m:
        raise ValueError("size %r" % (s,))
    u = m.group(2).upper()
    return float(m.group(1)) * _UNITS[u]


def _ts(s):
    return time.mktime(time.strptime((s or "")[:19], "%Y-%m-%d %H:%M:%S")) - time.timezone


def _df():
    r = _run(["docker", "system", "df", "-v", "--format", "json"])
    if r.returncode != 0:
        if "permission denied" in r.stderr.lower():
            return None
        raise RuntimeError("docker system df rc=%d %s" % (r.returncode, r.stderr.strip()[:200]))
    return json.loads(r.stdout)


def _numbers(d, now):
    img = sum(
        _size(i["Size"])
        for i in d.get("Images") or []
        if str(i.get("Containers")) == "0"
        and now - _ts(i["CreatedAt"]) > _hours(IMAGE_UNTIL) * 3600
    )
    bc = sum(
        _size(b["Size"])
        for b in d.get("BuildCache") or []
        if str(b.get("InUse")).lower() == "false"
        and now - _ts(b.get("LastUsedAt") or b["CreatedAt"]) > _hours(BUILDER_UNTIL) * 3600
    )
    return {"builder-cache": int(bc), "images": int(img)}


def _hours(s):
    return int(s[:-1])


def _active():
    r = _run(["docker", "ps", "--format", "{{.Names}}"])
    if r.returncode != 0:
        raise RuntimeError("docker ps rc=%d %s" % (r.returncode, r.stderr.strip()[:200]))
    for n in r.stdout.split():
        if n.startswith(ACTIVE_PREFIXES):
            return "container " + n
    proc = os.environ.get("DOCKER_GC_PROC", "/proc")
    for p in os.listdir(proc):
        if not p.isdigit():
            continue
        try:
            a = open(os.path.join(proc, p, "cmdline"), "rb").read().split(b"\0")
        except OSError:
            continue
        a = [x.decode("utf-8", "replace") for x in a if x]
        if (
            len(a) >= 2
            and os.path.basename(a[0]) == "docker"
            and a[1] in ("build", "buildx", "compose")
        ):
            return "docker %s process pid %s" % (a[1], p)
        if (
            len(a) >= 3
            and os.path.basename(a[0]) == "docker"
            and a[1] == "builder"
            and a[2] == "build"
        ):
            return "docker builder build pid %s" % p
    return None


def plan(ctx):
    if not shutil.which("docker"):
        ctx.keep("SKIP", "docker", "not-installed")
        return []
    d = _df()
    if d is None:
        ctx.keep("SKIP", "docker", "no-permission")
        return []
    why = _active()
    if why:
        ctx.keep("ACTIVE", "docker", why)
        return []
    ctx.docker_df = d
    n = _numbers(d, time.time())
    return [
        Candidate(
            "docker:" + k,
            bytes=n[k],
            reason="%s unused > %s" % (k, BUILDER_UNTIL if k == "builder-cache" else IMAGE_UNTIL),
            virtual=True,
            label="docker " + k,
            kind=k,
        )
        for k in ("builder-cache", "images")
        if n[k] > 0
    ]


def _total(d, kind):
    if kind == "builder-cache":
        return sum(_size(b["Size"]) for b in d.get("BuildCache") or [])
    return sum(_size(i["Size"]) for i in d.get("Images") or [])


def act(ctx, cand):
    kind = cand.meta["kind"]
    before = _df()
    if before is None:
        raise RuntimeError("no docker permission")
    r = _run(ACTIONS[kind])
    if r.returncode != 0:
        raise RuntimeError(
            "%s rc=%d %s" % (" ".join(ACTIONS[kind]), r.returncode, r.stderr.strip()[:200])
        )
    after = _df()
    if after is None:
        raise RuntimeError("docker system df failed after prune")
    cand.meta["freed"] = max(0, int(_total(before, kind) - _total(after, kind)))
    return cand.meta["freed"]


def verify(ctx, cand):
    return "freed" in cand.meta
