#!/usr/bin/env python3
# ctx-preguard.py: refuses wasteful or risky calls, such as reading a huge file whole or a broad search
# Runs as a hook of the AI session before file reads and shell commands.
# Without it, one careless call can flood the context, stall a session or kill its own shell.
import json, os, re, shlex, sys

EXTLANE4X_MSG = "EXTLANE4X: run extlane only via bin/main-ops/extlane-worker.sh (1x cost rule)"
ENV_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
SHELL_KW = {
    "if",
    "then",
    "elif",
    "else",
    "fi",
    "while",
    "until",
    "do",
    "done",
    "!",
    "{",
    "}",
    "time",
}


def block(msg):
    print(f"CTX-PREGUARD: {msg}", file=sys.stderr)
    sys.exit(2)


STATE_PATH = re.compile(r"(?:^|/)state(?:/|$)")
GREPS = {"grep", "egrep", "fgrep", "rg"}


def _state_grep_blocked(cmd: str) -> bool:
    for seg in re.split(r"[;&|\n]+", cmd):
        try:
            toks = shlex.split(seg, posix=True)
        except ValueError:
            toks = seg.split()
        while toks and (
            ENV_RE.match(toks[0]) or toks[0] in SHELL_KW or toks[0] in ("sudo", "nice", "command")
        ):
            toks = toks[1:]
        if not toks or os.path.basename(toks[0]) not in GREPS:
            continue
        rg = os.path.basename(toks[0]) == "rg"
        rec = rg
        paths = []
        for t in toks[1:]:
            if t.startswith("--"):
                rec = rec or t == "--recursive"
            elif t.startswith("-") and len(t) > 1:
                rec = rec or bool(re.search(r"[rR]", t[1:]))
            else:
                paths.append(t)
        for t in paths:
            if not STATE_PATH.search(t):
                continue
            if re.search(r"[*?\[]", t):
                return True
            if rec and not os.path.isfile(t):
                return True
    return False


MIRROR_WRITE = re.compile(
    r"\bgit\b[^;&|\n]*\b(push|fetch|pull|update-ref|gc|repack|pack-refs|prune|remote\s+(update|prune)"
    r"|tag|branch|reflog\s+expire|symbolic-ref|config)\b"
)


def _mirror_write_unmasked(cmd: str) -> bool:
    if "/opt/mdaai/work/mirrors" not in cmd or not MIRROR_WRITE.search(cmd):
        return False
    if re.search(r"\bumask\s+0?022\b", cmd) or "examplelib-op" in cmd or "web-mirror-push" in cmd:
        return False
    return True


def block_extlane():
    print(EXTLANE4X_MSG, file=sys.stderr)
    sys.exit(2)


def _find_matching_paren(s: str, start: int) -> int:
    depth = 1
    q = None
    k = start
    while k < len(s):
        ch = s[k]
        if q == "'":
            if ch == "'":
                q = None
        elif q == '"':
            if ch == "\\" and k + 1 < len(s):
                k += 2
                continue
            if ch == '"':
                q = None
        else:
            if ch == "\\" and k + 1 < len(s):
                k += 2
                continue
            if ch in ("'", '"'):
                q = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0:
                    return k
        k += 1
    return len(s)


def _split_segments_and_subs(cmd: str) -> tuple[list[str], list[str]]:
    segs: list[str] = []
    subs: list[str] = []
    buf: list[str] = []
    q = None
    k = 0
    n = len(cmd)
    while k < n:
        ch = cmd[k]
        if q == "'":
            buf.append(ch)
            if ch == "'":
                q = None
            k += 1
            continue
        if ch == "\\" and k + 1 < n:
            buf.extend((ch, cmd[k + 1]))
            k += 2
            continue
        if ch == "$" and k + 1 < n and cmd[k + 1] == "(":
            end = _find_matching_paren(cmd, k + 2)
            subs.append(cmd[k + 2 : end])
            buf.append("__SUB__")
            k = end + 1
            continue
        if ch == "`":
            end = k + 1
            while end < n:
                if cmd[end] == "\\" and end + 1 < n:
                    end += 2
                    continue
                if cmd[end] == "`":
                    break
                end += 1
            subs.append(cmd[k + 1 : end])
            buf.append("__SUB__")
            k = end + 1
            continue
        if q == '"':
            buf.append(ch)
            if ch == '"':
                q = None
            k += 1
            continue
        if ch in ("'", '"'):
            q = ch
            buf.append(ch)
            k += 1
            continue
        if cmd[k : k + 2] in (">&", "&>", "<&"):
            buf.append(cmd[k : k + 2])
            k += 2
            continue
        if ch in (";", "\n", "|", "&", "(", ")"):
            s = "".join(buf).strip()
            if s:
                segs.append(s)
            buf = []
            k += 1
            continue
        buf.append(ch)
        k += 1
    tail = "".join(buf).strip()
    if tail:
        segs.append(tail)
    return segs, subs


