#!/usr/bin/env python3
# sanitize-wrap.py: rewrites a shell command so long output is shortened and secret values are masked.
# Runs as a hook of the AI session before every shell command.
# Without it, one command can fill the context or print a secret into the chat.
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import signal
import sys

ROOT = "/opt/mdaai/hq"
Q = ROOT + "/bin/q"
OFF = os.environ.get("SANITIZE_WRAP_OFF_FILE", ROOT + "/state/out/sanitize/OFF")

STATEFUL = {
    "cd",
    "pushd",
    "popd",
    "export",
    "unset",
    "source",
    ".",
    "alias",
    "unalias",
    "set",
    "shopt",
    "exec",
    "exit",
    "logout",
    "umask",
    "ulimit",
    "trap",
    "eval",
    "hash",
    "builtin",
}
INTERACTIVE = {
    "vim",
    "vi",
    "nvim",
    "nano",
    "emacs",
    "less",
    "more",
    "most",
    "top",
    "htop",
    "btop",
    "watch",
    "man",
    "tmux",
    "screen",
    "ssh",
    "mosh",
    "ftp",
    "sftp",
    "telnet",
    "nc",
    "fzf",
    "git-add-i",
    "tig",
    "ranger",
    "mc",
    "claude",
    "jobs",
    "openlane",
    "read",
    "passwd",
    "su",
    "sudo",
    "login",
    "journalctl-f",
}
INTERACTIVE_PAT = re.compile(
    r"(^|[;&|]\s*)(git\s+(add|rebase|commit)\s+(-i|-p|--interactive|--patch)\b"
    r"|tail\s+(-\w*f|--follow)\b|journalctl\s+.*-f\b|docker\s+(exec|run)\s+.*-\w*i\w*t"
    r"|kubectl\s+exec\s+.*-\w*i)"
)
REPL = {
    "python",
    "python3",
    "ipython",
    "node",
    "irb",
    "psql",
    "mysql",
    "sqlite3",
    "bash",
    "sh",
    "zsh",
    "bc",
    "gdb",
    "lldb",
}
CD_PREFIX = re.compile(r"^\s*(cd\s+[^\s;&|<>`$()]+\s*&&\s*)(.+)$", re.S)
BIN_Q = re.compile(r"(^|[\s;&|(/])(bin/q|q)\s+\S+\s+--(\s|$)")

SILENT = {
    "cd",
    "pushd",
    "popd",
    "unset",
    "umask",
    "ulimit",
    "shopt",
    "exit",
    "logout",
    "hash",
    "true",
    "false",
    ":",
    "sleep",
    "ls",
    "pwd",
    "mkdir",
}
PAGERS = {
    "vim",
    "vi",
    "nvim",
    "nano",
    "emacs",
    "less",
    "more",
    "most",
    "top",
    "htop",
    "btop",
    "man",
    "fzf",
    "tig",
    "ranger",
    "mc",
    "passwd",
    "login",
}
FOLLOW_PAT = re.compile(
    r"^\s*(git\s+(add|rebase|commit)\s+(-i|-p|--interactive|--patch)\b"
    r"|tail\s+(-\w*f|--follow)\b|journalctl\s+.*-f\b)"
)
NAMES_SECRET = re.compile(
    r"\.env\b|\benv\b|printenv|environ|secret|credential|passw|token|\.pem\b|\.key\b"
    r"|\$\{?\w*(PASS|PWD|KEY)",
    re.I,
)
ASSIGNMENT = re.compile(r"^[A-Za-z_]\w*(\+?=.*)?$", re.S)
SECRET_VAR = re.compile(r"PASS|PWD|SECRET|TOKEN|KEY", re.I)
VAR_READ = re.compile(r"\$\{?!?([A-Za-z_]\w*)")
VAR_SET = re.compile(r"(?:^|[\s;&|()])([A-Za-z_]\w*)\+?=")
SETTERS = {"read", "export", "declare", "typeset", "local", "readonly", "mapfile", "readarray"}
BG_HOLD_REFUSAL = (
    "SANITIZE-WRAP: background command sources a file or sets/reads a secret variable "
    "(cannot stream masked live); run it in the foreground, export the variables in a foreground "
    "step first, or use /opt/mdaai/hq/bin/main-ops/bg."
)
VALUES_START, VALUES_END = b"\0swm-values\0", b"\0swm-end\0"
MARK = "__swm_p=; "


