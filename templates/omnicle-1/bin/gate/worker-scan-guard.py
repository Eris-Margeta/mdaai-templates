#!/usr/bin/env python3
# worker-scan-guard.py: refuses a worker's search that would sweep a whole large folder tree.
# The worker launcher adds it as a hook that runs before every shell command of a worker.
# Without it, one broad search can stall a worker and fill its context with noise.
import json, os, re, sys

ROOT = "/opt/mdaai/hq"
BIG = (
    ROOT,
    ROOT + "/state",
    ROOT + "/state/workers",
    ROOT + "/state/jobs",
    ROOT + "/state/out",
    "/opt/mdaai/work",
    "/opt/mdaai/work/worktrees",
    "/opt/mdaai/work/tmp",
)
GREPS = ("grep", "egrep", "fgrep", "ugrep", "rg")
SHELLS = ("bash", "sh", "zsh")
KEYWORDS = ("if", "then", "do", "else", "elif", "while", "until", "!", "{", "}")
ASSIGN = re.compile(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", re.S)


def lex(s, i=0, closer=None):
    toks, word, subs, pending = [], None, [], []
    redirect = None
    quoted_word = False
    depth = 0
    n = len(s)

    def add(text):
        nonlocal word
        word = (word or "") + text

    def end_word():
        nonlocal word, subs, redirect, quoted_word
        if word is not None:
            if redirect in ("<<", "<<-"):
                tok = ["here", "", quoted_word, []]
                toks.append(tok)
                pending.append((word, redirect == "<<-", tok))
            elif redirect is None:
                toks.append(["w", word, subs])
            elif subs:
                toks.append(["sub", subs])
            redirect = None
        word, subs, quoted_word = None, [], False

    def substitution(j, stop):
        inner, j = lex(s, j, stop)
        subs.append(inner)
        add("$()")
        return j

    while i < n:
        c = s[i]
        if c == closer and (c == "`" or depth == 0):
            i += 1
            break
        if c == "\\":
            if s[i + 1 : i + 2] != "\n":
                add(s[i + 1 : i + 2])
                quoted_word = True
            i += 2
        elif c == "'":
            j = s.find("'", i + 1)
            j = n if j < 0 else j
            add(s[i + 1 : j])
            quoted_word = True
            i = j + 1
        elif c == '"':
            add("")
            quoted_word = True
            i += 1
            while i < n and s[i] != '"':
                if s[i] == "\\" and s[i + 1 : i + 2] in ('"', "\\", "$", "`", "\n"):
                    add(s[i + 1].strip("\n"))
                    i += 2
                elif s.startswith("$(", i):
                    i = substitution(i + 2, ")")
                elif s[i] == "`":
                    i = substitution(i + 1, "`")
                else:
                    add(s[i])
                    i += 1
            i += 1
        elif s.startswith("$(", i):
            i = substitution(i + 2, ")")
        elif c == "`":
            i = substitution(i + 1, "`")
        elif c == "#" and word is None:
            j = s.find("\n", i)
            i = n if j < 0 else j
        elif c in " \t":
            end_word()
            i += 1
        elif c in "<>" or s.startswith("&>", i):
            if word is not None and word.isdigit():
                word = None
            end_word()
            m = re.compile(r"<<<|<<-|<<|>>|>\||>&|<&|&>>|&>|<>|<|>").match(s, i)
            redirect = m.group(0)
            if redirect.startswith("<"):
                toks.append(["in"])
            i = m.end()
        elif c in ";&|()\n":
            end_word()
            m = re.compile(r"&&|\|\||\|&|[;&|()\n]").match(s, i)
            op = m.group(0)
            depth += {"(": 1, ")": -1}.get(op, 0)
            toks.append(["op", ";" if op == "\n" else op])
            i = m.end()
            if op == "\n":
                for delim, strip_tabs, tok in pending:
                    body = []
                    while i < n:
                        j = s.find("\n", i)
                        j = n if j < 0 else j
                        line, i = s[i:j], j + 1
                        if (line.lstrip("\t") if strip_tabs else line) == delim:
                            break
                        body.append(line)
                    tok[1] = "\n".join(body)
                    if not tok[2]:
                        for m2 in re.finditer(r"(?<!\\)\$\((?!\()", tok[1]):
                            tok[3].append(lex(tok[1], m2.end(), ")")[0])
                pending.clear()
        else:
            add(c)
            i += 1
    end_word()
    return toks, i


def expand(word, env):
    def sub(m):
        name = m.group(1) or m.group(2)
        return env[name] if env.get(name) is not None else m.group(0)

    return re.sub(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))", sub, word)


