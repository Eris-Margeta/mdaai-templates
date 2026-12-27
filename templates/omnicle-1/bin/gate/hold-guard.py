#!/usr/bin/env python3
# hold-guard.py: refuses to put a card on hold without saying when the hold ends.
# Runs as a hook of the AI session before file writes and shell commands.
# Without it, a card can wait for ever because nobody remembers why it was stopped.
import json
import os
import re
import sys

LIST = "AUTOLAND-HOLD-CARDS"
CARD = r"[A-Z]\d{4}-[A-Z0-9][A-Za-z0-9-]*"
COND = re.compile(
    r"\d{4}-\d\d-\d\d(?:[ T]\d\d:\d\d(?::\d\d)?(?: ?Z)?)?"
    r"|(?:file|nofile):(?!/)(?!\S*\.\.)\S+"
    r"|%s(?:(?:[,\s]|\band\b)+%s)*" % (CARD, CARD)
)
UNTIL = re.compile(r"\bHOLD-UNTIL:\s*(.*)")
FILTERS = {"grep", "sort", "uniq", "head", "tail"}
SCRATCH = ("/tmp/", "/opt/mdaai/work/tmp/")


def _root():
    return os.path.normpath(os.environ.get("MDAAI_ROOT") or "/opt/mdaai/hq")


def _conditioned(line):
    found = UNTIL.findall(line)
    return len(found) == 1 and COND.fullmatch(found[0].strip()) is not None


def _hold_ok(text):
    found = [ln for ln in text.split("\n") if "HOLD-UNTIL:" in ln]
    return len(found) == 1 and _conditioned(found[0])


def _list_ok(text, old=""):
    have = set(old.split("\n"))
    return all(
        _conditioned(ln)
        for ln in text.split("\n")
        if ln.strip() and not ln.lstrip().startswith("#") and ln not in have
    )