def _strip_redirs(seg: str) -> str:
    out: list[str] = []
    q = None
    k = 0
    n = len(seg)
    redir_re = re.compile(
        r"^(?:\{[A-Za-z_][A-Za-z0-9_]*\}|[0-9]*)(?:>&[0-9-]+|<&[0-9-]+|>>?\s*[^\s;|&()<>]+|<<?\s*[^\s;|&()<>]+)"
        r"|^&>>?\s*[^\s;|&()<>]+"
    )
    while k < n:
        ch = seg[k]
        if q == "'":
            out.append(ch)
            if ch == "'":
                q = None
            k += 1
            continue
        if ch == "\\" and k + 1 < n:
            out.extend((ch, seg[k + 1]))
            k += 2
            continue
        if q == '"':
            out.append(ch)
            if ch == '"':
                q = None
            k += 1
            continue
        if ch in ("'", '"'):
            q = ch
            out.append(ch)
            k += 1
            continue
        if k == 0 or seg[k - 1].isspace():
            m = redir_re.match(seg[k:])
            if m:
                out.append(" ")
                k += m.end()
                continue
        elif ch in ("<", ">"):
            m = redir_re.match(seg[k:])
            if m:
                out.append(" ")
                k += m.end()
                continue
        out.append(ch)
        k += 1
    return "".join(out)


def _extlane_direct_allowed(args: list[str]) -> bool:
    if not args:
        return False
    for idx, tok in enumerate(args):
        nxt = args[idx + 1] if idx + 1 < len(args) else None
        if tok == "--agent" or tok.startswith("--agent="):
            return False
        if tok == "--input-format" or tok.startswith("--input-format="):
            return False
        if tok in ("-i", "--prompt-interactive") or tok.startswith("--prompt-interactive="):
            return False
        if "stream-json" in tok or (tok == "--output-format" and nxt == "stream-json"):
            return False
        if tok in (
            "acp",
            "--remote-agent",
            "--remote-control",
            "-c",
            "--continue",
            "-r",
            "--resume",
            "--conversation",
        ):
            return False
        if tok.startswith(("--conversation=", "--resume=", "--settings")):
            return False

    if args[0] in ("--help", "-h", "help"):
        if not any(
            t in ("-p", "--print", "--prompt") or t.startswith(("-p=", "--print=", "--prompt="))
            for t in args
        ):
            return len(args) <= 2
    if len(args) == 2 and not args[0].startswith("-") and args[1] in ("--help", "-h"):
        return True

    if args in (["--version"], ["-v"], ["-V"], ["version"]):
        return True

    if args == ["update"]:
        return True

    if args[0] == "models":
        j = 1
        while j < len(args):
            t = args[j]
            if t in ("--json", "--help", "-h"):
                j += 1
            elif (
                t == "--output-format"
                and j + 1 < len(args)
                and args[j + 1] in ("text", "json", "table")
            ):
                j += 2
            elif t in ("--output-format=text", "--output-format=json", "--output-format=table"):
                j += 1
            else:
                return False
        return True

    saw_usage = False
    j = 0
    while j < len(args):
        t = args[j]
        if t in ("-p", "--print", "--prompt"):
            if saw_usage or j + 1 >= len(args) or args[j + 1] != "/usage":
                return False
            saw_usage = True
            j += 2
        elif t in ("-p=/usage", "--print=/usage", "--prompt=/usage"):
            if saw_usage:
                return False
            saw_usage = True
            j += 1
        elif (
            t == "--output-format"
            and j + 1 < len(args)
            and args[j + 1] in ("text", "json", "table")
        ):
            j += 2
        elif t in ("--output-format=text", "--output-format=json", "--output-format=table"):
            j += 1
        elif t == "--print-timeout" and j + 1 < len(args) and not args[j + 1].startswith("-"):
            j += 2
        elif t.startswith("--print-timeout=") and len(t.split("=", 1)[1]) > 0:
            j += 1
        else:
            return False
    return saw_usage


def _unwrap_command_tokens(toks: list[str]) -> list[str] | None:
    idx = 0
    n = len(toks)
    while idx < n:
        tok = toks[idx]
        if tok in SHELL_KW or ENV_RE.match(tok):
            idx += 1
            continue
        base = os.path.basename(tok)
        if base == "env":
            idx += 1
            while idx < n:
                et = toks[idx]
                if et in ("-i", "--ignore-environment", "-0", "--null"):
                    idx += 1
                elif et == "-u" and idx + 1 < n:
                    idx += 2
                elif et.startswith("--unset="):
                    idx += 1
                elif et == "--":
                    idx += 1
                    break
                elif ENV_RE.match(et):
                    idx += 1
                else:
                    break
            continue
        if base == "timeout":
            idx += 1
            while idx < n:
                tt = toks[idx]
                if tt in ("-v", "--verbose", "--foreground", "--preserve-status"):
                    idx += 1
                elif tt in ("-k", "-s") and idx + 1 < n:
                    idx += 2
                elif tt.startswith(("--kill-after=", "--signal=")):
                    idx += 1
                elif tt == "--":
                    idx += 1
                    break
                elif tt.startswith("-"):
                    idx += 1
                else:
                    break
            if idx < n:
                idx += 1
            continue
        if base == "nice":
            idx += 1
            if idx < n and toks[idx] == "-n" and idx + 1 < n:
                idx += 2
            elif idx < n and (
                toks[idx].startswith("--adjustment=") or re.match(r"^-[0-9]+$", toks[idx])
            ):
                idx += 1
            continue
        if base in ("nohup", "exec", "setsid"):
            idx += 1
            continue
        if base == "stdbuf":
            idx += 1
            while idx < n and toks[idx].startswith("-"):
                if toks[idx] in ("-i", "-o", "-e") and idx + 1 < n:
                    idx += 2
                else:
                    idx += 1
            continue
        if base == "command":
            idx += 1
            if idx < n and toks[idx] in ("-v", "-V"):
                return None
            while idx < n and toks[idx] == "-p":
                idx += 1
            continue
        break
    return toks[idx:] if idx < n else None


