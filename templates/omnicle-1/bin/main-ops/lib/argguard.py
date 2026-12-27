# argguard.py: checks the options and words of a tool before the tool does anything.
# Tools import it in their first lines.
# sanitize-wrap.py uses it to refuse --help on a tool that does not know it.
# Without it, a mistyped option can start real work.
import os
import re
import sys


def head(path):
    with open(path, encoding="utf-8", errors="replace") as f:
        lines = f.read(65536).splitlines()
    if lines and lines[0].startswith("#!"):
        lines = lines[1:]
    out = []
    while lines and (lines[0].startswith("#") or (not lines[0].strip() and not out)):
        out.append(re.sub(r"^# ?", "", lines.pop(0)))
    while lines and not lines[0].strip():
        lines.pop(0)
    m = re.match(r"[rRuU]?(\"\"\"|''')", lines[0]) if lines else None
    if m:
        text = "\n".join(lines)[m.end() :]
        out += text.split(m.group(1), 1)[0].strip().splitlines()
    return "\n".join(out).strip("\n")


def parse(spec, args):
    flags, vals, low, high, free, dashdash = set(), set(), 0, 0, False, False
    for t in spec.split():
        if t == "--":
            dashdash = True
        elif t.startswith("-"):
            (vals if t.endswith("=") else flags).add(t.rstrip("="))
        else:
            m = re.fullmatch(r"(\d+)(?:-(\d+)|(\+)(\.\.\.)?)?", t)
            if not m:
                return "argguard: bad spec word %r" % t
            low = int(m.group(1))
            high = None if m.group(3) else int(m.group(2) or low)
            free = bool(m.group(4))
    n, bad, i = 0, None, 0
    while i < len(args):
        a = args[i]
        i += 1
        if free and n >= low:
            break
        if a in ("--help", "-h"):
            return "help"
        if a == "--":
            if dashdash:
                break
            bad = bad or "unknown option '--'"
        elif a.startswith("-") and len(a) > 1:
            name = a.split("=", 1)[0]
            sentence = re.search(r"\s", a) and "=" not in a
            if sentence or (re.fullmatch(r"-[0-9.]+", a) and a not in flags | vals):
                n += 1
            elif a in flags:
                pass
            elif name in vals:
                if a == name:
                    nxt = args[i] if i < len(args) else None
                    if nxt is None or nxt.startswith("--") or nxt == "-h" or nxt in flags | vals:
                        bad = bad or "option %s needs a value" % a
                    else:
                        i += 1
            else:
                bad = bad or "unknown option '%s'" % name
        else:
            n += 1
        if high is not None and n > high:
            bad = bad or "a word too many: '%s'" % a
    return bad


def check(spec, args=None, file=None):
    file = file or sys.argv[0]
    me = file.rsplit("/", 1)[-1]
    r = parse(spec, sys.argv[1:] if args is None else args)
    if r == "help":
        print(head(file))
        sys.exit(0)
    if r:
        sys.stderr.write("%s: %s; see %s --help\n" % (me, r.replace("\n", " "), me))
        sys.exit(2)



TOOLS_LIST = "state/rules/TOOLS.tsv"
GUARD = re.compile(r"argguard\.sh\"? *&& *argguard |argguard\.check\(")
TOOLS_DIR = "/bin/main-ops/"
HELP_WORD = re.compile(r"(?<![\w-])(?:--help|-h)(?![\w=-])")
HEREDOC = re.compile(r"(?<!<)<<(-?)[ \t]*(\\?)(['\"]?)([A-Za-z_]\w*)\3")
SHELLS = {"bash", "sh", "dash", "zsh"}
RUNNERS = {"python", "python3", "node", "perl"}
KEYWORDS = {"if", "then", "elif", "else", "do", "while", "until", "!", "{", "time"}
PREFIXES = {
    "env": ("-u", "-C", "-S"),
    "command": (),
    "builtin": (),
    "exec": ("-a",),
    "nohup": (),
    "setsid": (),
    "sudo": ("-u", "-g", "-p", "-C", "-D", "-R", "-T"),
    "nice": ("-n",),
    "ionice": ("-c", "-n"),
    "stdbuf": ("-i", "-o", "-e"),
    "timeout": ("-k", "-s", "--signal", "--kill-after"),
    "flock": ("-w", "-E", "--timeout", "--wait"),
    "xargs": ("-n", "-I", "-P", "-L", "-s", "-d", "-E", "-a"),
    "systemd-run": ("-u", "-p", "-E", "--unit", "--property", "--setenv"),
}
DASHDASH = {"q", "npx", "htim", "holy-time-is-money"}


