#!/usr/bin/env python3
# wait_active.py: runs a command with a time limit that stretches while the command is still busy.
# Called through wait-active and by other programs such as the landing checks.
# Without it, a fixed timeout can kill a step that is slow but still working.
import os, signal, subprocess, sys, time


def tree_cpu(root):
    kids, ticks = {}, {}
    for d in os.listdir("/proc"):
        if not d.isdigit():
            continue
        try:
            s = open(f"/proc/{d}/stat").read()
        except OSError:
            continue
        f = s[s.rindex(")") + 2 :].split()
        kids.setdefault(int(f[1]), []).append(int(d))
        ticks[int(d)] = int(f[11]) + int(f[12])
    total, todo = 0, [root]
    while todo:
        p = todo.pop()
        total += ticks.get(p, 0)
        todo += kids.get(p, [])
    return total


def _size(paths):
    n = 0
    for p in paths:
        try:
            n += os.stat(p).st_size
        except OSError:
            pass
    return n


def wait(proc, limit, idle_s=None, hard_mult=None, outs=(), name="step", log=None):
    if limit is None:
        return proc.wait()
    idle_s = float(idle_s if idle_s is not None else os.environ.get("WA_IDLE_S", "300"))
    hard_mult = float(hard_mult if hard_mult is not None else os.environ.get("WA_HARD_MULT", "4"))
    log = log or (lambda m: print(m, file=sys.stderr, flush=True))
    poll = min(15, max(0.2, idle_s / 4))
    hard = limit * hard_mult
    t0 = time.monotonic()
    last_cpu, last_sz, last_active, noted = tree_cpu(proc.pid), _size(outs), t0, 0
    while True:
        try:
            return proc.wait(timeout=poll)
        except subprocess.TimeoutExpired:
            pass
        now = time.monotonic()
        cpu, sz = tree_cpu(proc.pid), _size(outs)
        if cpu - last_cpu >= 50 or sz != last_sz:
            last_active = now
        last_cpu, last_sz = cpu, sz
        el = now - t0
        if el < limit:
            continue
        if el >= hard or now - last_active >= idle_s:
            log(
                f"wait-active: {name} killed at {round(el)}s (limit {round(limit)}s, "
                f"{'hard cap' if el >= hard else 'idle %ds' % round(now - last_active)})"
            )
            raise subprocess.TimeoutExpired(proc.args, limit)
        if now - noted >= 300:
            noted = now
            log(
                f"wait-active: {name} past {round(limit)}s limit at {round(el)}s but active; extending (hard cap {round(hard)}s)"
            )


def kill_tree(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except OSError:
        pass
    proc.kill()
    proc.wait()


def run(cmd, limit, cwd=None, env=None, out=None, name="step", shell=False, text_out=False, **kw):
    import tempfile

    path = out
    tmp = None
    if path is None and text_out:
        tmp = tempfile.NamedTemporaryFile("w+", delete=False)
        path = tmp.name
        tmp.close()
    f = open(path, "w") if path else open(os.devnull, "w")
    try:
        p = subprocess.Popen(
            cmd,
            cwd=cwd,
            env=env,
            shell=shell,
            stdout=f,
            stderr=subprocess.STDOUT,
            start_new_session=True,
            executable="/bin/bash" if shell else None,
            **kw,
        )
        try:
            rc = wait(p, limit, outs=[path] if path else (), name=name)
        except subprocess.TimeoutExpired:
            kill_tree(p)
            rc = 124
    finally:
        f.close()
    txt = None
    if tmp:
        txt = open(path, errors="replace").read()
        os.unlink(path)
    return rc, txt


def main(argv):
    import argparse

    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=float, required=True)
    ap.add_argument("--idle", type=float)
    ap.add_argument("--hard-mult", type=float)
    ap.add_argument("--out", help="file the command writes to (growth counts as activity)")
    ap.add_argument("cmd", nargs=argparse.REMAINDER)
    a = ap.parse_args(argv)
    cmd = a.cmd[1:] if a.cmd[:1] == ["--"] else a.cmd
    if not cmd:
        ap.error("no command")
    p = subprocess.Popen(cmd, start_new_session=True)
    try:
        return wait(
            p, a.limit, a.idle, a.hard_mult, [a.out] if a.out else (), name=os.path.basename(cmd[0])
        )
    except subprocess.TimeoutExpired:
        kill_tree(p)
        return 124


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