def resolve(word, cwd, env):
    p = os.path.expanduser(expand(word, env))
    if "$" in p or (not os.path.isabs(p) and cwd is None):
        return None
    if not os.path.isabs(p):
        p = os.path.join(cwd, p)
    parts = p.rstrip("/").split("/")
    while parts and parts[-1] in ("*", "**", "*.*"):
        parts.pop()
    return os.path.realpath("/".join(parts) or "/")


def whole_tree(path):
    for big in BIG:
        real = os.path.realpath(big)
        if real == path or real.startswith(path.rstrip("/") + "/"):
            return True
    return False


def split_args(args, short_with_value, long_with_value):
    flags, pos, i = [], [], 0
    while i < len(args):
        a = args[i]
        i += 1
        if a == "--":
            pos += args[i:]
            break
        if a.startswith("--"):
            name, eq, value = a.partition("=")
            if not eq and name in long_with_value and i < len(args):
                value, i = args[i], i + 1
            flags.append((name, value))
        elif a.startswith("-") and len(a) > 1:
            for k in range(1, len(a)):
                if a[k] in short_with_value:
                    value = a[k + 1 :]
                    if not value and i < len(args):
                        value, i = args[i], i + 1
                    flags.append(("-" + a[k], value))
                    break
                flags.append(("-" + a[k], ""))
        else:
            pos.append(a)
    return flags, pos


def search_targets(name, args, stdin_fed, via_xargs):
    default = [] if via_xargs else ["."]
    if name == "find":
        if "-maxdepth" in args:
            return []
        i = 0
        while i < len(args) and re.match(r"^-([HLP]|O\d|D)$", args[i]):
            i += 2 if args[i] == "-D" else 1
        start = []
        for a in args[i:]:
            if a.startswith("-") or a in ("(", "!", ")"):
                break
            start.append(a)
        return start or default
    if name == "du":
        flags, pos = split_args(
            args, "dBtX", ("--max-depth", "--block-size", "--threshold", "--exclude")
        )
        if any(f in ("--help", "--version", "--files0-from") for f, _ in flags):
            return []
        return pos or default
    if name == "rg":
        flags, pos = split_args(
            args,
            "efgtTABCmMdjrE",
            ("--regexp", "--file", "--glob", "--iglob", "--type", "--type-not", "--max-depth", "--maxdepth",
             "--max-count", "--max-columns", "--threads", "--replace", "--encoding", "--after-context",
             "--before-context", "--context", "--sort", "--sortr", "--max-filesize", "--color", "--type-add"),
        )
        names = {f for f, _ in flags}
        if names & {"--help", "--version", "--type-list", "-h", "-V"}:
            return []
        if any(f in ("-d", "--max-depth", "--maxdepth") and v == "1" for f, v in flags):
            return []
        if not names & {"--files", "-e", "-f", "--regexp", "--file"}:
            pos = pos[1:]
        return pos or ([] if stdin_fed else default)
    flags, pos = split_args(
        args,
        "efmABCdD",
        ("--regexp", "--file", "--max-count", "--after-context", "--before-context", "--context", "--directories",
         "--devices", "--include", "--exclude", "--exclude-dir", "--label"),
    )
    recursive = any(
        f in ("-r", "-R", "--recursive", "--dereference-recursive")
        or (f in ("-d", "--directories") and v == "recurse")
        for f, v in flags
    )
    if not recursive:
        return []
    if not any(f in ("-e", "-f", "--regexp", "--file") for f, _ in flags):
        pos = pos[1:]
    return pos or default


