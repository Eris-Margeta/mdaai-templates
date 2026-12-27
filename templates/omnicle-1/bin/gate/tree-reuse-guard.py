#!/usr/bin/env python3
# tree-reuse-guard.py: refuses a long test or check run when the same files have already passed it.
# Runs as a hook of the AI session before shell commands; bg calls it too.
# Without it, time is spent testing code again when nothing has changed.
"""tree-reuse-guard.

A known heavy step for a repo/commit whose git TREE already has a PASS for that exact step is REFUSED:
  WHY:TREE-REUSE <tree> PASS from <commit> at <time>
Heavy steps: `bun|pnpm|npm run verify` (pnpm verify), `ci-local <wt> ...`, gradle/gradlew test tasks, `cargo test`
(repo = cwd / `cd X`, rev = HEAD, only when the checkout is clean: a dirty tree is never refused).
PASS evidence = bin/main-ops/treecache get (its own store).
Override (logged to .htim/steps.tsv): HTIM_RERUN=1 HTIM_RERUN_REASON='<why>' <cmd> (in the command or the env).

Modes:
  (no args)                                  PreToolUse Bash hook (stdin JSON); exit 2 = refused
  --check <cwd> -- <argv...>                 bin/main-ops/bg before launch; exit 2 = refused (message on stderr)
  --begin <cwd> <snapfile> -- <argv...>      bg unit start: snapshot repo/HEAD/tree of the heavy steps it will run
  --record <snapfile> <rc> <wall> <log>      bg unit end: put PASS (rc 0) / FAIL into treecache when HEAD unchanged + clean
"""

import json
import os
import re
import shlex
import sys
from importlib.machinery import SourceFileLoader
from pathlib import Path

HERE = Path(__file__).resolve().parent
HINT = re.compile(r"verify|ci-local|gradle|cargo")
TEST_TASK = re.compile(r"(^|:)(test\w*|\w*Test|check)$")
SEPS = {";", "&&", "||", "|", "&", "\n", "(", ")"}