def _extlane_blocked(cmd: str, depth: int = 0) -> bool:
    if depth > 6 or "extlane" not in cmd:
        return False
    segs, subs = _split_segments_and_subs(cmd)
    for sub in subs:
        if _extlane_blocked(sub, depth + 1):
            return True
    for seg in segs:
        if "extlane" not in seg:
            continue
        cleaned = _strip_redirs(seg)
        try:
            toks = shlex.split(cleaned, comments=True)
        except ValueError:
            toks = cleaned.split()
        rem = _unwrap_command_tokens(toks)
        if not rem:
            continue
        exe, args = rem[0], rem[1:]
        base = os.path.basename(exe)
        if base in ("bash", "sh", "zsh", "dash"):
            for j, a in enumerate(args):
                if a == "-c" or (a.startswith("-") and not a.startswith("--") and "c" in a[1:]):
                    if j + 1 < len(args) and _extlane_blocked(args[j + 1], depth + 1):
                        return True
                    break
            continue
        if base in ("xargs", "watch"):
            for j, a in enumerate(args):
                if a == "extlane" or a.endswith("/extlane"):
                    if not _extlane_direct_allowed(args[j + 1 :]):
                        return True
                    break
            continue
        if exe == "extlane" or exe.endswith("/extlane"):
            if not _extlane_direct_allowed(args):
                return True
    return False


if __name__ == "__main__":
    try:
        ev = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    t, i = ev.get("tool_name", ""), ev.get("tool_input", {}) or {}
    if t == "Read":
        p = i.get("file_path", "")
        try:
            sz = os.path.getsize(p)
        except OSError:
            sys.exit(0)
        if re.search(r"\.prompt(\.gate)?$", p):
            try:
                sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                import _mainhook

                who = _mainhook.role(ev)
            except Exception as e:
                block(f"the read guard is broken, bin/gate/_mainhook.py cannot be loaded ({type(e).__name__}: {e}); restore it")
            if who == "main":
                block(
                    "Your start prompt is already in your context: do not Read a *.prompt file."
                )
            if sz <= 40 * 1024:
                sys.exit(0)
        if "/private/main/pack/" in os.path.realpath(p):
            sys.exit(
                0
            )
        if (
            not i.get("limit")
            and sz > 4000
            and not re.search(r"\.(png|jpe?g|gif|webp|pdf)$", p, re.I)
        ):
            block(
                f"Read of {sz} B without limit. Use offset/limit (<=60 lines), grep, or delegate to a Haiku/Sonnet helper."
            )
    elif t in ("Bash", "") and "command" in i:
        c = i.get("command", "") or ""
        c = re.sub(
            r"<<-?\s*'?(\w+)'?.*?^\1$", "", c, flags=re.S | re.M
        )
        if _extlane_blocked(c):
            block_extlane()
        if _state_grep_blocked(c):
            try:
                sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
                import _mainhook

                who = _mainhook.role(ev)
            except Exception as e:
                block(f"the read guard is broken, bin/gate/_mainhook.py cannot be loaded ({type(e).__name__}: {e}); restore it")
            if who == "main":
                block(
                    "recursive grep over state/ stalls MAIN; grep named files, "
                    "use LEDGER.tsv/packs/indexes, or a haiku scout"
                )
        if "pgrep" in c and "jobs-card-bwrap" in c:
            block(
                "card launch check via pgrep self-matches MAIN's cmdline (false positive). Use bin/main-ops/cards-running."
            )
        if (
            re.search(r"pgrep\s+(-af|-fa|-a\s+-f|-f\s+-a)\b", c)
            and "awk" not in c
            and "grep -c" not in c
        ):
            block(
                "pgrep -af matches MAIN's own command line. Use bin/main-ops/cards-running."
            )
        m = re.search(r'(?:^|[;&|(\n]\s*|sudo\s+)pkill\s+(?:-\w+\s+)*-f\w*\s+[\'"]?([^\'";|&]+)', c)
        if m and "[" not in m.group(1):
            block(
                "pkill -f pattern matches the calling bash -c cmdline and kills it; use a [x]yz bracket pattern. Find PIDs with ps|grep [x] first, then kill <pid>."
            )
        if re.search(r"\bps\s+(aux|-ef)\b", c) and "|" not in c:
            block(
                "unfiltered ps listing. Pipe through a narrow grep/awk or use bin/main-ops/cards-running."
            )
    sys.exit(0)