class Refused(Exception):
    pass


SEND_VALUES = (
    "printf '\\0swm-values\\0'; "
    "while IFS= read -r __swm_v; do "
    "if [[ ${__swm_v^^} =~ PASS|PWD|SECRET|TOKEN|KEY ]]; then printf '%s\\0' \"${!__swm_v-}\"; fi; "
    "done < <(compgen -v); printf '\\0swm-end\\0'; "
)
TRAP_FN = (
    "trap() { "
    'if [ "${BASHPID-}" != "${__swm_sh-}" ]; then builtin trap "$@"; return; fi; '
    'if [ $# -eq 0 ] || [ "$1" = -l ] || [ "$1" = -p ]; then builtin trap "$@"; return; fi; '
    'if [ "${1-}" = -- ]; then shift; fi; '
    "if [ $# -eq 1 ]; then "
    'case "${1^^}" in '
    "0|EXIT) __swm_utrap=; __swm_uhas=0; builtin trap __swm_exit EXIT; return ;; "
    '15|TERM|SIGTERM) __swm_tset=0; builtin trap "${__swm_tdef-}" TERM; return ;; '
    'esac; builtin trap -- "$1"; return; fi; '
    "local __swm_a=$1 __swm_s __swm_rest=(); shift; "
    'for __swm_s in "$@"; do '
    'case "${__swm_s^^}" in '
    '0|EXIT) if [ "$__swm_a" = - ]; then __swm_utrap=; __swm_uhas=0; '
    "else __swm_utrap=$__swm_a; __swm_uhas=1; fi; builtin trap __swm_exit EXIT ;; "
    '15|TERM|SIGTERM) if [ "$__swm_a" = - ]; then __swm_tset=0; builtin trap "${__swm_tdef-}" TERM; '
    'else __swm_tset=1; __swm_rest+=("$__swm_s"); fi ;; '
    '*) __swm_rest+=("$__swm_s") ;; '
    "esac; done; "
    'if [ ${#__swm_rest[@]} -gt 0 ]; then builtin trap -- "$__swm_a" "${__swm_rest[@]}"; fi; '
    "}\n"
)
MASK_WRAP = (
    MARK
    + "__swm_sh=${BASHPID:-$$}; __swm_utrap=; __swm_uhas=0; __swm_tset=0; __swm_tdef=%(tdef)s; "
    "exec {__swm_o}>&1 {__swm_e}>&2 > >(python3 -I %(hook)s --mask%(hold)s) 2>&1; __swm_p=$!\n"
    '__swm_end() { { set +x; } 2>/dev/null; [ "${BASHPID-}" = "${__swm_sh-}" ] && [ -n "${__swm_p-}" ] || return 0; %(send)s'
    'exec >&"$__swm_o" 2>&"$__swm_e" {__swm_o}>&- {__swm_e}>&-; '
    'for ((__swm_i=0; __swm_i<100; __swm_i++)); do kill -0 "$__swm_p" 2>/dev/null || break; '
    "sleep 0.05; done; __swm_p=; }\n"
    "__swm_exit() { local __swm_er=$?; unset -f trap 2>/dev/null || :; builtin trap - EXIT; "
    'if [ "${__swm_uhas:-0}" = 1 ] && [ -n "${__swm_utrap-}" ]; then __swm_uhas=0; eval "$__swm_utrap" || :; fi; '
    '__swm_end; return "$__swm_er"; }\n'
    '__swm_term() { [ "${BASHPID-}" = "${__swm_sh-}" ] || return 0; builtin trap - TERM EXIT; __swm_end; kill -TERM "${BASHPID:-$$}"; }\n'
    + TRAP_FN
    + "builtin trap __swm_exit EXIT%(term_trap)s\n"
    "eval %(cmd)s\n"
    "{ __swm_r=$?; }\n"
    "unset -f trap 2>/dev/null || :\n"
    "builtin trap - EXIT\n"
    'if [ "$__swm_tset" = 0 ] && [ "$__swm_tdef" != - ]; then builtin trap - TERM; fi\n'
    'if [ "${__swm_uhas:-0}" = 1 ] && [ -n "${__swm_utrap-}" ]; then __swm_uhas=0; eval "$__swm_utrap" || :; fi\n'
    "__swm_end\n"
    '(exit "$__swm_r")'
)


