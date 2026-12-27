#!/usr/bin/env python3
# worker-observe.py: turns the output of a worker into small progress events and sends them to a
# local dashboard service. Events that cannot be sent are kept in a file.
# Run by hand with --replay-root to send the kept events without starting workers again.
import json
import fcntl
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import threading
import tempfile
import time
import urllib.request
import uuid

U64 = (1 << 64) - 1
TOOLS = {
    "command_execution",
    "mcp_tool_call",
    "web_search",
    "tool_call",
    "file_change",
    "computer_tool_call",
}
WHY_CODES = {"OWN", "DEP", "SPEC", "TOOL", "INFRA", "SIZE", "GRANT"}
RESULT_MAX_BYTES = 65536
SPOOL_NAME = "observe.v2.spool.jsonl"
LEGACY_SPOOL_NAME = "observe.spool.jsonl"
PENDING_SCAN_S = 60


def valid_why(value):
    if not isinstance(value, str) or not 0 < len(value) <= 4096 or not value.isprintable():
        return False
    code, separator, reason = value.partition(" ")
    return bool(
        code in WHY_CODES and separator and reason.strip(" ") and not reason.startswith(" ")
    )


def parse_result(directory):
    unknown = {"result": "unknown"}
    directory_fd = result_fd = None
    try:
        path = Path(directory).absolute()
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
        directory_fd = os.open(path.anchor, flags)
        for part in path.parts[1:]:
            if part == "..":
                return unknown
            next_fd = os.open(part, flags, dir_fd=directory_fd)
            os.close(directory_fd)
            directory_fd = next_fd
        result_fd = os.open(
            "RESULT.md", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd
        )
        info = os.fstat(result_fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > RESULT_MAX_BYTES:
            return unknown
        with os.fdopen(result_fd, "rb") as source:
            result_fd = None
            raw = source.read(RESULT_MAX_BYTES + 1)
        if len(raw) > RESULT_MAX_BYTES:
            return unknown
        lines = raw.decode("utf-8").split("\n")
        first = lines[0].removesuffix("\r").strip(" ")
        outcome, inline, why = first.partition(" WHY:")
        result = {"DID IT": "DID", "DIDN'T DO IT": "DIDNT"}.get(outcome)
        if result is None:
            return unknown
        if not inline:
            second = lines[1].removesuffix("\r") if len(lines) > 1 else ""
            if not second.startswith("WHY:"):
                return unknown
            why = second[4:]
        if not why.startswith(" "):
            return unknown
        why = why.strip(" ")
        return {"result": result, "why": why} if valid_why(why) else unknown
    except (OSError, ValueError, UnicodeError):
        return unknown
    finally:
        if result_fd is not None:
            os.close(result_fd)
        if directory_fd is not None:
            os.close(directory_fd)


def counter(value):
    return type(value) is int and 0 <= value <= U64


def parse_line(line):
    if len(line) > 1048576:
        return None
    try:
        event = json.loads(line)
        if not isinstance(event, dict):
            return None
        kind = event.get("type")
        if kind in ("item.started", "item.completed"):
            item = event.get("item")
            if not isinstance(item, dict) or item.get("type") not in TOOLS:
                return None
            fields = {"tool": item["type"]}
            if kind == "item.completed":
                if item["type"] == "command_execution":
                    code = item.get("exit_code")
                    if type(code) is int and -(1 << 63) <= code < (1 << 63):
                        fields["exit"] = code
                elif item["type"] in ("file_change", "mcp_tool_call"):
                    status = item.get("status")
                    if status == "completed":
                        fields["exit"] = 0
                    elif status == "failed":
                        fields["exit"] = 1
            return ("tool.pre" if kind == "item.started" else "tool.post", fields)
        if kind == "turn.completed":
            raw = event.get("usage")
            if not isinstance(raw, dict):
                return None
            tokens = {
                "in": raw.get("input_tokens"),
                "out": raw.get("output_tokens"),
                "cache_read": raw.get("cached_input_tokens"),
                "reasoning": raw.get("reasoning_output_tokens"),
            }
            if (
                not all(counter(tokens[k]) for k in ("in", "out"))
                or any(v is not None and not counter(v) for v in tokens.values())
                or (tokens["cache_read"] is not None and tokens["cache_read"] > tokens["in"])
                or (tokens["reasoning"] is not None and tokens["reasoning"] > tokens["out"])
            ):
                return None
            return "worker.usage", {"tokens": tokens}
    except (ValueError, TypeError, UnicodeError):
        pass
    return None


def private_post(op, event):
    base = Path(op) / "state/harness/mac"
    endpoint = os.environ.get("SITE_OBSERVE_ENDPOINT")
    if not endpoint:
        ready = json.loads(
            Path(os.environ.get("SITE_OBSERVE_READINESS_FILE", base / "readiness.json")).read_text()
        )
        hq = [c for c in ready["components"] if c["component"] == "hq"]
        if len(hq) != 1 or type(hq[0]["port"]) is not int or not 0 < hq[0]["port"] < 65536:
            raise ValueError("unavailable")
        endpoint = "http://127.0.0.1:" + str(hq[0]["port"])
    endpoint = endpoint.rstrip("/")
    if not endpoint.endswith("/workers/observe"):
        endpoint += "/workers/observe"
    credentials = json.loads(
        Path(os.environ.get("SITE_OBSERVE_TOKEN_FILE", base / "bearers.json")).read_text()
    )
    token = credentials["extension"]
    if not isinstance(token, str) or not token:
        raise ValueError("unavailable")
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(event).encode(),
        headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
    )

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args, **kwargs):
            return None

    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())
    with opener.open(request, timeout=0.75) as response:
        if not 200 <= response.status < 300:
            raise ValueError("unavailable")


