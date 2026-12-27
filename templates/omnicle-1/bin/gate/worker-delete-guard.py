#!/usr/bin/env python3
# worker-delete-guard.py: refuses a recursive delete by a worker outside its own work and temp folders.
# Runs as a hook of the AI session before a worker's shell command.
# Without it, one wrong path can destroy work that belongs to someone else.
import fnmatch, json, os, posixpath, re, shlex, sys

SEP = {";", "&&", "||", "|", "&", "\n", "(", ")"}
WRAP = {"sudo", "command", "env", "nice", "time", "exec", "nohup", "xargs", "builtin"}
SAFE_TOOLS = ("/bin/main-ops/gc", "/bin/main-ops/offload")


def split_tokens(cmd):
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()")
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur = [], []
    for t in lex:
        if t in SEP or set(t) <= set(";&|()"):
            if cur:
                out.append(cur)
            out.append(t)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def split_segments(cmd):
    return [x for x in split_tokens(cmd) if isinstance(x, list)]


def resolve(p, cwd):
    p = os.path.expanduser(os.path.expandvars(p))
    if "$" in p or "`" in p:
        return None
    if not os.path.isabs(p):
        if cwd is None:
            return None
        p = os.path.join(cwd, p)
    star = re.search(r"[*?\[]", p)
    base = p[: star.start()] if star else p
    rest = p[star.start() :] if star else ""
    if star and "/" in base and not base.endswith("/"):
        base, tail = base.rsplit("/", 1)
        rest = tail + rest
    return os.path.join(os.path.realpath(base), rest) if rest else os.path.realpath(base)


MAC_DENY = ("~/Desktop", "~/archive", "~/Documents", "~/.ssh", "~/Library/Keychains")


def mac_norm(p):
    p = re.sub(r"^\$\{?HOME\}?(?=/|$)", "~", p)
    if "$" in p or "`" in p:
        return None
    m = re.match(r"^/Users/[^/*?\[]+(/.*|)$", p) or re.match(r"^/Users/\*(/.*|)$", p)
    if m:
        p = "~" + m.group(1)
    return p


def resolve_mac(p, cwd):
    p = mac_norm(p)
    if p is None:
        return None
    if not (p.startswith("~") or p.startswith("/")):
        if cwd is None:
            return None
        p = cwd.rstrip("/") + "/" + p
    if p == "~" or p.startswith("~/"):
        q = posixpath.normpath("/H" + p[1:])
        return "~" + q[2:] if q == "/H" or q.startswith("/H/") else q
    return posixpath.normpath(p)


def mac_denied(p):
    if p in ("~", "~/"):
        return True
    if p.startswith("~/") and re.search(r"[*?\[]", p[2:].split("/")[0]):
        return True
    f = p.casefold()
    return any(f.startswith(d.casefold()) for d in MAC_DENY)


def mac_globs(brief):
    g = []
    try:
        for line in open(brief, errors="replace"):
            m = re.match(r"^\s*DELETE-OK:\s*(\S+)\s+\S", line)
            if m:
                n = mac_norm(m.group(1))
                if n and n.startswith("~/"):
                    g.append(n)
    except OSError:
        pass
    return g