def words(cmd):
    try:
        toks = shlex.split(cmd, comments=True)
    except ValueError:
        toks = cmd.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks = toks[1:]
    return toks


def segments(cmd):
    lex = shlex.shlex(cmd, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur, comment = [], [], False
    try:
        for t in lex:
            if "\n" in t or (t and set(t) <= set(";&|()")):
                if "\n" in t:
                    comment = False
                elif comment:
                    continue
                if cur:
                    out.append(cur)
                cur = []
            elif t.startswith("#") and not cur:
                comment = True
            elif not comment:
                cur.append(t)
    except ValueError:
        return None
    if cur:
        out.append(cur)
    return out


def silent(seg, cwd):
    w, args = seg[0], seg[1:]
    if re.match(r"^[A-Za-z_]\w*\+?=", w):
        return not args or silent(args, cwd)
    if w == "export":
        names = [a for a in args if a != "-n"]
        return bool(names) and all(ASSIGNMENT.match(a) for a in names)
    if w == "set":
        flags = [a for a in args if a != "pipefail"]
        return bool(args) and all(re.match(r"^[-+][a-uwyzA-Z]+$", a) for a in flags)
    if any("$" in a for a in args):
        return False
    if w in ("source", "."):
        return (
            len(args) == 1
            and not re.search(r"[*?\[~]", args[0])
            and bool(cwd)
            and not os.path.exists(os.path.join(cwd, args[0]))
        )
    return w in SILENT


def quiet(cmd, cwd):
    if "`" in cmd or "$(" in cmd or "<(" in cmd:
        return False
    segs = segments(cmd)
    if segs is None:
        return False
    if len(segs) == 1 and not NAMES_SECRET.search(cmd):
        w, n = os.path.basename(segs[0][0]), len(segs[0])
        if w in PAGERS or (w in REPL and n == 1) or (w in ("ssh", "mosh") and n == 2):
            return True
        if FOLLOW_PAT.search(cmd):
            return True
    return all(silent(s, cwd) for s in segs)


def single_q(body):
    segs = segments(body)
    if not segs or len(segs) != 1 or "`" in body or "$(" in body:
        return False
    s = segs[0]
    return s[0] == Q or os.path.basename(s[0]) == "q"


def is_secret_var(name):
    return name not in ("PWD", "OLDPWD") and bool(SECRET_VAR.search(name))


def sources(cmd):
    segs = segments(cmd)
    if segs is None:
        return bool(re.search(r"(^|[;&|\n]\s*)(source|\.)\s", cmd))
    return any(s[0] in ("source", ".") for s in segs)


def needs_hold(cmd):
    if sources(cmd):
        return True
    if any(is_secret_var(m.group(1)) for m in VAR_READ.finditer(cmd)):
        return True
    if any(is_secret_var(m.group(1)) for m in VAR_SET.finditer(cmd)):
        return True
    segs = segments(cmd)
    if segs is None:
        return bool(SECRET_VAR.search(cmd))
    for seg in segs:
        i = 0
        while i < len(seg) and re.match(r"^[A-Za-z_]\w*\+?=", seg[i]):
            if is_secret_var(seg[i].split("=", 1)[0].rstrip("+")):
                return True
            i += 1
        if i >= len(seg):
            continue
        w, args = seg[i], seg[i + 1 :]
        if w in SETTERS:
            for a in args:
                if a.startswith("-"):
                    continue
                name = a.split("=", 1)[0].rstrip("+")
                if re.fullmatch(r"[A-Za-z_]\w*", name) and is_secret_var(name):
                    return True
        elif w == "printf":
            for j, a in enumerate(args):
                if a == "-v" and j + 1 < len(args):
                    name = args[j + 1].split("[", 1)[0]
                    if re.fullmatch(r"[A-Za-z_]\w*", name) and is_secret_var(name):
                        return True
    return False


HELP_WORD = re.compile(r"(?<![\w-])(?:--help|-h)(?![\w=-])")


def check_tool_help(cmd, cwd):
    if not HELP_WORD.search(cmd):
        return
    home = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "../.."))
    sys.path.insert(0, home + "/bin/main-ops/lib")
    import argguard

    answer = argguard.refusal(cmd, cwd, home)
    if answer:
        raise Refused(answer)