def tool_names(tree):
    try:
        with open(os.path.join(tree, TOOLS_LIST), encoding="utf-8") as f:
            rows = [x.rstrip("\n").split("\t") for x in f if not x.startswith("#")]
    except OSError:
        return None
    prefix = TOOLS_DIR[1:]
    known, names = set(), set()
    for r in rows:
        if len(r) > 6 and r[1].startswith(prefix):
            name = r[1][len(prefix) :]
            known.add(name)
            if r[0] in ("tool", "guard") and r[6] == "open":
                names.add(name)
    top = tree + TOOLS_DIR
    for d, dirs, files in os.walk(top):
        dirs[:] = [x for x in dirs if x not in ("tests", "testdata", "fixtures", "__pycache__")]
        for f in files:
            path = os.path.join(d, f)
            name = os.path.relpath(path, top)
            if name in known or re.match(r"test[-_]", f):
                continue
            try:
                with open(path, encoding="utf-8", errors="replace") as h:
                    text = h.read()
            except OSError:
                continue
            if (text.startswith("#!") or os.access(path, os.X_OK)) and not GUARD.search(text):
                names.add(name)
    return names


TOKEN = re.compile(
    r"[ \t\r]+|(?P<redir>&>+|[<>]+&?)|(?P<cut>[;&|()\n]+)"
    r"|(?P<word>(?:[^\s;&|()<>\"'\\]+|\\.|\"(?:[^\"\\]|\\.)*\"|'[^']*')+)|.",
    re.S,
)
QUOTED = re.compile(r"\\(.)|\"((?:[^\"\\]|\\.)*)\"|'([^']*)'", re.S)


def segments(cmd):
    out, cur, comment = [], [], False
    for m in TOKEN.finditer(cmd):
        kind, w = m.lastgroup, m.group()
        if kind == "cut" and (not comment or "\n" in w):
            comment = False
            if cur:
                out.append(cur)
            cur = []
        elif comment or kind is None:
            continue
        elif kind == "word" and w[0] == "#":
            comment = True
        elif kind == "word" and re.search(r"[\"'\\]", w):
            cur.append(QUOTED.sub(lambda q: q.group(1) or q.group(2) or q.group(3) or "", w))
        else:
            cur.append(w)
    if cur:
        out.append(cur)
    return out


def split_heredocs(cmd):
    out, fed, wait = [], [], []
    for line in cmd.split("\n"):
        if wait:
            dash, word, shell, body = wait[0]
            if (line.lstrip("\t") if dash else line) == word:
                if shell:
                    fed.append("\n".join(body))
                wait.pop(0)
            else:
                body.append(line)
            continue
        out.append(line)
        for m in HEREDOC.finditer(line):
            before = re.split(r"[;&|(]", line[: m.start()])[-1].split()
            shell = bool(before) and os.path.basename(before[0]) in SHELLS
            wait.append((m.group(1), m.group(4), shell, []))
    return "\n".join(out), fed


def substitutions(cmd):
    out, i, n, dq = [], 0, len(cmd), False
    while i < n:
        c = cmd[i]
        if c == "\\":
            i += 2
            continue
        if c == '"':
            dq = not dq
        elif c == "'" and not dq:
            j = cmd.find("'", i + 1)
            i = n if j < 0 else j + 1
            continue
        elif c == "`":
            j = cmd.find("`", i + 1)
            if j < 0:
                break
            out.append(cmd[i + 1 : j])
            i = j + 1
            continue
        elif c == "$" and cmd[i + 1 : i + 2] == "(":
            depth, j, q = 1, i + 2, ""
            while j < n and depth:
                d = cmd[j]
                if d == "\\" and q != "'":
                    j += 1
                elif q:
                    q = "" if d == q else q
                elif d in "'\"":
                    q = d
                else:
                    depth += (d == "(") - (d == ")")
                j += 1
            out.append(cmd[i + 2 : j - 1 if not depth else j])
            i = j
            continue
        i += 1
    return out