def unwrap(argv):
    via_xargs = False
    while argv:
        name = os.path.basename(argv[0])
        rest = argv[1:]
        if name in KEYWORDS or ASSIGN.match(argv[0]):
            argv = rest
        elif name in ("htim", "npx", "q", "heavy-lock") and "--" in rest:
            argv = rest[rest.index("--") + 1 :]
        elif name in ("sudo", "command", "env", "nice", "ionice", "time", "timeout", "exec", "nohup",
                      "xargs", "builtin", "stdbuf", "setsid"):
            takes = {
                "xargs": "InPLsdaE", "nice": "n", "ionice": "cnp", "timeout": "sk", "sudo": "ugC", "env": "uC",
            }.get(name, "")
            via_xargs = via_xargs or name == "xargs"
            while rest and rest[0].startswith("-"):
                k = 2 if len(rest[0]) == 2 and rest[0][1] in takes else 1
                rest = rest[k:]
            if name == "timeout":
                rest = rest[1:]
            argv = rest
        else:
            break
    return argv, via_xargs


def check_command(toks, cwd, env, piped, depth):
    words, heres, stdin_fed = [], [], piped
    for t in toks:
        if t[0] == "w":
            words.append(t[1])
            nested = t[2]
        elif t[0] == "sub":
            nested = t[1]
        elif t[0] == "here":
            heres.append(t[1])
            nested = t[3]
        else:
            stdin_fed = True
            continue
        for inner in nested:
            bad = check(inner, cwd, dict(env), depth + 1)
            if bad:
                return bad, cwd
    if words and all(ASSIGN.match(w) for w in words):
        for w in words:
            m = ASSIGN.match(w)
            value = expand(m.group(2), env)
            env[m.group(1)] = None if "$" in value else value
        return None, cwd
    argv, via_xargs = unwrap(words)
    if not argv:
        return None, cwd
    name, args = os.path.basename(argv[0]), argv[1:]
    if name in ("export", "local", "declare"):
        for w in args:
            m = ASSIGN.match(w)
            if m:
                env[m.group(1)] = expand(m.group(2), env)
    elif name in ("cd", "pushd"):
        dest = [a for a in args if a not in ("-L", "-P", "-e", "--")]
        if not dest:
            return None, os.path.expanduser("~") if name == "cd" else None
        return None, None if dest[0] == "-" else resolve(dest[0], cwd, env)
    elif name == "popd":
        return None, None
    elif name in SHELLS or name == "eval":
        scripts = []
        if name == "eval":
            scripts = [" ".join(args)]
        else:
            flag = next((k for k, a in enumerate(args) if re.match(r"^-[a-z]*c$", a)), None)
            if flag is not None:
                scripts = args[flag + 1 : flag + 2]
            elif all(a.startswith("-") for a in args):
                scripts = heres
        for script in scripts:
            bad = check(lex(script)[0], cwd, dict(env), depth + 1)
            if bad:
                return bad, cwd
    elif name in GREPS or name in ("find", "du"):
        for raw in search_targets(name, args, stdin_fed, via_xargs):
            path = resolve(raw, cwd, env)
            if path is not None and whole_tree(path):
                return "%s over %s" % (name, path), cwd
    return None, cwd


def check(toks, cwd, env, depth=0):
    if depth > 4:
        return None
    command, stack, piped = [], [], False
    for t in toks + [["op", ";"]]:
        if t[0] != "op":
            command.append(t)
            continue
        op = t[1]
        if command:
            bad, new_cwd = check_command(command, cwd, env, piped, depth)
            if bad:
                return bad
            if not (
                piped or op in ("|", "|&", "&")
            ):
                cwd = new_cwd
            command = []
            piped = False
        if op == "(":
            stack.append(cwd)
        elif op == ")" and stack:
            cwd = stack.pop()
        if op in ("|", "|&"):
            piped = True
        elif op != "(":
            piped = False
    return None


def main():
    if not os.environ.get("MDAAI_WORKER_ID"):
        return 0
    data = json.load(sys.stdin)
    if data.get("tool_name", "Bash") != "Bash":
        return 0
    cmd = (data.get("tool_input") or {}).get("command", "")
    bad = check(lex(cmd)[0], data.get("cwd") or os.getcwd(), dict(os.environ))
    if bad:
        sys.stderr.write(
            "WORKER-SCAN-GUARD WHY:SCAN %s is a search over a whole tree: name the file, or ls the folder and pick, or use git grep\n"
            % bad
        )
        return 2
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:
        sys.stderr.write("WARN worker-scan-guard fault (%s): allowing\n" % type(e).__name__)
        rc = 0
    sys.exit(rc)
