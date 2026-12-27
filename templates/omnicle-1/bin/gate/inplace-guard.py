#!/usr/bin/env python3
# inplace-guard.py: Guard before a shell, edit or write call: a program that is running is never overwritten in place.
import glob
import json
import os
import re
import shlex
import sys

SWAP = "/opt/mdaai/hq/bin/main-ops/swap-file"
SHELLS = {"bash", "sh", "zsh", "dash"}
WRAPPERS = {
    "sudo",
    "env",
    "nohup",
    "nice",
    "ionice",
    "timeout",
    "stdbuf",
    "command",
    "exec",
    "time",
    "setsid",
    "then",
    "else",
    "elif",
    "do",
    "if",
    "while",
    "until",
    "!",
    "{",
}
REDIRECTS = {">", ">>", ">|", "&>", "&>>", ">&", "<>"}
OPERATORS = [
    "&>>",
    "<<<",
    "<<-",
    ">>",
    ">|",
    "&>",
    ">&",
    "<>",
    "<<",
    "<&",
    "&&",
    "||",
    ";;",
    "|&",
    ">",
    "<",
    "|",
    "&",
    ";",
    "(",
    ")",
    "`",
]
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)\\?([A-Za-z_]\w*)\1")


def split_heredocs(command):
    out, docs, lines, i = [], [], command.split("\n"), 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        for m in HEREDOC.finditer(line):
            body = []
            while i < len(lines) and lines[i].strip() != m.group(2):
                body.append(lines[i])
                i += 1
            i += 1
            docs.append((line, "\n".join(body)))
    return "\n".join(out), docs


def tokens(text):
    out, word, i, n = [], None, 0, len(text)

    def flush():
        nonlocal word
        if word is not None:
            out.append((False, word))
            word = None

    while i < n:
        c = text[i]
        if c == "\\":
            if text[i + 1 : i + 2] != "\n":
                word = (word or "") + text[i + 1 : i + 2]
            i += 2
        elif c == "'":
            j = text.find("'", i + 1)
            j = n if j < 0 else j
            word = (word or "") + text[i + 1 : j]
            i = j + 1
        elif c == '"':
            i += 1
            word = word or ""
            while i < n and text[i] != '"':
                if text[i] == "\\" and text[i + 1 : i + 2] in ('"', "\\", "$", "`"):
                    i += 1
                word += text[i]
                i += 1
            i += 1
        elif c in " \t":
            flush()
            i += 1
        elif c == "\n":
            flush()
            out.append((True, ";"))
            i += 1
        elif c == "#" and word is None:
            j = text.find("\n", i)
            i = n if j < 0 else j
        else:
            op = next((o for o in OPERATORS if text.startswith(o, i)), None)
            if op:
                flush()
                out.append((True, op))
                i += len(op)
            else:
                word = (word or "") + c
                i += 1
    flush()
    return out


def expand(word, env):
    def sub(m):
        name = m.group(1) or m.group(2)
        return env.get(name, m.group(0))

    return os.path.expanduser(re.sub(r"\$\{(\w+)\}|\$(\w+)", sub, word))


def python_targets(code):
    names = dict(
        (m.group(1), m.group(3))
        for m in re.finditer(
            r"\b(\w+)\s*=\s*(?:(?:pathlib\.)?Path\(\s*)?(['\"])([^'\"\n]+)\2", code
        )
    )
    arg = r"(?:(?:pathlib\.)?Path\(\s*)?(?:(['\"])([^'\"\n]+)\1|([A-Za-z_]\w*))\s*\)?"
    mode = r"\s*(?:mode\s*=\s*)?['\"][rbt]*[wax+]"
    patterns = [
        r"\bopen\(\s*" + arg + r"\s*," + mode,
        r"(?:(?:pathlib\.)?Path\(\s*(['\"])([^'\"\n]+)\1\s*\)|\b()([A-Za-z_]\w*))\.(?:write_text\(|write_bytes\(|open\("
        + mode
        + ")",
        r"\bshutil\.copy(?:file|2)?\(\s*[^,\n]+,\s*" + arg,
    ]
    for pattern in patterns:
        for m in re.finditer(pattern, code):
            path = m.group(2) or names.get(
                m.group(3) if m.group(3) else (m.group(4) if m.lastindex >= 4 else None)
            )
            if path:
                yield path


