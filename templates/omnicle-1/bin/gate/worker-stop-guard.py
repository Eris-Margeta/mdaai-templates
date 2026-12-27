#!/usr/bin/env python3
# worker-stop-guard.py: stops a worker from ending with no result line or while its background job still runs.
# Runs as a hook of the AI session when a worker tries to finish its turn.
# Without it, a worker goes silent and nobody learns if the card is done.
import json, os, re, subprocess, sys

MAX_UNIT, MAX_NOUNIT = 120, 2


def last_text(d):
    t = d.get("last_assistant_message")
    if isinstance(t, str) and t.strip():
        return t
    p = d.get("transcript_path")
    last = ""
    if p and os.path.isfile(p):
        for line in open(p, errors="replace"):
            try:
                o = json.loads(line)
            except ValueError:
                continue
            m = o.get("message") if isinstance(o, dict) else None
            if o.get("type") == "assistant" and isinstance(m, dict):
                c = m.get("content")
                if isinstance(c, str):
                    s = c
                else:
                    s = "\n".join(
                        x.get("text", "")
                        for x in c or []
                        if isinstance(x, dict) and x.get("type") == "text"
                    )
                if s.strip():
                    last = s
    return last


def has_result(text, wid):
    w = re.escape(wid)
    return bool(
        re.search(r"\b(DID|DIDNT) " + w + r"\b", text)
        or re.search(w + r" (GOOD|BAD)\b", text)
        or re.search(r"^\s*(FOUND|UNKNOWN)\b", text, re.M)
    )


def bad_didnt(text, wid):
    return bool(re.search(r"\bDIDNT " + re.escape(wid) + r" WHY:(INFRA|DEP)\b", text))


def own(units, wid):
    p = f"mdaai-bg-{wid}"
    return [u for u in units if u == p or u.startswith(p + "-")]


def active_units(wid):
    o = os.environ.get("WSG_UNITS")
    if o is not None:
        return own([u.removesuffix(".service") for u in o.split()], wid)
    r = subprocess.run(
        [
            "systemctl",
            "--user",
            "list-units",
            "--state=active",
            "--plain",
            "--no-legend",
            f"mdaai-bg-{wid}*",
        ],
        capture_output=True,
        text=True,
        timeout=10,
    )
    return own(
        [l.split()[0].removesuffix(".service") for l in r.stdout.splitlines() if l.strip()], wid
    )


def main():
    wid = os.environ.get("EXAMPLETOOL_CALLER")
    root = os.environ.get("MDAAI_ROOT") or "/opt/mdaai/hq"
    if not wid or not os.path.exists(f"{root}/state/workers/{wid}.run.sh"):
        return
    d = json.load(sys.stdin)
    text = last_text(d)
    done = has_result(text, wid)
    if done and not bad_didnt(text, wid):
        return
    units = active_units(wid)
    if done and not units:
        return
    sid = str(d.get("session_id", ""))
    cf = f"{root}/state/workers/.stopguard/{wid}.json"
    try:
        cnt = json.load(open(cf))
    except (OSError, ValueError):
        cnt = {}
    n = cnt.get(sid, 0) if isinstance(cnt, dict) else 0
    if n >= (MAX_UNIT if units else MAX_NOUNIT):
        return
    os.makedirs(os.path.dirname(cf), exist_ok=True)
    json.dump({sid: n + 1}, open(cf, "w"))
    if done:
        jobs = ", ".join(u.removeprefix("mdaai-bg-") for u in units)
        why = (
            f"Your own bg unit(s) {jobs} are still active (queued/running). A queued Mac job is not INFRA. "
            f"Wait with `bin/main-ops/bg wait <job>` (repeat on rc 124) until BG-END, then write your real result line."
        )
    elif units:
        names = ", ".join(
            f"{u} (log state/out/bg-{u.removeprefix('mdaai-bg-')}.log)" for u in units
        )
        why = (
            f"Your bg step is still running: {names}. A headless worker is never woken again after its turn ends. "
            f"Keep waiting in the foreground (htim wait-active / poll the log in <=9-min Bash calls) until it ends, "
            f"then finish with your last line `DID {wid} ...` or `DIDNT {wid} WHY:...`."
        )
    else:
        why = f"End with your last line `DID {wid} ...` / `DIDNT {wid} WHY:...` (METHOD)."
    print(json.dumps({"decision": "block", "reason": why}))


try:
    main()
except Exception as e:
    print(f"WARN worker-stop-guard: {e!r}", file=sys.stderr)
sys.exit(0)