class ToolCalls:

    def __init__(self, home):
        self.home = home
        self.lists = {}
        self.vars = {}
        self.found = None

    def names(self, tree):
        if tree not in self.lists:
            self.lists[tree] = tool_names(tree)
        return self.lists[tree]

    def expand(self, word):
        out = [word.replace("{}", "*")]
        for m in re.finditer(r"\$(?:\{([A-Za-z_]\w*)[^}]*\}|([A-Za-z_]\w*))", word):
            vals = self.vars.get(m.group(1) or m.group(2), ["*"])
            out = [o.replace(m.group(0), v, 1) for o in out for v in vals][:500]
        return out

    def place(self, word, cwd, by_path):
        if "/" not in word:
            if by_path:
                for d in os.environ.get("PATH", "").split(":"):
                    if d and os.access(os.path.join(d, word), os.X_OK):
                        cwd = d
                        break
                else:
                    return None
        p = os.path.normpath(os.path.join(cwd, os.path.expanduser(word)))
        if "*" not in p:
            p = os.path.realpath(p)
        i = p.rfind(TOOLS_DIR)
        return (p[:i], p[i + len(TOOLS_DIR) :]) if i >= 0 else None

    def unguarded(self, tree, name):
        own = self.names(tree)
        names = own if own is not None else self.names(self.home) or set()
        if re.search(r"[*?\[]", name):
            pat = re.escape(name).replace(r"\*", ".*").replace(r"\?", ".")
            pat = re.sub(r"\\\[.*?\\\]", ".", pat)
            return any(re.fullmatch(pat, x) for x in names)
        if name in names:
            return True
        if own is None:
            try:
                with open(tree + TOOLS_DIR + name, encoding="utf-8", errors="replace") as f:
                    text = f.read()
                return not re.search(r"argguard|parse_args|--help|\"-h\"", text)
            except OSError:
                return False
        return False

    def call(self, seg, cwd, depth):
        i, n = 0, len(seg)
        while i < n:
            w = seg[i]
            base = os.path.basename(w)
            if w in KEYWORDS or re.match(r"^[A-Za-z_]\w*\+?=", w):
                i += 1
            elif base in PREFIXES:
                i += 1
                while i < n and (seg[i].startswith("-") or re.match(r"^[A-Za-z_]\w*=", seg[i])):
                    i += 2 if seg[i] in PREFIXES[base] else 1
                if base in ("timeout", "flock"):
                    i += 1
            else:
                break
        if i >= n:
            return
        w, args, by_path = seg[i], seg[i + 1 :], True
        base = os.path.basename(w)
        if base == "eval":
            self.scan(" ".join(args), cwd, depth + 1)
            return
        if base in SHELLS or base in RUNNERS or w in ("source", "."):
            j = 0
            while j < len(args) and args[j].startswith("-") and args[j] != "-":
                a = args[j]
                if re.match(r"^-[a-zA-Z]*c$", a) and base in SHELLS:
                    rest = [x for x in args[j + 1 :] if not x.startswith("-")]
                    if rest:
                        self.scan(rest[0], cwd, depth + 1)
                    return
                if base in RUNNERS and a in ("-c", "-m", "-e"):
                    return
                j += 2 if a in ("-o", "-O", "-X", "-W", "--rcfile") else 1
            if j >= len(args):
                return
            w, args, by_path = args[j], args[j + 1 :], False
            base = os.path.basename(w)
        elif base == "find":
            for k, a in enumerate(args):
                if a in ("-exec", "-execdir", "-ok"):
                    self.call(args[k + 1 :], cwd, depth)
            return
        tail = []
        if "--" in args:
            k = args.index("--")
            args, tail = args[:k], args[k + 1 :]
        tool = False
        for value in self.expand(w):
            at = self.place(value, cwd, by_path)
            if not at:
                continue
            tool = True
            if ("--help" in args or "-h" in args) and self.unguarded(*at):
                self.found = at
                return
        if tail and (tool or base in DASHDASH):
            self.call(tail, cwd, depth)

    def scan(self, cmd, cwd, depth=0):
        if depth > 5 or not HELP_WORD.search(cmd):
            return
        text, fed = split_heredocs(cmd.replace("\\\n", " "))
        for seg in segments(text):
            if seg[0] == "for" and seg[2:3] == ["in"]:
                self.vars[seg[1]] = [v for w in seg[3:] for v in self.expand(w)]
                continue
            if all(re.match(r"^[A-Za-z_]\w*=", w) for w in seg):
                for w in seg:
                    k, v = w.split("=", 1)
                    self.vars[k] = ["*"] if v.endswith("$") or "`" in v else self.expand(v)
                continue
            k = 1 if seg[0] in KEYWORDS and len(seg) > 1 else 0
            if seg[k] in ("cd", "pushd"):
                to = [a for a in seg[k + 1 :] if not a.startswith("-")]
                if to:
                    cwd = os.path.join(cwd, os.path.expanduser(self.expand(to[0])[0]))
                continue
            self.call(seg, cwd, depth)
            if self.found:
                return
        for part in fed + substitutions(text):
            self.scan(part, cwd, depth + 1)
            if self.found:
                return


def refusal(cmd, cwd, home):
    calls = ToolCalls(home)
    if "main-ops" not in cmd and "bin/main-ops" not in cwd:
        if not any(os.path.basename(x) in cmd for x in calls.names(home) or ()):
            return None
    calls.scan(cmd, cwd)
    if not calls.found:
        return None
    tree, name = calls.found
    if "*" in name:
        return (
            "TOOL-HELP: this calls tools under bin/main-ops with --help or -h, and some of them have no argument "
            "guard (%s): they could start their real work. Nothing was run. Read the head of the files instead: "
            "head -30 bin/main-ops/<tool>" % TOOLS_LIST
        )
    text = ""
    for root in (tree, home):
        try:
            text = "\n".join(head(root + TOOLS_DIR + name).split("\n")[:40])[:3500]
            break
        except OSError:
            continue
    return (
        "TOOL-HELP: bin/main-ops/%s has no argument guard (%s): --help or -h could start its real work. "
        "Nothing was run. The head of its file:\n%s"
        % (name, TOOLS_LIST, text or "(no text at its top)")
    )