def mac_payload(seg):
    s = seg
    while s and (s[0] in WRAP or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", s[0])):
        s = s[1:]
    if not s or os.path.basename(s[0]) != "mac-run.sh" or "--" not in s:
        return None
    return " ".join(s[s.index("--") + 1 :])


def delete_targets(seg, cwd):
    via_xargs = False
    while seg and (seg[0] in WRAP or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", seg[0])):
        if seg[0] == "xargs":
            via_xargs = True
            seg = seg[1:]
            while seg and seg[0].startswith("-"):
                takes = seg[0] in ("-I", "-n", "-P", "-L", "-s", "-d", "-a", "-E")
                seg = seg[2:] if takes else seg[1:]
            continue
        seg = seg[1:]
    if not seg:
        return None
    name = os.path.basename(seg[0])
    args = seg[1:]
    if name in ("bash", "sh", "zsh") and "-c" in args:
        i = args.index("-c")
        return ["\0nested:" + args[i + 1]] if i + 1 < len(args) else None
    if name == "rm":
        rec = any(
            a in ("--recursive",) or (re.match(r"^-[A-Za-z]+$", a) and re.search(r"[rR]", a))
            for a in args
        )
        if not rec:
            return None
        pos = [a for a in args if not a.startswith("-")]
        return ["\0unresolved"] if via_xargs or not pos else pos
    if name == "find":
        if not (
            "-delete" in args
            or any(
                a == "-exec"
                and i + 1 < len(args)
                and os.path.basename(args[i + 1]) in ("rm", "unlink", "shred")
                for i, a in enumerate(args)
            )
        ):
            return None
        t = []
        for a in args:
            if a.startswith("-") or a in ("(", "!"):
                break
            t.append(a)
        return t or ["."]
    if name == "git":
        a2, base = list(args), cwd
        while a2 and a2[0].startswith("-"):
            if a2[0] == "-C" and len(a2) > 1:
                base = a2[1]
                a2 = a2[2:]
            else:
                a2 = a2[1:]
        if a2 and a2[0] == "clean":
            fl = "".join(a[1:] for a in a2[1:] if re.match(r"^-[A-Za-z]+$", a)) + " ".join(
                a for a in a2[1:] if a.startswith("--")
            )
            if ("f" in fl or "--force" in fl) and (re.search(r"[xXd]", fl) or "--" in fl):
                paths = [a for a in a2[1:] if not a.startswith("-")]
                if base is None:
                    return ["\0unresolved"]
                return [base] if not paths else [os.path.join(base, p) for p in paths]
        return None
    if name == "rsync":
        if any(a.startswith("--delete") or a == "--remove-source-files" for a in args):
            pos = [a for a in args if not a.startswith("-")]
            return pos[-1:] if pos else None
        return None
    if name == "truncate":
        t = [a for a in args if not a.startswith("-")]
        return [x for x in t if cwd is None or os.path.isdir(os.path.join(cwd, x))] or None
    return None


def brief_globs(brief):
    g = []
    try:
        for line in open(brief, errors="replace"):
            m = re.match(r"^\s*DELETE-OK:\s*(\S+)\s+\S", line)
            if m:
                p = os.path.expanduser(m.group(1))
                g.append(p)
                for link in ("/opt/mdaai/hq", "/opt/mdaai/work"):
                    if p.startswith(link + "/"):
                        g.append(os.path.realpath(link) + p[len(link) :])
    except OSError:
        pass
    return g


def inside(p, root):
    return p == root or p.startswith(root.rstrip("/") + "/")


def cd_target(seg, cwd, mac=False):
    if not seg or seg[0] not in ("cd", "pushd", "popd"):
        return False
    args = [a for a in seg[1:] if a not in ("-L", "-P", "-e", "--")]
    if mac:
        if seg[0] == "popd" or not args or args[0] == "-":
            return None
        return resolve_mac(args[0], cwd)
    if (
        seg[0] == "popd"
        or not args
        or args[0] == "-"
        or cwd is None
        and not os.path.isabs(os.path.expanduser(os.path.expandvars(args[0])))
    ):
        return None
    return resolve(args[0], cwd)


def check(cmd, cwd, scopes, globs, depth=0, mac=False, brief=""):
    stack, items = [], split_tokens(cmd)
    for k, seg in enumerate(items):
        if seg == "(":
            stack.append(cwd)
            continue
        if seg == ")":
            cwd = stack.pop() if stack else cwd
            continue
        if not isinstance(seg, list):
            continue
        nc = cd_target(seg, cwd, mac)
        if nc is not False:
            nxt = items[k + 1] if k + 1 < len(items) else None
            prv = items[k - 1] if k > 0 else None
            if nxt not in ("|", "&") and prv != "|":
                cwd = nc
            continue
        s = seg
        while s and (s[0] in WRAP or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", s[0])):
            s = s[1:]
        if s and s[0].endswith(SAFE_TOOLS):
            continue
        if not mac:
            pl = mac_payload(seg)
            if pl is not None:
                if depth < 3:
                    r = check(pl, None, [], mac_globs(brief), depth + 1, True, brief)
                    if r:
                        return "mac-run: " + r
                continue
        tg = delete_targets(seg, cwd)
        for raw in tg or []:
            if raw.startswith("\0nested:"):
                if depth < 3:
                    r = check(raw[8:], cwd, scopes, globs, depth + 1, mac, brief)
                    if r:
                        return r
                continue
            if raw == "\0unresolved":
                return " ".join(s) + " (unresolved targets)"
            p = resolve_mac(raw, cwd) if mac else resolve(raw, cwd)
            if p is None:
                return raw + " (unresolved variable)"
            if mac and mac_denied(p):
                return p + " (protected Mac path, never deletable)"
            if any(inside(p, sc) for sc in scopes):
                continue
            if any(
                fnmatch.fnmatch(p, g) or inside(p, g.rstrip("*").rstrip("/"))
                for g in globs
                if g.strip("*/")
            ):
                continue
            return p
    return None


def mem_tmpdir_scope(wid, tmpdir):
    if not tmpdir or not wid or "/" in wid or wid in (".", ".."):
        return None
    root = os.path.realpath("/dev/shm/mdaai-scratch")
    real = os.path.realpath(tmpdir)
    parent, base = os.path.split(real)
    if parent != root:
        return None
    if base == wid or re.fullmatch(re.escape(wid) + r"\.[0-9a-f]{6}", base):
        return real
    return None


def main():
    wid = os.environ.get("MDAAI_WORKER_ID", "")
    if not wid:
        return 0
    data = json.load(sys.stdin)
    if data.get("tool_name", "Bash") != "Bash":
        return 0
    cmd = (data.get("tool_input") or {}).get("command", "")
    cwd = data.get("cwd") or os.getcwd()
    scopes = [os.path.realpath(os.environ.get("TMPDIR_SCOPE") or "/opt/mdaai/work/tmp/" + wid)]
    mem_scope = mem_tmpdir_scope(wid, os.environ.get("TMPDIR", ""))
    if mem_scope:
        scopes.append(mem_scope)
    wt = os.environ.get("MDAAI_WORKER_CWD", "")
    if wt.startswith("/opt/mdaai/work/worktrees/"):
        scopes.append(os.path.realpath(wt))
    scopes.append(os.path.realpath("/opt/mdaai/work/worktrees/" + wid))
    brief = os.environ.get("MDAAI_BRIEF", "")
    bad = check(cmd, cwd, scopes, brief_globs(brief), brief=brief)
    if bad:
        sys.stderr.write(
            "WORKER-DELETE-GUARD: %s outside scope; use bin/main-ops/gc --apply or add DELETE-OK to the brief\n"
            % bad
        )
        return 2
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:
        sys.stderr.write(
            "WARN worker-delete-guard crashed (%s: %s): allowing\n" % (type(e).__name__, e)
        )
        rc = 0
    sys.exit(rc)
