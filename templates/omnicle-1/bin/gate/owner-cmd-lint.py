#!/usr/bin/env python3
# owner-cmd-lint.py: blocks a reply that gives the owner a command they cannot run from their own computer.
# Runs as a hook of the AI session when it is about to stop.
# Without it, the owner gets vague steps or commands that only work on the server.
import json
import os
import re
import sys

SHELL_LANGS = {"", "bash", "sh", "zsh", "shell"}

FENCE_OPEN_RE = re.compile(r"^\s*(`{3,}|~{3,})\s*([A-Za-z0-9_+-]*)\s*$")
SSH_LEAD_RE = re.compile(r"^(?:[A-Za-z_][A-Za-z0-9_]*=\S+\s+)*ssh\s+")
HEREDOC_RE = re.compile(r"<<-?\s*['\"]?([A-Za-z0-9_]+)['\"]?")

HOST_MAIN_CMD_RE = re.compile(r"(?:/opt/mdaai/data/|/opt/mdaai/work/|/opt/mdaai/hq|\bbin/main-ops/|\b(?:sudo|systemctl)\b)")

PHRASE_PATTERNS = (
    (
        "log in as you usually do",
        re.compile(r"\blog\s+in\s+as\s+you\s+usually\s+do\b", re.IGNORECASE),
    ),
    ("on the server run", re.compile(r"\bon\s+the\s+server,?\s+run\b", re.IGNORECASE)),
    ("after logging in", re.compile(r"\bafter\s+logging\s+in\b", re.IGNORECASE)),
)


def last_text(payload):
    msg = payload.get("last_assistant_message")
    if isinstance(msg, str) and msg.strip():
        return msg
    tpath = payload.get("transcript_path")
    last = ""
    if isinstance(tpath, str) and tpath and os.path.isfile(tpath):
        with open(tpath, errors="replace") as fh:
            for line in fh:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue
                if not isinstance(obj, dict) or obj.get("type") != "assistant":
                    continue
                m = obj.get("message")
                if not isinstance(m, dict):
                    continue
                content = m.get("content")
                if isinstance(content, str):
                    text = content
                elif isinstance(content, list):
                    text = "\n".join(
                        x.get("text", "")
                        for x in content
                        if isinstance(x, dict) and x.get("type") == "text"
                    )
                else:
                    text = ""
                if text.strip():
                    last = text
    return last


def update_quote_state(line, quote):
    i = 0
    n = len(line)
    while i < n:
        ch = line[i]
        if quote is None:
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == "#":
                break
            if ch in ("'", '"'):
                quote = ch
        elif quote == "'":
            if ch == "'":
                quote = None
        elif quote == '"':
            if ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == '"':
                quote = None
        i += 1
    return quote


def find_issues(text):
    issues = []

    for label, pat in PHRASE_PATTERNS:
        if pat.search(text):
            issues.append(f"phrase '{label}'")

    in_fence = False
    fence_char = ""
    fence_len = 0
    check_block = False
    in_ssh_quote = None
    in_ssh_heredoc = None
    in_ssh_cont = False

    for raw_line in text.splitlines():
        if not in_fence:
            m = FENCE_OPEN_RE.match(raw_line)
            if m:
                in_fence = True
                fence_char = m.group(1)[0]
                fence_len = len(m.group(1))
                lang = m.group(2).lower()
                check_block = lang in SHELL_LANGS
                in_ssh_quote = None
                in_ssh_heredoc = None
                in_ssh_cont = False
            continue

        stripped = raw_line.strip()
        if stripped and set(stripped) == {fence_char} and len(stripped) >= fence_len:
            in_fence = False
            check_block = False
            in_ssh_quote = None
            in_ssh_heredoc = None
            in_ssh_cont = False
            continue

        if not check_block:
            continue

        if in_ssh_heredoc is not None:
            if stripped == in_ssh_heredoc:
                in_ssh_heredoc = None
            continue

        if in_ssh_quote is not None:
            in_ssh_quote = update_quote_state(raw_line, in_ssh_quote)
            continue

        if in_ssh_cont:
            hm = HEREDOC_RE.search(raw_line)
            if hm:
                in_ssh_heredoc = hm.group(1)
            in_ssh_quote = update_quote_state(raw_line, None)
            in_ssh_cont = (
                in_ssh_quote is None and in_ssh_heredoc is None and stripped.endswith("\\")
            )
            continue

        if not stripped or stripped.startswith("#"):
            continue

        if SSH_LEAD_RE.match(stripped):
            hm = HEREDOC_RE.search(raw_line)
            if hm:
                in_ssh_heredoc = hm.group(1)
            in_ssh_quote = update_quote_state(raw_line, None)
            in_ssh_cont = (
                in_ssh_quote is None and in_ssh_heredoc is None and stripped.endswith("\\")
            )
            continue

        if HOST_MAIN_CMD_RE.search(stripped):
            snippet = stripped[:100]
            issues.append(f"bare server command: `{snippet}`")

    return issues


def main():
    if os.environ.get("MDAAI_WORKER_ID"):
        return
    if os.environ.get("MDAAI_ROLE") == "helper":
        return

    payload = json.load(sys.stdin)
    if not isinstance(payload, dict):
        return
    if payload.get("stop_hook_active"):
        return
    if payload.get("agent_id") or payload.get("agent_type"):
        return

    text = last_text(payload)
    if not text:
        return

    issues = find_issues(text)
    if not issues:
        return

    shown = "; ".join(issues[:4])
    if len(issues) > 4:
        shown += f" (+{len(issues) - 4} more)"
    reason = (
        f"OWNER-CMD-LINT: owner-facing command/instruction must be runnable directly from the Mac "
        f"(found: {shown}). Rewrite with the full Mac entry point: "
        f"wrap as ssh -t user@192.0.2.10 '<cmd>'."
    )
    print(json.dumps({"decision": "block", "reason": reason}))


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception:
        pass
    sys.exit(0)