def tc():
    import importlib.util

    ld = SourceFileLoader("treecache", str(HERE.parent / "main-ops/treecache"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("treecache", ld))
    ld.exec_module(m)
    return m


def tokens(cmd):
    lx = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()")
    lx.whitespace_split = True
    lx.commenters = ""
    try:
        return list(lx)
    except ValueError:
        return cmd.split()


REDIR = re.compile(
    r"(?<![^\s;&|(])(?:\d*>&\d+|&>>?\s*[^\s;&|]+|\d*>>?\s*[^\s;&|]+|\d*<\s*[^\s;&|]+)"
)


def segments(cmd):
    seg = []
    for t in tokens(REDIR.sub(" ", cmd)):
        if t in SEPS or set(t) <= set(";&|()"):
            if seg:
                yield seg
            seg = []
        else:
            seg.append(t)
    if seg:
        yield seg


ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def strip(seg, env):
    t = list(seg)
    while t:
        b = os.path.basename(t[0])
        if ASSIGN.match(t[0]):
            k, v = t[0].split("=", 1)
            env[k] = v
            t = t[1:]
        elif b in (
            "then",
            "do",
            "else",
            "time",
            "exec",
            "command",
            "nohup",
            "setsid",
            "stdbuf",
            "unbuffer",
            "heavy",
            "!",
        ):
            t = t[1:]
        elif b == "env":
            t = t[1:]
            while t and (t[0].startswith("-") or ASSIGN.match(t[0])):
                if ASSIGN.match(t[0]):
                    k, v = t[0].split("=", 1)
                    env[k] = v
                t = t[1:]
        elif b in ("nice", "ionice", "timeout", "chrt", "taskset", "flock"):
            t = t[1:]
            while t and (t[0].startswith("-") or re.match(r"^[0-9.]+[smhd]?$", t[0])):
                t = t[1:]
        elif (
            (b == "htim" and t[1:2] == ["wait-active"])
            or (b in ("npx", "bunx") and t[1:3] == ["holy-time-is-money", "wait-active"])
            or b == "q"
        ):
            t = t[t.index("--") + 1 :] if "--" in t else []
        else:
            return t
    return t


def git(repo, *a):
    import subprocess

    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else None


def clean_head(repo):
    if not Path(repo).is_dir():
        return None
    st = git(repo, "status", "--porcelain")
    if st is None or st:
        return None
    return git(repo, "rev-parse", "HEAD")


def detect(cmd, cwd, env=None, depth=0):
    out = []
    env = {} if env is None else env
    cwd = str(cwd)
    if depth > 3 or not HINT.search(cmd):
        return out
    for seg in segments(cmd):
        t = strip(seg, env)
        if not t:
            continue
        b = os.path.basename(t[0])
        if b == "cd" and len(t) > 1:
            cwd = os.path.normpath(os.path.join(cwd, os.path.expanduser(t[1])))
            continue
        if b == "bg":
            continue
        if b in ("bash", "sh") and "-c" in t[1:] and t.index("-c") + 1 < len(t):
            out += detect(t[t.index("-c") + 1], cwd, env, depth + 1)
            continue
        step = repo = None
        kind = "step"
        if t[:3] in (
            ["bun", "run", "verify"],
            ["pnpm", "run", "verify"],
            ["npm", "run", "verify"],
        ) or t[:2] == ["pnpm", "verify"]:
            step, repo = shlex.join(t), cwd
        elif t[:2] == ["cargo", "test"]:
            step, repo = shlex.join(t), cwd
        elif b in ("gradle", "gradlew") and any(
            TEST_TASK.search(x) for x in t[1:] if not x.startswith("-")
        ):
            step, repo = shlex.join(t), cwd
        elif b == "ci-local" and len(t) > 1 and not t[1].startswith("-"):
            keep, i = [], 2
            while i < len(t):
                if t[i] in ("--id", "--where", "--parallel") and i + 1 < len(t):
                    i += 2
                    continue
                if t[i] not in ("--keep", "--no-cache"):
                    keep.append(t[i])
                i += 1
            step = "ci-local " + " ".join(keep) if keep else "ci-local"
            repo = os.path.normpath(os.path.join(cwd, t[1]))
        if step:
            head = clean_head(repo)
            if head:
                out.append(
                    {"kind": kind, "step": step, "repo": repo, "rev": head, "env": env, "cmd": step}
                )
    return out


def verdict(cmd, cwd):
    if not HINT.search(cmd or ""):
        return 0, ""
    hits = detect(cmd, cwd)
    if not hits:
        return 0, ""
    T = tc()
    for h in hits:
        v = T.get(h["repo"], h["rev"], h["step"])
        if not v:
            continue
        env = {**os.environ, **h["env"]}
        reason = (env.get("HTIM_RERUN_REASON") or "").strip()
        if env.get("HTIM_RERUN") == "1" and reason:
            T.htim_log(
                "RERUN %s tree=%s pass_from=%s reason=%s"
                % (h["step"], v["tree"][:12], str(v.get("commit"))[:12], reason)
            )
            continue
        msg = (
            "REFUSED WHY:TREE-REUSE %s PASS from %s at %s: '%s' already passed on this identical tree (%ss, %s). "
            "Nothing changed since: reuse that result (bin/main-ops/treecache get %s %s '%s'). "
            "A deliberate rerun: HTIM_RERUN=1 HTIM_RERUN_REASON='<why>' %s%s"
            % (
                v["tree"],
                str(v.get("commit"))[:40],
                v.get("at") or "-",
                h["step"],
                int(float(v.get("wall") or 0)),
                v.get("source") or "treecache",
                h["repo"],
                h["rev"][:12],
                h["step"],
                h["cmd"],
                " (HTIM_RERUN=1 needs HTIM_RERUN_REASON)" if env.get("HTIM_RERUN") == "1" else "",
            )
        )
        return 2, msg
    return 0, ""


def argv_cmd(argv):
    if argv and argv[0] == "--":
        argv = argv[1:]
    return shlex.join(argv)


def main(args):
    if args[:1] == ["--check"] and len(args) >= 3:
        rc, msg = verdict(argv_cmd(args[2:]), args[1])
        if rc:
            print(msg, file=sys.stderr)
        return rc
    if args[:1] == ["--begin"] and len(args) >= 4:
        snap = []
        for h in detect(argv_cmd(args[3:]), args[1]):
            tree = git(h["repo"], "rev-parse", h["rev"] + "^{tree}")
            snap.append({"repo": h["repo"], "head": h["rev"], "tree": tree, "step": h["step"]})
        if snap:
            Path(args[2]).write_text(json.dumps(snap))
        return 0
    if args[:1] == ["--record"] and len(args) == 5:
        p = Path(args[1])
        if not p.is_file():
            return 0
        T = tc()
        for h in json.loads(p.read_text()):
            if clean_head(h["repo"]) != h["head"]:
                continue
            T.put(
                h["repo"],
                h["head"],
                h["step"],
                "PASS" if args[2] == "0" else "FAIL",
                log=args[4],
                wall=args[3],
            )
        return 0
    if args:
        print(__doc__, file=sys.stderr)
        return 2
    try:
        d = json.load(sys.stdin)
    except ValueError:
        return 0
    if d.get("tool_name") != "Bash":
        return 0
    cmd = (d.get("tool_input") or {}).get("command") or ""
    try:
        rc, msg = verdict(cmd, d.get("cwd") or os.getcwd())
    except Exception as e:
        print("tree-reuse-guard: internal error %s (allowed)" % e, file=sys.stderr)
        return 0
    if rc:
        print(msg, file=sys.stderr)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
