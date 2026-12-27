# _mainhook.py: holds shared helpers for the hooks that guard the AI session.
# Imported by gate programs to read hook input, tell session roles apart and log verdicts.
# Without it, each gate would do this its own way and they could disagree.
import json
import os
import random
import sys
import time

ROOT = os.environ.get("MDAAI_GATE_ROOT", "/opt/mdaai/hq")


def path(rel):
    return os.path.join(ROOT, rel)


def event(gate, verdict, why="", ms=0):
    try:
        ts = time.strftime("%F %T", time.localtime())
        why = " ".join(str(why).split())[:200]
        with open(path("state/gates/events.tsv"), "a") as f:
            f.write(
                f"{time.time_ns() % 10**10}{random.randint(0, 99)}\t{ts}\t{gate}\t{verdict}\t{ms}\thook\t{why}\n"
            )
    except Exception:
        pass


def read_payload():
    raw = sys.stdin.read()
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("hook payload is not an object")
    return data


def gates_off(gate):
    if os.path.exists(path("state/main/gates-off")):
        event(gate, "off", "state/main/gates-off present")
        return True
    return False


def main_session_id():
    try:
        with open(path("state/main/session-id")) as f:
            return f.read().strip() or None
    except OSError:
        return None


def _read(rel):
    try:
        with open(path(rel)) as f:
            return f.read()
    except OSError:
        return ""


def standby(payload):
    sid = payload.get("session_id")
    if not sid or sid == main_session_id():
        return False
    try:
        old = json.loads(_read("state/main/handover.json") or "{}").get("old")
    except (ValueError, AttributeError):
        old = None
    return sid == old or sid in _read("state/main/pending-archive").split()


def standby_refusal():
    return (
        f"REFUSED: you are no longer MAIN, v{_read('state/main/version').strip() or '?'} is. You only check it: wait for its "
        'debug statement, then answer with bin/main-ops/handover-confirm send "<what is missing>" or '
        "bin/main-ops/handover-confirm ok (a longer text: Write it to state/out/v<N>/<name>.md and send that file)."
    )


def role(payload):
    if os.environ.get("MDAAI_ROLE") == "helper":
        return "helper"
    if payload.get("agent_id") or payload.get("agent_type"):
        return "agent"
    sid = payload.get("session_id")
    mid = main_session_id()
    if sid and mid and sid == mid:
        return "main"
    return "standby" if standby(payload) else "other"


def transcript_tokens(tpath):
    with open(tpath, "rb") as f:
        f.seek(0, 2)
        n = f.tell()
        f.seek(max(0, n - 400_000))
        tail = f.read().splitlines()
    for line in reversed(tail):
        if b'"usage"' not in line:
            continue
        try:
            obj = json.loads(line)
            if obj.get("isSidechain"):
                continue
            u = obj["message"]["usage"]
            return (
                u.get("input_tokens", 0)
                + u.get("cache_read_input_tokens", 0)
                + u.get("cache_creation_input_tokens", 0)
            )
        except Exception:
            continue
    return None