def _read(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(1 << 20)
    except OSError:
        return None


def _path(word, cwd):
    return os.path.normpath(os.path.join(cwd, os.path.expanduser(word)))


def _kind(path):
    if not path.startswith(_root() + os.sep) and path.startswith(SCRATCH):
        return None
    parent, name = os.path.split(path)
    if name.endswith(".hold") and ("/" + parent).endswith("/state/autoland"):
        return "hold"
    if name == LIST and ("/" + parent).endswith("/state/main"):
        return "list"
    return None


TOKEN = re.compile(
    r"""(?P<cont>\\\n)
    |(?P<nl>\n)
    |(?P<space>[ \t\r]+)
    |(?P<comment>(?<![^\s;&|()])\#[^\n]*)
    |(?P<heredoc><<-?(?!<)[ \t]*(?P<q>['"]?)\\?(?P<tag>[A-Za-z_][\w.-]*)(?P=q))
    |(?P<redir>(?:\d|&)?>>|(?:\d|&)?>\||&>|\d?>&|\d?>|<<<|<)
    |(?P<sep>&&|\|\||\|&|[;&|()])
    |(?P<word>(?:\$'(?:\\.|[^'\\])*'|'[^']*'|"(?:\\.|[^"\\])*"|\\.|[^\s;&|()<>'"\\])+)
    |(?P<other>.)""",
    re.S | re.X,
)
PIECE = re.compile(
    r"""\$'((?:\\.|[^'\\])*)'|'([^']*)'|"((?:\\.|[^"\\])*)"|\\(.)|([^'"\\$]+|\$)""", re.S
)


def _unquote(word):
    out = []
    for ansi, single, double, escaped, plain in PIECE.findall(word):
        if ansi:
            out.append(ansi.replace("\\n", "\n").replace("\\'", "'"))
        elif double:
            out.append(re.sub(r'\\([\\"$`])', r"\1", double))
        else:
            out.append(single or escaped or plain)
    return "".join(out)


def _parse(command):
    cmds, words, redirs, stdin, pending = [], [], [], [], []
    redir = None
    pos = 0

    def flush(piped=False):
        nonlocal words, redirs, stdin
        if words or redirs or stdin:
            cmds.append((words, redirs, stdin, piped))
        words, redirs, stdin = [], [], []

    while pos < len(command):
        m = TOKEN.match(command, pos)
        pos = m.end()
        kind, text = m.lastgroup, m.group()
        if kind == "word":
            if redir == "<<<":
                stdin.append(_unquote(text))
            elif redir and redir != "<":
                redirs.append((redir, _unquote(text)))
            elif not redir:
                words.append(_unquote(text))
            redir = None
        elif kind == "redir":
            redir = text
        elif kind == "heredoc":
            pending.append((m.group("tag"), stdin))
        elif kind == "sep":
            flush(text in ("|", "|&"))
        elif kind == "nl":
            for tag, into in pending:
                end = re.compile(r"^\t*%s$" % re.escape(tag), re.M).search(command, pos)
                into.append(command[pos : end.start() if end else len(command)])
                pos = end.end() + 1 if end else len(command)
            pending = []
            flush()
    flush()
    return cmds


def _sed_only_deletes(args):
    scripts = [
        a for a in args if re.fullmatch(r"(?:\d+|\$|/(?:\\.|[^/])*/)(?:,(?:\d+|\$))?\s*d", a)
    ]
    others = [
        a for a in args if not a.startswith("-") and a not in scripts and not a.endswith(LIST)
    ]
    return bool(scripts) and not others


def check_command(command, cwd, depth=0):
    env, written, pipe = {}, {}, []
    piped_before = False
    for words, redirs, stdin, piped in _parse(command):

        def expand(word):
            return re.sub(r"\$\{?(\w+)\}?", lambda m: env.get(m.group(1), m.group(0)), word)

        words = [expand(w) for w in words]
        while words and re.match(r"[A-Za-z_]\w*=", words[0]):
            name, value = words.pop(0).split("=", 1)
            env[name] = value
        while words and words[0] in (
            "sudo",
            "command",
            "exec",
            "nohup",
            "env",
            "then",
            "do",
            "else",
            "{",
            "!",
        ):
            words = words[1:]
        name = os.path.basename(words[0]) if words else ""
        args = words[1:]
        plain = [a for a in args if not a.startswith("-")]
        if not piped_before:
            pipe = []
        piped_before = piped
        pipe.extend(stdin)
        if name in ("echo", "printf"):
            body = args[1:] if args[:1] in (["-e"], ["-n"], ["--"]) else args
            pipe.append(" ".join(body).replace("\\n", "\n"))
        elif name == "cat":
            pipe.extend(
                t for t in (written.get(_path(a, cwd)) or _read(_path(a, cwd)) for a in plain) if t
            )
        content = "\n".join(pipe)
        only_filters = name in FILTERS and any(a.endswith(LIST) for a in args)

        if name == "cd" and plain:
            cwd = _path(plain[0], cwd)
        elif name in ("bash", "sh") and depth < 3:
            flag = next((i for i, a in enumerate(args) if re.fullmatch(r"-[a-z]*c", a)), None)
            inner = (
                args[flag + 1] if flag is not None and flag + 1 < len(args) else "\n".join(stdin)
            )
            found = check_command(inner, cwd, depth + 1)
            if found:
                return found

        targets = [(op, expand(t)) for op, t in redirs if not op.endswith(">&")]
        if name == "tee":
            append = any(a == "--append" or re.fullmatch(r"-[a-z]*a[a-z]*", a) for a in args)
            targets += [(">>" if append else ">", a) for a in plain]
        for op, target in targets:
            path = _path(target, cwd)
            kind = _kind(path)
            if kind == "hold":
                if not (">>" in op and os.path.exists(path)) and not _hold_ok(content):
                    return kind, path
            elif kind == "list":
                if not only_filters and not _list_ok(content):
                    return kind, path
            elif not op.startswith("2"):
                text = (_read(_root() + "/state/main/" + LIST) or "") if only_filters else content
                written[path] = written.get(path, "") + text if ">>" in op else text
                if only_filters:
                    written[path + "\0filtered"] = True

        if name == "touch":
            for a in plain:
                path = _path(a, cwd)
                if _kind(path) == "hold" and not os.path.exists(path):
                    return "hold", path
        elif name == "sed" and any(a.startswith(("-i", "--in-place")) for a in args):
            for a in plain:
                path = _path(a, cwd)
                if (
                    _kind(path) == "list"
                    and not _sed_only_deletes(args)
                    and "HOLD-UNTIL:" not in " ".join(args)
                ):
                    return "list", path
        elif name in ("cp", "mv", "install", "ln", "rsync") and len(plain) > 1:
            sources, dest = plain[:-1], _path(plain[-1], cwd)
            for source in sources:
                src = _path(source, cwd)
                path = dest
                if len(sources) > 1 or os.path.isdir(dest) or plain[-1].endswith("/"):
                    path = os.path.join(dest, os.path.basename(src))
                kind = _kind(path)
                text = written[src] if src in written else _read(src)
                if kind == "hold" and not _hold_ok(text or ""):
                    return kind, path
                if kind == "list" and src + "\0filtered" not in written:
                    if text is None or not _list_ok(text, _read(path) or ""):
                        return kind, path
                if text is not None:
                    written[path] = text
    return None


def check_write(file_path, content, cwd):
    path = _path(file_path, cwd)
    kind = _kind(path)
    if kind == "hold" and not _hold_ok(content):
        return kind, path
    if kind == "list" and not _list_ok(content, _read(path) or ""):
        return kind, path
    return None


def main():
    ev = json.load(sys.stdin)
    inp = ev.get("tool_input") or {}
    cwd = ev.get("cwd") or os.getcwd()
    found = None
    if ev.get("tool_name") == "Write":
        found = check_write(inp.get("file_path") or "", inp.get("content") or "", cwd)
    elif ev.get("tool_name") == "Bash":
        command = inp.get("command") or ""
        if ".hold" in command or LIST in command:
            found = check_command(command, cwd)
    if not found:
        return 0
    kind, path = found
    card = os.path.basename(path)[:-5] if kind == "hold" else "<ID>"
    print(
        "WHY:HOLD-NO-CONDITION a hold needs `HOLD-UNTIL: <date | card | file:path | nofile:path>`: "
        "bin/main-ops/hold-check set %s --until=<date | card | file:path | nofile:path> <reason>"
        % card,
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print(
            "WARN hold-guard internal error (%s: %s): allowing" % (type(e).__name__, e),
            file=sys.stderr,
        )
        sys.exit(0)