@contextmanager
def spool_lock(path):
    if path.is_symlink():
        raise ValueError("spool symlink")
    fd = os.open(path.parent / ".observe.lock", os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def write_spool(path, lines):
    fd, name = tempfile.mkstemp(prefix=".observe-write-", dir=path.parent)
    with os.fdopen(fd, "wb") as output:
        output.write(b"".join(lines))
        output.flush()
        os.fsync(output.fileno())
    os.replace(name, path)
    fd = os.open(path.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def valid_record(row):
    required = {"event", "lane", "card", "attempt", "seq", "lead", "model", "effort", "pid", "ts"}
    if (
        not isinstance(row, dict)
        or not required <= row.keys()
        or row.keys() - required - {"tool", "tokens", "exit", "result", "why"}
    ):
        return False
    if row["event"] not in {"worker.start", "tool.pre", "tool.post", "worker.usage", "worker.end"}:
        return False
    if {"result", "why"} & row.keys() and row["event"] != "worker.end":
        return False
    if "exit" in row and row["event"] not in ("tool.post", "worker.end"):
        return False
    if "result" in row and row["result"] not in ("DID", "DIDNT", "unknown"):
        return False
    if "why" in row and ("result" not in row or not valid_why(row["why"])):
        return False
    if row.get("result") in ("DID", "DIDNT") and "why" not in row:
        return False
    safe = lambda value: (
        isinstance(value, str)
        and 0 < len(value) <= 192
        and all(c.isascii() and (c.isalnum() or c in "-_.:/@+") for c in value)
    )
    if not all(safe(row[k]) for k in ("lane", "card", "attempt", "lead", "model", "effort")):
        return False
    if not all(counter(row[k]) for k in ("seq", "pid", "ts")):
        return False
    if "tool" in row and not safe(row["tool"]):
        return False
    if "exit" in row and not (type(row["exit"]) is int and -(1 << 63) <= row["exit"] < (1 << 63)):
        return False
    if "tokens" in row:
        tokens = row["tokens"]
        if (
            not isinstance(tokens, dict)
            or not {"in", "out"} <= tokens.keys()
            or tokens.keys() - {"in", "out", "cache_read", "reasoning"}
            or not all(counter(tokens[k]) for k in ("in", "out"))
            or any(v is not None and not counter(v) for v in tokens.values())
        ):
            return False
    return True


def recover_spool(path):
    if not path.exists():
        return []
    raw = path.read_bytes()
    lines, damaged = [], []
    for line in raw.splitlines(keepends=True):
        try:
            row = json.loads(line)
            if not valid_record(row):
                raise ValueError("record")
            lines.append(line.rstrip(b"\r\n") + b"\n")
        except (ValueError, UnicodeError):
            damaged.append(line)
    if damaged:
        evidence = path.parent / ("observe.spool.damaged." + uuid.uuid4().hex + ".bin")
        fd = os.open(evidence, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as output:
            output.write(b"".join(damaged))
            output.flush()
            os.fsync(output.fileno())
    if damaged or b"".join(lines) != raw:
        write_spool(path, lines)
    return lines


def replay_path(path, transport):
    while True:
        with spool_lock(path):
            lines = recover_spool(path)
        if not lines:
            return
        transport(json.loads(lines[0]))
        with spool_lock(path):
            current = recover_spool(path)
            if current and current[0] == lines[0]:
                write_spool(path, current[1:])


def replay_pending(op, transport=None, exclude=None):
    transport = transport or (lambda row: private_post(op, row))
    root = Path(op) / "lanes"
    paths = set()
    for name in (LEGACY_SPOOL_NAME, SPOOL_NAME):
        paths.update(root.glob("*/w-*/" + name))
        paths.update(root.glob("*/w-*/w-*/" + name))
    for path in sorted(paths):
        try:
            if (
                path == exclude
                or path.is_symlink()
                or path.parent.is_symlink()
                or not path.resolve().is_relative_to(root.resolve())
                or path.stat().st_size == 0
            ):
                continue
            replay_path(path, transport)
        except Exception:
            pass


class Observer:
    def __init__(self, directory, op, lane, card, model, effort, pid, lead=None, transport=None):
        self.path = Path(directory) / SPOOL_NAME
        self.op = op
        self.transport = transport or (lambda event: private_post(op, event))
        self.identity = dict(
            lane=lane,
            card=card,
            attempt=uuid.uuid4().hex,
            lead=lead or os.environ.get("SITE_WORKER_LEAD", lane),
            model=model,
            effort=effort,
            pid=pid,
        )
        self.seq = 0
        self.usage_previous = None
        self.lock = threading.Lock()
        self.wake = threading.Event()
        self.thread = threading.Thread(target=self._sender, daemon=True)
        self.thread.start()

    def emit(self, event, **fields):
        try:
            with self.lock, spool_lock(self.path):
                self.seq += 1
                record = dict(
                    self.identity, event=event, seq=self.seq, ts=time.time_ns() // 1000000, **fields
                )
                lines = recover_spool(self.path)
                lines.append(json.dumps(record, separators=(",", ":")).encode() + b"\n")
                write_spool(self.path, lines)
            self.wake.set()
        except Exception:
            pass

    def line(self, line):
        try:
            parsed = parse_line(line)
            if not parsed:
                return
            if parsed[0] != "worker.usage":
                self.emit(parsed[0], **parsed[1])
                return
            current = parsed[1]["tokens"]
            prior = self.usage_previous
            if prior is not None and any(current[k] < prior[k] for k in ("in", "out")):
                return
            delta = {}
            for key, value in current.items():
                previous = 0 if prior is None else prior.get(key)
                delta[key] = (
                    value - previous
                    if value is not None and previous is not None and value >= previous
                    else None
                )
            self.usage_previous = dict(current)
            self.emit("worker.usage", tokens=delta)
        except Exception:
            pass

    def replay(self):
        legacy = self.path.with_name(LEGACY_SPOOL_NAME)
        if legacy.exists():
            replay_path(legacy, self.transport)
        replay_path(self.path, self.transport)

    def _sender(self):
        scanned = None
        while True:
            self.wake.wait(1)
            self.wake.clear()
            try:
                self.replay()
            except Exception:
                pass
            if scanned is None or time.monotonic() - scanned >= PENDING_SCAN_S:
                replay_pending(self.op, self.transport, exclude=self.path)
                scanned = time.monotonic()

    def end(self, code):
        self.emit("worker.end", exit=code, **parse_result(self.path.parent))

    def drain_after_exit(self, timeout=1.0):
        deadline = time.monotonic() + timeout
        self.wake.set()
        while time.monotonic() < deadline:
            try:
                if not self.path.exists() or self.path.stat().st_size == 0:
                    return
            except OSError:
                return
            time.sleep(0.01)


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Replay retained worker telemetry without relaunching workers"
    )
    parser.add_argument("--replay-root", required=True)
    replay_pending(parser.parse_args().replay_root)
