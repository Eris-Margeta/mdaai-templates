#!/usr/bin/env python3
# tree-guard.py: locks a tracked file in the shared folder for the session that is editing it.
# Runs as a session hook before edits and shell commands, and frees its locks at the end.
# Without it, two sessions can write the same file and one overwrites the other.
import fcntl, glob, hashlib, json, os, re, shlex, subprocess, sys, time

ROOT = os.environ.get("TREEGUARD_ROOT", "/opt/mdaai/hq").rstrip("/")
LOCKDIR = os.environ.get("TREEGUARD_LOCKDIR", ROOT + "/state/locks")
TTL = int(os.environ.get("TREEGUARD_TTL", "600"))
EXEMPT = ("state/inbox/", "state/out/", "state/workers/", "state/main/", "state/locks/", ".git/")


def rel_of(p, cwd):
    if not p:
        return None
    p = os.path.normpath(p if os.path.isabs(p) else os.path.join(cwd or ROOT, p))
    if not p.startswith(ROOT + "/"):
        return None
    r = p[len(ROOT) + 1 :]
    if r.startswith(".wt-") or any(r.startswith(e) or r + "/" == e for e in EXEMPT):
        return None
    return r


def tracked(r):
    try:
        return (
            subprocess.run(
                ["git", "-C", ROOT, "ls-files", "--error-unmatch", "--", r],
                capture_output=True,
                timeout=5,
            ).returncode
            == 0
        )
    except Exception:
        return True


def bash_targets(cmd):
    out = []
    for seg in re.split(r"&&|\|\||;|\n|\|", cmd):
        try:
            t = shlex.split(seg)
        except ValueError:
            continue
        for i, w in enumerate(t):
            m = re.match(r"^(\d?>>?)([^>].*)$", w)
            if m and m.group(2) not in ("&1", "&2", "/dev/null"):
                out.append(m.group(2))
            elif (
                re.match(r"^\d?>>?$", w)
                and i + 1 < len(t)
                and t[i + 1] not in ("/dev/null",)
                and not t[i + 1].startswith("&")
            ):
                out.append(t[i + 1])
        args = [w for w in t if not w.startswith("-")]
        if not t:
            continue
        c = os.path.basename(t[0])
        if c == "sed" and any(
            re.match(r"^-[a-zA-Z]*i", w) or w.startswith("--in-place") for w in t[1:]
        ):
            out += args[2:]
        elif c in ("cp", "mv", "install") and len(args) >= 3:
            out.append(args[-1])
        elif c == "tee":
            out += args[1:]
    return out


def me(d):
    return os.environ.get("EXAMPLETOOL_CALLER") or ("sess-" + (d.get("session_id") or "unknown")[:12])


def release(holder):
    for f in glob.glob(LOCKDIR + "/tree-*.json"):
        try:
            if json.load(open(f)).get("holder") == holder:
                os.unlink(f)
        except Exception:
            pass


def acquire(rels, holder):
    os.makedirs(LOCKDIR, exist_ok=True)
    with open(LOCKDIR + "/.tree.flock", "a") as fl:
        fcntl.flock(fl, fcntl.LOCK_EX)
        now = time.time()
        for r in rels:
            f = LOCKDIR + "/tree-" + hashlib.sha1(r.encode()).hexdigest() + ".json"
            try:
                cur = json.load(open(f))
            except Exception:
                cur = None
            if cur and cur.get("holder") != holder and now - cur.get("ts", 0) < TTL:
                print(
                    f"TREEGUARD: {r} is being edited by worker {cur['holder']} ({int(now - cur['ts'])}s ago; lock frees after "
                    f"{TTL // 60} min idle or at its Stop). Do not clobber it: pick another file, wait, or re-read the file and "
                    f"make a minimal Edit after it releases. Parallel whole-file writes lose work.",
                    file=sys.stderr,
                )
                return 2
        for r in rels:
            f = LOCKDIR + "/tree-" + hashlib.sha1(r.encode()).hexdigest() + ".json"
            tmp = f + ".tmp%d" % os.getpid()
            json.dump({"holder": holder, "path": r, "ts": now}, open(tmp, "w"))
            os.replace(tmp, f)
    return 0


def main():
    try:
        d = json.load(sys.stdin)
    except Exception:
        return 0
    try:
        ev = d.get("hook_event_name", "")
        holder = me(d)
        if ev in ("Stop", "SessionEnd", "SubagentStop"):
            release(holder)
            return 0
        tool, ti, cwd = d.get("tool_name"), d.get("tool_input") or {}, d.get("cwd")
        if tool in ("Edit", "Write", "MultiEdit"):
            cands = [ti.get("file_path")]
        elif tool == "Bash":
            cands = bash_targets(ti.get("command") or "")
        else:
            return 0
        rels = []
        for p in cands:
            r = rel_of(p, cwd)
            if r and r not in rels and (tool != "Bash" or tracked(r)):
                rels.append(r)
        return acquire(rels, holder) if rels else 0
    except Exception:
        return 0


if __name__ == "__main__":
    sys.exit(main())
