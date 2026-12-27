#!/usr/bin/env python3
# owner-capture.py: saves each message from the owner word for word, and notes a request to ship.
# Runs as a hook of the AI session on a new prompt, after tool calls and at stop.
# Without it, an order can be lost or misremembered when the context is shortened.
import fcntl
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(os.environ.get("MDAAI_ROOT", "/opt/mdaai/hq"))
CHAT = ROOT / "private/chat"
SKIP_MARKERS = (
    "# MAIN CORE (generated",
    "<task-notification>",
    "[SYSTEM NOTIFICATION",
    "<local-command",
    "<command-name>",
)
REMINDER = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)
EMPTY_PASTE = re.compile(r'<pasted_content id="([^"]*)">\s*</pasted_content(?: id="\1")?>')
RESUME_MARKER = "[main-loop resume: not owner input]"
DOCTOR_STARTS = (
    "You are the HANDOVER DOCTOR of MDAAI-HQ ",
    "One more reason for you, the handover doctor: ",
)
SHIP_RE = re.compile(r"ship(?:\s+([A-Za-z0-9][A-Za-z0-9._-]*))?", re.I)


def owner_texts(rec):
    t = rec.get("type")
    ts = rec.get("timestamp") or ""
    if (
        rec.get("entrypoint") != "cli"
    ):
        return
    if t == "user" and not rec.get("isMeta") and not rec.get("isSidechain"):
        content = (rec.get("message") or {}).get("content")
        if isinstance(content, str):
            yield ts, content
        elif isinstance(content, list) and not any(
            isinstance(c, dict) and c.get("type") == "tool_result" for c in content
        ):
            text = "\n".join(
                c.get("text", "")
                for c in content
                if isinstance(c, dict) and c.get("type") == "text"
            )
            if text:
                yield ts, text
    elif t == "attachment":
        att = rec.get("attachment") or {}
        if att.get("type") == "queued_command" and isinstance(att.get("prompt"), str):
            yield ts, att["prompt"]


def owner_body(text):
    body, reminders = REMINDER.subn("", text)
    if reminders and not EMPTY_PASTE.sub("", body).strip():
        return ""
    return body.strip()


def local_time(ts):
    try:
        dt = datetime.fromisoformat(ts.replace("Z", "+00:00"))
    except ValueError:
        dt = datetime.now(ZoneInfo("UTC"))
    return dt.astimezone(ZoneInfo(os.environ.get("TZ") or "UTC"))


AGAIN = 600
LOCK_WAIT = 2


def message_key(body, stamp=None):
    return hashlib.sha1((body if stamp is None else f"{stamp}\0{body}").encode()).hexdigest()[:12]


def flat_text(body):
    return " ".join(body.split())[:160].replace("\t", " ")


def log_rows():
    log, rows = CHAT / "LOG.tsv", {}
    if log.exists():
        for line in log.read_text(encoding="utf-8", errors="replace").split("\n"):
            f = line.split("\t")
            if len(f) == 4:
                rows.setdefault(f[3], []).append((f[0], f[2]))
    return rows


