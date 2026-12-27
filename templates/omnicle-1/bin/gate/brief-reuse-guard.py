#!/usr/bin/env python3
# brief-reuse-guard.py: refuses to overwrite the brief of a card ID that has already run.
# Runs as a hook of the AI session before file writes and shell commands.
# Without it, a new task can reuse an old ID and get mixed up with old results and records.
import json
import os
import re
import shlex
import sys

HEREDOC_RE = re.compile(r"<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _mdaai_root() -> str:
    return os.path.normpath(os.environ.get("MDAAI_ROOT") or "/opt/mdaai/hq")


def _in_ledger_ran(ledger_path: str, card_id: str) -> bool:
    try:
        with open(ledger_path, "rb") as f:
            data = f.read()
    except OSError:
        return False
    needle = (card_id + "\t").encode("utf-8")
    pos = 0
    while True:
        idx = data.find(needle, pos)
        if idx == -1:
            return False
        if idx == 0 or data[idx - 1 : idx] == b"\n":
            after = idx + len(needle)
            end_tab = data.find(b"\t", after)
            end_nl = data.find(b"\n", after)
            if end_nl == -1:
                end_nl = len(data)
            end = end_tab if (end_tab != -1 and end_tab < end_nl) else end_nl
            state = data[after:end].strip()
            if state != b"CUT":
                return True
        pos = idx + 1


def _card_already_ran(root: str, card_id: str) -> bool:
    workers_dir = os.path.join(root, "state", "workers")
    if os.path.exists(os.path.join(workers_dir, card_id + ".result")):
        return True
    if os.path.exists(os.path.join(workers_dir, card_id + ".log")):
        return True
    return _in_ledger_ran(os.path.join(root, "state", "cards", "LEDGER.tsv"), card_id)


def _check_target(path: str, cwd: str, root: str) -> str | None:
    if not path or not path.endswith(".brief.md"):
        return None
    base = cwd if cwd else root
    abs_path = os.path.normpath(path if os.path.isabs(path) else os.path.join(base, path))
    parent, name = os.path.split(abs_path)
    if not name.endswith(".brief.md") or len(name) <= len(".brief.md"):
        return None
    workers_dir = os.path.join(root, "state", "workers")
    if os.path.realpath(parent) != os.path.realpath(workers_dir):
        return None
    if not os.path.exists(abs_path):
        return None
    card_id = name[: -len(".brief.md")]
    if _card_already_ran(root, card_id):
        return card_id
    return None


def _strip_heredoc_bodies(cmd: str) -> str:
    lines = cmd.splitlines()
    out: list[str] = []
    delims: list[str] = []
    for line in lines:
        if delims:
            if line.strip() == delims[0]:
                delims.pop(0)
            continue
        out.append(line)
        for m in HEREDOC_RE.finditer(line):
            delims.append(m.group(2))
    return "\n".join(out)


def _read_shell_token(s: str, start: int) -> tuple[str, int]:
    n = len(s)
    k = start
    while k < n and s[k] in " \t":
        k += 1
    buf: list[str] = []
    q = None
    while k < n:
        ch = s[k]
        if q == "'":
            if ch == "'":
                q = None
            else:
                buf.append(ch)
            k += 1
        elif q == '"':
            if ch == "\\" and k + 1 < n:
                buf.append(s[k + 1])
                k += 2
            elif ch == '"':
                q = None
                k += 1
            else:
                buf.append(ch)
                k += 1
        else:
            if ch in " \t\n;|&<>()":
                break
            if ch == "\\" and k + 1 < n:
                buf.append(s[k + 1])
                k += 2
            elif ch in ("'", '"'):
                q = ch
                k += 1
            else:
                buf.append(ch)
                k += 1
    return "".join(buf), k


def _split_unquoted_segments(cmd: str) -> list[str]:
    segs: list[str] = []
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
            buf.append(ch)
            buf.append(cmd[k + 1])
            k += 2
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
        if cmd[k : k + 2] in (">&", "&>", "<&", ">|"):
            buf.append(cmd[k : k + 2])
            k += 2
            continue
        if ch in (";", "\n", "|", "&"):
            seg = "".join(buf).strip()
            if seg:
                segs.append(seg)
            buf = []
            k += 1
            continue
        buf.append(ch)
        k += 1
    tail = "".join(buf).strip()
    if tail:
        segs.append(tail)
    return segs


def _bash_overwrite_targets(cmd: str, initial_cwd: str) -> list[tuple[str, str]]:
    cleaned = _strip_heredoc_bodies(cmd)
    targets: list[tuple[str, str]] = []
    cur_cwd = initial_cwd
    for seg in _split_unquoted_segments(cleaned):
        if seg.startswith("cd ") or seg == "cd":
            try:
                toks = shlex.split(seg, posix=True)
            except ValueError:
                toks = seg.split()
            if len(toks) >= 2 and toks[0] == "cd" and not toks[1].startswith("-"):
                d = os.path.expanduser(toks[1])
                cur_cwd = os.path.normpath(d if os.path.isabs(d) else os.path.join(cur_cwd, d))
            continue

        if ".brief.md" not in seg:
            continue

        q = None
        k = 0
        n = len(seg)
        while k < n:
            ch = seg[k]
            if q == "'":
                if ch == "'":
                    q = None
                k += 1
                continue
            if ch == "\\" and k + 1 < n:
                k += 2
                continue
            if q == '"':
                if ch == '"':
                    q = None
                k += 1
                continue
            if ch in ("'", '"'):
                q = ch
                k += 1
                continue
            if ch == ">":
                prev = seg[k - 1] if k > 0 else ""
                nxt = seg[k + 1] if k + 1 < n else ""
                if prev == ">" or nxt in (">", "&"):
                    k += 2 if nxt in (">", "&") else 1
                    continue
                if prev == "2" and (k == 1 or seg[k - 2] in " \t("):
                    k += 1
                    continue
                after = k + 2 if nxt == "|" else k + 1
                tok, end = _read_shell_token(seg, after)
                if tok.endswith(".brief.md"):
                    targets.append((tok, cur_cwd))
                k = end
                continue
            k += 1

        if "tee" in seg:
            try:
                toks = shlex.split(seg, posix=True)
            except ValueError:
                toks = seg.split()
            if toks and os.path.basename(toks[0]) == "tee":
                append = False
                files: list[str] = []
                end_opts = False
                for t in toks[1:]:
                    if not end_opts and t == "--":
                        end_opts = True
                    elif not end_opts and t.startswith("--"):
                        if t == "--append":
                            append = True
                    elif not end_opts and t.startswith("-") and len(t) > 1:
                        if "a" in t[1:]:
                            append = True
                    else:
                        files.append(t)
                if not append:
                    for f in files:
                        if f.endswith(".brief.md"):
                            targets.append((f, cur_cwd))
    return targets


def _refuse(card_id: str) -> int:
    print(f"WHY:ID-REUSE {card_id} already ran: pick a new ID (or Edit the brief)", file=sys.stderr)
    return 2


def main() -> int:
    ev = json.load(sys.stdin)
    if not isinstance(ev, dict):
        raise ValueError("hook payload is not a JSON object")
    tool = ev.get("tool_name", "")
    inp = ev.get("tool_input") or {}
    if not isinstance(inp, dict):
        return 0
    root = _mdaai_root()
    cwd = ev.get("cwd") or os.getcwd()

    if tool == "Write":
        card_id = _check_target(inp.get("file_path", ""), cwd, root)
        if card_id:
            return _refuse(card_id)
        return 0

    if tool in ("Bash", "") and "command" in inp:
        cmd = inp.get("command") or ""
        if ".brief.md" not in cmd:
            return 0
        for target, eff_cwd in _bash_overwrite_targets(cmd, cwd):
            card_id = _check_target(target, eff_cwd, root)
            if card_id:
                return _refuse(card_id)
        return 0

    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except Exception as e:
        print(
            f"WARN brief-reuse-guard internal error ({type(e).__name__}: {e}): allowing",
            file=sys.stderr,
        )
        sys.exit(0)