def load_mask():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "q")
    sys.dont_write_bytecode = True
    loader = importlib.machinery.SourceFileLoader("q_mask", path)
    mod = importlib.util.module_from_spec(importlib.util.spec_from_loader("q_mask", loader))
    loader.exec_module(mod)
    return mod.mask


def decide(data):
    if data.get("tool_name") != "Bash":
        return None
    ti = data.get("tool_input")
    if not isinstance(ti, dict):
        return None
    cmd = ti.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    if os.path.exists(OFF) or cmd.startswith(MARK):
        return None
    try:
        check_tool_help(cmd, data.get("cwd") or os.getcwd())
    except Refused:
        raise
    except Exception:
        pass
    prefix, body = "", cmd
    m = CD_PREFIX.match(cmd)
    if m:
        prefix, body = m.group(1), m.group(2)
    if single_q(body):
        return None
    new = dict(ti)
    toks = words(body)
    w = os.path.basename(toks[0]) if toks else ""
    if not (
        ti.get("run_in_background")
        or Q in cmd
        or BIN_Q.search(cmd)
        or not w
        or w in STATEFUL
        or w in INTERACTIVE
        or (w in REPL and len(toks) == 1)
        or INTERACTIVE_PAT.search(body)
        or sources(body)
    ):
        new["command"] = "%s%s auto -- bash -c %s" % (prefix, Q, shlex.quote(body))
        return new
    if quiet(cmd, data.get("cwd") or os.getcwd()):
        return None
    load_mask()
    hold = needs_hold(cmd)
    if hold and ti.get("run_in_background"):
        raise Refused(BG_HOLD_REFUSAL)
    new["command"] = MASK_WRAP % {
        "hook": shlex.quote(os.path.abspath(__file__)),
        "hold": " --hold" if hold else "",
        "send": SEND_VALUES if hold else "",
        "tdef": "__swm_term" if hold else "-",
        "term_trap": "; builtin trap __swm_term TERM" if hold else "",
        "cmd": shlex.quote(cmd),
    }
    return new


def mask_stream(src, dst, hold=False):
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
    mask = load_mask()
    held = []
    values = [
        v.encode("utf-8", "surrogateescape") for k, v in os.environ.items() if is_secret_var(k)
    ]

    def emit(data):
        try:
            for v in sorted(set(values), key=len, reverse=True):
                if len(v) >= 6 and not v.isdigit() and not v.startswith(b"/"):
                    data = data.replace(v, b"[masked]")
            out = mask(data)
        except Exception:
            out = b"[sanitize-wrap: mask error, output withheld]\n"
        dst.write(out)
        dst.flush()

    if hold:
        buf = bytearray()
        got_values = False
        for chunk in iter(lambda: src.read1(65536), b""):
            buf += chunk
            end = buf.find(VALUES_END)
            if end >= 0:
                start = buf.rfind(VALUES_START, 0, end)
                if start >= 0:
                    values += bytes(buf[start + len(VALUES_START) : end]).split(b"\0")
                    emit(bytes(buf[:start]) + bytes(buf[end + len(VALUES_END) :]))
                    got_values = True
                    break
        if not got_values:
            if buf:
                dst.write(
                    b"[sanitize-wrap: shell ended without sending secret values, held output withheld]\n"
                )
                dst.flush()
            return
    for line in iter(src.readline, b""):
        if held or b"-----BEGIN " in line:
            held.append(line)
            if b"-----END " not in line and len(held) < 300:
                continue
            line, held = b"".join(held), []
        emit(line)
    if held:
        emit(b"".join(held))


def main():
    if sys.argv[1:2] == ["--mask"]:
        mask_stream(sys.stdin.buffer, sys.stdout.buffer, "--hold" in sys.argv)
        return 0
    try:
        data = json.load(sys.stdin)
        new = decide(data)
        if new is not None:
            sys.stdout.write(
                json.dumps(
                    {"hookSpecificOutput": {"hookEventName": "PreToolUse", "updatedInput": new}}
                )
            )
    except Refused as e:
        sys.stderr.write(str(e) + "\n")
        return 2
    except Exception:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