def is_known(rows, ts, body):
    first = message_key(body)
    stamps = [t for t, k in rows.get(flat_text(body), ()) if k in (first, message_key(body, t))]
    try:
        sent = datetime.fromisoformat(ts.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return bool(stamps)
    for t in stamps:
        try:
            at = datetime.strptime(t, "%Y-%m-%d %H:%M:%S").replace(tzinfo=ZoneInfo(os.environ.get("TZ") or "UTC"))
        except ValueError:
            return True
        if any(abs(sent - at.replace(fold=n).timestamp()) <= AGAIN for n in (0, 1)):
            return True
    return False


def lock_chat():
    fd = os.open(CHAT, os.O_RDONLY)
    end = time.monotonic() + LOCK_WAIT
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fd
        except BlockingIOError:
            if time.monotonic() > end:
                os.close(fd)
                return None
            time.sleep(0.02)


def ship_request(ts, body):
    m = SHIP_RE.fullmatch(body.strip())
    if not m:
        return
    key = hashlib.sha1((ts + "\0" + body.strip()).encode()).hexdigest()[:12]
    seen_file = CHAT / ".ship-seen"
    seen = set(seen_file.read_text().split()) if seen_file.exists() else set()
    if key in seen:
        return
    target = m.group(1) or "all"
    req = ROOT / "state/main/SHIP-REQUEST"
    req.parent.mkdir(parents=True, exist_ok=True)
    have = req.read_text(encoding="utf-8").split() if req.exists() else []
    if target not in have:
        with req.open("a", encoding="utf-8") as fh:
            fh.write(target + "\n")
    with seen_file.open("a", encoding="utf-8") as fh:
        fh.write(key + "\n")


def capture(transcript, session):
    CHAT.mkdir(parents=True, exist_ok=True)
    off_file = CHAT / f".offset-{session}"
    if off_file.exists() and off_file.read_text() == str(transcript.stat().st_size):
        return 0
    lock = lock_chat()
    if lock is None:
        return 0
    try:
        return capture_locked(transcript, session, off_file)
    finally:
        os.close(lock)


def capture_locked(transcript, session, off_file):
    seen_file = CHAT / ".seen"
    start = int(off_file.read_text()) if off_file.exists() else 0
    size = transcript.stat().st_size
    if size < start:
        start = 0
    if size == start:
        return 0
    seen = set(seen_file.read_text().split()) if seen_file.exists() else set()
    rows = None
    new = 0
    with transcript.open("rb") as fh:
        fh.seek(start)
        data = fh.read(size - start)
    last_nl = data.rfind(b"\n")
    if last_nl < 0:
        return 0
    consumed = data[: last_nl + 1]
    for line in consumed.splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        for ts, text in owner_texts(rec):
            body = owner_body(text)
            if not body or any(m in body for m in SKIP_MARKERS):
                continue
            if body.split("\n", 1)[0].strip() == RESUME_MARKER:
                continue
            if body.startswith(DOCTOR_STARTS):
                continue
            ship_request(ts, body)
            rows = log_rows() if rows is None else rows
            if is_known(rows, ts, body):
                continue
            when = local_time(ts)
            stamp, flat = f"{when:%Y-%m-%d %H:%M:%S}", flat_text(body)
            key = message_key(body)
            if any(k == key for _, k in rows.get(flat, ())):
                key = message_key(body, stamp)
            rows.setdefault(flat, []).append((stamp, key))
            seen.add(
                key
            )
            with (CHAT / f"{when:%Y%m%d}.md").open("a", encoding="utf-8") as out:
                out.write(
                    f"\n## {when:%d.%m %H:%M:%S} local time (session {session[:8]}, {key})\n{body}\n"
                )
            with (CHAT / "LOG.tsv").open("a", encoding="utf-8") as log:
                log.write(f"{stamp}\t{session[:8]}\t{key}\t{flat}\n")
            new += 1
    seen_file.write_text("\n".join(sorted(seen)) + "\n")
    off_file.write_text(str(start + len(consumed)))
    return new


def main():
    try:
        payload = json.load(sys.stdin)
    except ValueError:
        return
    transcript = Path(payload.get("transcript_path") or "")
    session = payload.get("session_id") or "unknown"
    if not transcript.is_file():
        return
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT", "cli") != "cli":
        return
    new = capture(transcript, session)
    if new and payload.get("hook_event_name") == "UserPromptSubmit":
        print(
            json.dumps(
                {
                    "hookSpecificOutput": {
                        "hookEventName": "UserPromptSubmit",
                        "additionalContext": "owner-capture: message saved verbatim to private/chat/. Any order, limit, number or permission in it -> "
                        "private/orders + STANDING/rules file in this same step.",
                    }
                }
            )
        )


if __name__ == "__main__":
    try:
        main()
    except Exception:
        pass
    sys.exit(0)
