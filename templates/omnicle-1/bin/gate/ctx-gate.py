#!/usr/bin/env python3
# ctx-gate.py: refuses tool calls in a main session that is past its context limit, except to hand over.
# Runs as a hook of the AI session before every tool call.
# Without it, the main session can ignore the warnings and run out of room with no handover.
import os
import re
import shlex
import subprocess
import sys
import time

GATE = "ctx-gate"
DUE, LIMIT, OVERRIDE_MAX = 400_000, 500_000, 550_000
try:
    with open(
        os.environ.get("CTX_GATE_MODE")
        or os.path.join(os.path.dirname(os.path.abspath(__file__)), "../../state/rules/MODE")
    ) as _f:
        if "CRUNCH" in next((x for x in _f if x.strip() and not x.startswith("#")), "").upper():
            DUE, LIMIT, OVERRIDE_MAX = 600_000, 650_000, 700_000
except OSError:
    pass
ALLOW_CMDS = (
    "bin/main-handover.sh",
    "bin/main-ops/note",
    "bin/main-ops/owner-order",
    "bin/main-ops/mdaai-commit",
    "bin/main-ops/handover-gate",
    "bin/main-ops/handover-pack",
    "bin/main-ops/handover-doctor",
    "bin/main-ops/enforce-doctor",
    "bin/main-ops/remote-leftovers",
    "bin/say",
)
STANDBY_CMDS = ("bin/main-ops/handover-confirm",)
REHEARSE_BEFORE = 50_000


def rehearse_once(tok, sid, M):
    if tok < DUE - REHEARSE_BEFORE:
        return
    mark = M.path("state/main/rehearsal-started")
    try:
        with open(mark) as f:
            if f.read().strip() == sid:
                return
    except OSError:
        pass
    with open(mark, "w") as f:
        f.write(sid + "\n")
    subprocess.Popen(
        [
            *os.environ.get("CTX_GATE_SPAWN", "systemd-run --user -q --collect").split(),
            os.path.join(M.ROOT, "bin/main-ops/handover-pack"),
            "rehearse",
        ],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )


def allowlisted(tool, tin, root, cmds=ALLOW_CMDS):
    if tool in ("Write", "Edit", "Read"):
        p = os.path.normpath(str(tin.get("file_path", "")))
        d, name = os.path.split(p)
        rel = os.path.relpath(p, root)
        if re.fullmatch(r"state/out/v\d+/[\w.-]+\.(md|txt)", rel):
            return True
        if tool == "Read" and (
            rel == "state/main/rehearsal.txt" or rel.startswith("private/main/pack/")
        ):
            return True
        return (
            d == os.path.join(root, "state/main")
            and re.fullmatch(r"handover[\w.-]*\.prompt", name) is not None
        )
    if tool != "Bash" or tin.get("run_in_background"):
        return False
    cmd = str(tin.get("command", "")).strip()
    bare = re.sub(r"""'[^']*'|"(?:[^"\\]|\\.)*\"""", "", cmd, flags=re.S)
    if not cmd or "\n" in bare or "$(" in cmd or "`" in cmd:
        return False
    try:
        lex = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        toks = list(lex)
    except ValueError:
        return False
    while toks and re.fullmatch(r"(SUMMARY|KIND|OWNER_ORDERED|MOCK_OK|FMT_SKIP)=.*", toks[0], re.S):
        toks = toks[1:]
    if len(toks) >= 3 and toks[-2] == "<":
        toks = toks[:-2]
    if not toks or any(t and set(t) <= set(";&|<>()") for t in toks):
        return False
    exe = toks[0]
    for prefix in (root + "/", "./"):
        if exe.startswith(prefix):
            exe = exe[len(prefix) :]
    if exe in cmds:
        return True
    return cmds is ALLOW_CMDS and exe == "bin/main-ops/inbox-wait" and toks[1:] == ["--drain"]


def override_limit(sid, path):
    try:
        with open(path) as f:
            parts = f.read().split(None, 2)
    except OSError:
        return None
    if len(parts) < 3 or not parts[0].isdigit() or parts[1] != sid or not parts[2].strip():
        return None
    n = int(parts[0])
    if n > OVERRIDE_MAX:
        return "over"
    return max(n, LIMIT)


def standby(payload, M):
    if M.gates_off(GATE):
        return 0, ""
    tool, tin = payload.get("tool_name", ""), payload.get("tool_input") or {}
    if allowlisted(tool, tin, M.ROOT, STANDBY_CMDS):
        return 0, ""
    if tool in ("Read", "Glob", "Grep"):
        try:
            tok = M.transcript_tokens(payload["transcript_path"])
        except (OSError, KeyError):
            tok = None
        if tok is None or tok < LIMIT:
            return 0, ""
    M.event(GATE, "refuse", f"standby session; {tool}")
    return 2, "CTX-GATE " + M.standby_refusal()


def decide(payload, M):
    if M.standby(payload):
        return standby(payload, M)
    if M.role(payload) != "main":
        return 0, ""
    if M.gates_off(GATE):
        return 0, ""
    sid = payload.get("session_id", "")
    tin = payload.get("tool_input") or {}
    tool = payload.get("tool_name", "")
    tpath = payload.get("transcript_path")
    tok = None
    try:
        tok = M.transcript_tokens(tpath) if tpath else None
    except Exception as e:
        M.event(GATE, "error", f"transcript unreadable: {type(e).__name__}; allow")
    if tok is None:
        return 0, ""
    if tok >= DUE:
        try:
            with open(M.path("state/main/handover-due"), "w") as f:
                f.write(f"{tok} {sid} {time.strftime('%F %T')}\n")
        except OSError as e:
            M.event(GATE, "error", f"handover-due write: {e}")
    try:
        rehearse_once(tok, sid, M)
    except Exception as e:
        M.event(GATE, "error", f"rehearsal not started: {type(e).__name__}")
    limit = LIMIT
    ov = override_limit(sid, M.path("state/main/ctx-override"))
    if ov == "over":
        M.event(GATE, "warn", f"ctx-override above {OVERRIDE_MAX} ignored")
    elif ov:
        limit = ov
    if tok < limit:
        return 0, ""
    if allowlisted(tool, tin, M.ROOT):
        M.event(GATE, "pass", f"allowlist {tool} at {tok}")
        return 0, ""
    why = f"context {tok} >= {limit}"
    M.event(GATE, "refuse", f"{why}; {tool}")
    return 2, (
        f"CTX-GATE REFUSED: {why}. Hand over now: write state/main/handover-<v>.prompt, then "
        f"bin/main-handover.sh <prompt>; it refuses and you cannot clear it: bin/main-ops/handover-doctor start "
        f'"<reason>". Allowed: {", ".join(ALLOW_CMDS)}, inbox-wait --drain.'
    )


def main():
    try:
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import _mainhook as M
    except Exception as e:
        print(
            f"CTX-GATE REFUSED: the gate is broken, bin/gate/_mainhook.py cannot be loaded ({type(e).__name__}: {e}). "
            "Restore it in a terminal (git checkout -- bin/gate) before any further call.",
            file=sys.stderr,
        )
        return 2
    try:
        payload = M.read_payload()
    except Exception as e:
        M.event(GATE, "error", f"bad payload: {type(e).__name__}; allow")
        return 0
    try:
        code, msg = decide(payload, M)
    except Exception as e:
        M.event(GATE, "error", f"{type(e).__name__}: {e}; allow")
        return 0
    if msg:
        print(msg, file=sys.stderr)
    return code


if __name__ == "__main__":
    sys.exit(main())
