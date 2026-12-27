# emulators.py: stops Android emulators that no live process owns any more.
# A plugin of the cleanup tool; young ones and those on the keep list are left running.
# Without it, forgotten emulators keep using memory and processor time.
import os
import re
import signal
import subprocess
import time

from gc_plugins import Candidate

NAME = "emulators"
DEFAULTS = {
    "mode": "off",
    "min_age_h": 6,
    "warm": "",
    "roots": {"host-c": ["/tmp"]},
}
KILL_WAIT = 15
UNIT_OWNER = re.compile(r"^(mdaai-w-.+\.service|mdaai-cardtools@.+\.service)$")
SSH_PTS = re.compile(r"^sshd(-session)?: .*@pts/\d+")
SSH_ANY = re.compile(r"^sshd(-session)?(:|$)")
AVD = re.compile(r"(?:^|\s)-avd\s+(\S+)")


def _ps():
    r = subprocess.run(
        ["ps", "-eo", "pid=,ppid=,etimes=,unit=,args="], capture_output=True, timeout=30
    )
    if r.returncode != 0:
        raise RuntimeError("ps rc=%d" % r.returncode)
    rows = {}
    for ln in r.stdout.decode("utf-8", "replace").splitlines():
        f = ln.split(None, 4)
        if len(f) < 4 or not (f[0].isdigit() and f[1].isdigit() and f[2].isdigit()):
            continue
        rows[int(f[0])] = {
            "pid": int(f[0]),
            "ppid": int(f[1]),
            "age": int(f[2]),
            "unit": f[3],
            "args": f[4] if len(f) > 4 else "",
        }
    return rows


def _qemu(row):
    a = row["args"]
    first = a.split(None, 1)[0] if a.split() else ""
    if not os.path.basename(first).startswith("qemu-system"):
        return None
    m = AVD.search(a)
    return m.group(1) if m else None


def _owner(rows, pid):
    cur, seen = rows.get(pid), set()
    while cur is not None and cur["pid"] not in seen:
        seen.add(cur["pid"])
        if UNIT_OWNER.match(cur["unit"]):
            return True, "unit %s (pid %d)" % (cur["unit"], cur["pid"])
        a = cur["args"]
        if SSH_PTS.match(a):
            return True, "interactive ssh session pid %d" % cur["pid"]
        if cur["pid"] != pid and not SSH_ANY.match(a) and cur["pid"] > 1 and cur["ppid"] >= 1:
            if not re.match(r"^(/sbin/init|/lib/systemd/|systemd)", a):
                return True, "live parent command pid %d (%s)" % (cur["pid"], a[:40])
        if cur["ppid"] <= 1:
            return False, "orphan (ppid 1)" if cur["pid"] == pid else "chain ends at init"
        nxt = rows.get(cur["ppid"])
        if nxt is None:
            return True, "parent pid %d unreadable" % cur["ppid"]
        cur = nxt
    return True, "ancestor chain unclear"


def plan(ctx):
    rows = _ps()
    warm = {w.strip() for w in str(ctx.cfg.get("warm", "")).split(",") if w.strip()}
    min_age_s = float(ctx.cfg.get("min_age_h", 6)) * 3600
    cands = []
    for pid in sorted(rows):
        r = rows[pid]
        avd = _qemu(r)
        if avd is None:
            continue
        p = "%s:pid%d:%s" % (ctx.machine, pid, avd)
        if avd in warm:
            ctx.keep("WARM", p, "AVD %s is allow-listed warm" % avd)
        elif r["age"] < min_age_s:
            ctx.keep("YOUNG", p, "age %.1fh < min_age_h" % (r["age"] / 3600.0))
        else:
            live, why = _owner(rows, pid)
            if live:
                ctx.keep("OWNER", p, "live owner: " + why)
                continue
            cands.append(
                Candidate(
                    p,
                    bytes=0,
                    reason="qemu avd %s pid %d age %.1fh, no owner (%s): SIGTERM"
                    % (avd, pid, r["age"] / 3600.0, why),
                    virtual=True,
                    pid=pid,
                    avd=avd,
                    age=r["age"],
                    args=r["args"],
                )
            )
    return cands


def _extra(keeper, c, cfg):
    warm = {w.strip() for w in str(cfg.get("warm", "")).split(",") if w.strip()}
    if c.meta["avd"] in warm:
        return ("WARM", "allow-listed warm")
    if c.meta["age"] < float(cfg.get("min_age_h", 6)) * 3600:
        return ("YOUNG", "younger than min_age_h")
    first = c.meta["args"].split(None, 1)[0]
    if not os.path.basename(first).startswith("qemu-system") or "-avd" not in c.meta["args"]:
        return ("PIN", "not a qemu -avd process")
    return None


EXTRA_CHECKS = [_extra]


def _same(pid, args):
    try:
        row = _ps().get(pid)
    except Exception:
        return False
    return row is not None and row["args"] == args


def _alive(pid):
    try:
        with open("/proc/%d/stat" % pid) as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except (OSError, IndexError):
        return False


def act(ctx, c):
    pid = c.meta["pid"]
    if not _same(pid, c.meta["args"]):
        raise RuntimeError("pid %d no longer the same qemu: not killed" % pid)
    os.kill(pid, signal.SIGTERM)
    end = time.time() + KILL_WAIT
    while time.time() < end and _alive(pid):
        time.sleep(0.2)
    if _alive(pid):
        os.kill(pid, signal.SIGKILL)
        end = time.time() + 5
        while time.time() < end and _alive(pid):
            time.sleep(0.2)
    return 0


def verify(ctx, c):
    return not _alive(c.meta["pid"])