def command_targets(command, cwd, env, depth=0):
    env = dict(env)
    text, docs = split_heredocs(command)

    def path_of(word):
        p = os.path.join(cwd, expand(word, env))
        return (glob.glob(p) or [p]) if any(ch in p for ch in "*?[") else [p]

    segments, words, toks, i = [], [], tokens(text), 0
    while i < len(toks):
        is_op, value = toks[i]
        if not is_op:
            words.append(value)
        elif value in REDIRECTS or value in ("<", "<<", "<<-", "<<<", "<&"):
            if i + 1 < len(toks) and not toks[i + 1][0]:
                if value in REDIRECTS:
                    segments.append(("redirect", toks[i + 1][1]))
                i += 1
        else:
            segments.append(("command", words))
            words = []
        i += 1
    segments.append(("command", words))

    for kind, seg in segments:
        if kind == "redirect":
            for p in path_of(seg):
                yield p, None
            continue
        words = list(seg)
        while words:
            m = re.match(r"([A-Za-z_]\w*)=(.*)$", words[0], re.S)
            if m:
                env[m.group(1)] = expand(m.group(2), env)
            elif (
                os.path.basename(words[0]) in WRAPPERS
                or words[0].startswith("-")
                or re.match(r"\d+[smhd]?$", words[0])
            ):
                pass
            elif words[0] in ("export", "local", "declare", "readonly"):
                pass
            elif "--" in words and os.path.basename(words[0]) in (
                "htim",
                "npx",
                "bg",
                "heavy-lock",
                "q",
            ):
                words = words[words.index("--") :]
            else:
                break
            words = words[1:]
        if not words:
            continue
        name, args = os.path.basename(words[0]), words[1:]
        operands = [a for a in args if not a.startswith("-")]
        if name == "cd" and operands:
            cwd = os.path.join(cwd, expand(operands[0], env))
        elif name in ("tee", "truncate"):
            if name == "truncate":
                operands = [
                    a
                    for k, a in enumerate(args)
                    if not a.startswith("-") and (k == 0 or args[k - 1] not in ("-s", "-r"))
                ]
            for word in operands:
                for p in path_of(word):
                    yield p, None
        elif name == "dd":
            for a in args:
                if a.startswith("of="):
                    yield path_of(a[3:])[0], None
        elif name == "cp":
            if "--remove-destination" in args or any(a.startswith("--backup") for a in args):
                continue
            dest, rest = None, []
            it = iter(args)
            for a in it:
                if a in ("-t", "--target-directory"):
                    dest = next(it, None)
                elif a.startswith("--target-directory="):
                    dest = a.split("=", 1)[1]
                elif not a.startswith("-"):
                    rest.append(a)
            if dest is None and len(rest) >= 2:
                dest = rest.pop()
            if dest is None:
                continue
            dest = path_of(dest)[0]
            for src in (p for word in rest for p in path_of(word)):
                yield (
                    (os.path.join(dest, os.path.basename(src)) if os.path.isdir(dest) else dest),
                    src,
                )
        elif name in SHELLS and depth < 3:
            for k, a in enumerate(args[:-1]):
                if re.match(r"-[a-z]*c$", a):
                    yield from command_targets(args[k + 1], cwd, env, depth + 1)
                    break
        elif name.startswith("python") and "-c" in args[:-1]:
            for p in python_targets(args[args.index("-c") + 1]):
                yield os.path.join(cwd, expand(p, env)), None

    for line, body in docs:
        if re.search(r"\bpython[\d.]*\b", line):
            for p in python_targets(body):
                yield os.path.join(cwd, os.path.expanduser(p)), None
        elif depth < 3 and re.search(r"(^|[|;&]\s*)(bash|sh|zsh)\b[^>]*<<", line):
            yield from command_targets(body, cwd, env, depth + 1)


def holders(path):
    st, name = os.stat(path), "/" + os.path.basename(os.path.realpath(path))
    found, me = {}, str(os.getpid())
    for pid in os.listdir("/proc"):
        if not pid.isdigit() or pid == me:
            continue
        base = f"/proc/{pid}/fd/"
        try:
            fds = os.listdir(base)
        except OSError:
            continue
        for fd in fds:
            try:
                if fd != "255" and not os.readlink(base + fd).endswith(name):
                    continue
                other = os.stat(base + fd)
            except OSError:
                continue
            if other.st_ino == st.st_ino and other.st_dev == st.st_dev:
                found.setdefault(pid, set()).add(fd)
    return found


def is_shell(path, held):
    if path.endswith((".sh", ".bash", ".zsh")) or any("255" in fds for fds in held.values()):
        return True
    with open(path, "rb") as f:
        first = f.readline(200)
    return bool(re.match(rb"#!.*\b(ba|da|z|k)?sh\b", first))


def check(data):
    tool, ti = data.get("tool_name"), data.get("tool_input") or {}
    cwd = data.get("cwd") or os.getcwd()
    if tool in ("Edit", "Write", "MultiEdit"):
        targets = [(os.path.join(cwd, ti["file_path"]), None)]
    elif tool == "Bash":
        targets = command_targets(ti.get("command") or "", cwd, os.environ)
    else:
        return 0
    for path, source in targets:
        if not os.path.isfile(path):
            continue
        held = holders(path)
        if not held or not is_shell(path, held):
            continue
        q = shlex.quote(path)
        if source:
            fix = f"{SWAP} {shlex.quote(source)} {q}"
        else:
            new = '"${TMPDIR:-/tmp}"/' + shlex.quote(os.path.basename(path) + ".new")
            fix = f"cp {q} {new}   (change that copy, then)   {SWAP} {new} {q}"
        print(
            f"WHY:INPLACE {path} is a shell script that pid(s) {','.join(sorted(held, key=int)[:6])} have open right now; "
            f"writing into the same file breaks those runs. Do: {fix}",
            file=sys.stderr,
        )
        return 2
    return 0


def main():
    try:
        return check(json.load(sys.stdin))
    except Exception as e:
        warning = f"inplace-guard: WARNING, not checked ({type(e).__name__}: {e})"
        print(warning, file=sys.stderr)
        print(json.dumps({"systemMessage": warning}))
        return 0


if __name__ == "__main__":
    sys.exit(main())
