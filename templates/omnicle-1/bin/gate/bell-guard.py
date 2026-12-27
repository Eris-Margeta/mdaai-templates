#!/usr/bin/env python3
# bell-guard.py: stops the main session from ending a turn while something still needs attention.
# Runs as a Stop hook of the AI session.
# Without it, results can sit unread, or a waiting card or a promise can be forgotten.
import fcntl, hashlib, json, os, re, signal, subprocess, sys, time
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
ROOT = os.environ.get("MDAAI_ROOT") or "/opt/mdaai/hq"
SEEN = os.path.join(ROOT, "state/cards/stop-seen.json")
REPEAT_S = 30 * 60
ORDERS_MAX_S = 5
WRITE_MAX_S = 2
UNSORTED = re.compile(
    r'bin/main-ops/orders s [0-9a-f]{12} "demand" \.\.\.   # \d\d-\d\d \d\d:\d\d.*'
)
NO_ANSWER = (
    "LOG.tsv cannot be read",
    "has no head",
)


def bell_alive():
    fake = os.environ.get("BELL_GUARD_BELL")
    if fake:
        return fake == "alive"
    return (
        subprocess.run(["pgrep", "-f", "main-ops/inbox-wai[t]"], capture_output=True).returncode
        == 0
    )


def card_block():
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli":
        return ""
    r = subprocess.run(
        [str(HERE.parent / "main-ops/card-ledger"), "--waiting"],
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ, MDAAI_ROOT=ROOT),
    )
    rows = [l for l in r.stdout.splitlines() if l.strip()]
    if r.returncode != 1 or not rows:
        return ""
    digest = hashlib.sha256(
        "\n".join(sorted(l.split()[1] for l in rows if len(l.split()) > 1)).encode()
    ).hexdigest()[:16]
    try:
        seen = json.load(open(SEEN))
    except (OSError, ValueError):
        seen = {}
    now = time.time()
    if seen.get("digest") == digest and now - seen.get("at", 0) < REPEAT_S:
        return ""
    os.makedirs(os.path.dirname(SEEN), exist_ok=True)
    tmp = SEEN + ".tmp"
    with open(tmp, "w") as stream:
        json.dump({"digest": digest, "at": now, "n": len(rows)}, stream)
    os.replace(tmp, SEEN)
    shown = " | ".join(rows[:25]) + (
        f" | ... +{len(rows) - 25} (state/cards/LEDGER.tsv waiting=1)" if len(rows) > 25 else ""
    )
    return (
        f"CARDGATE: {len(rows)} card(s) waiting > 30 min. Decide each before ending the turn: "
        'launch (card-launch.sh / claude-worker.sh), land (land-card.sh), or add "<ID> <reason>" to '
        f'state/main/abandoned.txt (or "HOLD: <owner reason>" in the src). '
        f"Giving up a round needs no line: a round needs no line while its card is alive. A rework redirected to its parent needs no line; a wait goes in the src as HOLD:, never in abandoned.txt. {shown}"
    )


IDLE_OK_MAX_S = 2 * 3600


def idle_ok_until(wid):
    path = os.path.join(ROOT, "state/main/idle-ok.txt")
    try:
        cap = os.stat(path).st_mtime + IDLE_OK_MAX_S
        lines = open(path).read().splitlines()
    except OSError:
        return 0
    best = 0
    for l in lines:
        tok = l.split()
        if len(tok) < 2 or tok[0] != wid:
            continue
        try:
            u = (
                float(tok[-1])
                if tok[-1].replace(".", "", 1).isdigit()
                else time.mktime(time.strptime(tok[-1], "%Y-%m-%dT%H:%M"))
            )
        except (ValueError, OverflowError):
            continue
        best = max(best, min(u, cap))
    return best


def idle5_block():
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli":
        return ""
    r = subprocess.run(
        [str(HERE.parent / "main-ops/board"), "--idle5"],
        capture_output=True,
        text=True,
        timeout=60,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ, MDAAI_ROOT=ROOT),
    )
    rows = [l.split() for l in r.stdout.splitlines() if l.startswith("IDLE5 ")]
    try:
        dec = {
            l.split()[0] for l in open(os.path.join(ROOT, "state/main/abandoned.txt")) if l.strip()
        }
    except OSError:
        dec = set()
    now = time.time()
    rows = [x for x in rows if len(x) >= 3 and x[1] not in dec and idle_ok_until(x[1]) <= now]

    def extlane_young(x):
        try:
            extlane = "extlane-worker" in open(
                os.path.join(ROOT, "state/workers", x[1] + ".run.sh")
            ).read() or os.path.exists(os.path.join(ROOT, "state/workers", x[1] + ".slot"))
            return extlane and float(x[2].rstrip("m")) < 25
        except (OSError, ValueError):
            return False

    rows = [x for x in rows if not extlane_young(x)]
    if not rows:
        return ""
    return (
        "IDLE5: "
        + " | ".join(f"{x[1]} idle {x[2]}m" for x in rows[:15])
        + " (rule: a worker idle over 5 min needs a decision). "
        'Decide each before ending the turn: relaunch / SendMessage / take over, or add "<ID> <reason> <until>" to '
        'state/main/idle-ok.txt (still fine, max 2 h; until = YYYY-MM-DDTHH:MM) / "<ID> <decision>" to state/main/abandoned.txt (gives the card up).'
    )


CAP_SEEN = os.path.join(ROOT, "state/main/capgate-seen")


def mac_reach_down():
    path = os.environ.get("MAC_REACH_FILE") or os.path.join(ROOT, "state/out/mac-reach")
    try:
        return open(path).readline().split("\t")[1] == "down"
    except (OSError, IndexError):
        return False


def capgate_block():
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli":
        return ""
    try:
        mode = [
            l.split("=", 1)[1].strip().split()[0]
            for l in open(os.path.join(ROOT, "state/rules/MODE"))
            if l.startswith("MODE=")
        ][0]
    except (OSError, IndexError):
        return ""
    if mode not in ("URGENT", "CRUNCH"):
        return ""
    fake = os.environ.get("CAPGATE_BOARD")
    if fake:
        out = open(fake).read()
    else:
        out = subprocess.run(
            [str(HERE.parent / "main-ops/board"), "--idle5", "--cap"],
            capture_output=True,
            text=True,
            timeout=90,
            stdin=subprocess.DEVNULL,
            env=dict(os.environ, MDAAI_ROOT=ROOT),
        ).stdout
    idle = []
    for l in out.splitlines():
        x = l.split()
        if len(x) >= 3 and x[0] == "CAPIDLE" and "/" in x[2]:
            run = int(x[2].split("/")[0])
            pass
        elif x and x[0] == "HOSTIDLE" and not mac_reach_down():
            idle.append("mac idle")
    if not idle:
        return ""
    now = time.time()
    try:
        ok = []
        for l in open(os.path.join(ROOT, "state/main/capidle-ok")):
            p = l.split()
            if len(p) >= 3:
                t = (
                    time.mktime(time.strptime(time.strftime("%Y-%m-%d ") + p[0], "%Y-%m-%d %H:%M"))
                    if ":" in p[0] and "-" not in p[0]
                    else float(p[0])
                    if p[0].replace(".", "").isdigit()
                    else 0
                )
                if now - t < 900:
                    ok.append(p[1])
        if ok and all(i.split()[0] in ok or (i.startswith("mac") and "mac" in ok) for i in idle):
            return ""
    except (OSError, ValueError):
        pass
    try:
        if now - os.path.getmtime(CAP_SEEN) < 180:
            return ""
    except OSError:
        pass
    open(CAP_SEEN, "w").write(str(now))
    ready = []
    try:
        r = subprocess.run(
            [str(HERE.parent / "main-ops/card-ledger"), "--waiting"],
            capture_output=True,
            text=True,
            timeout=60,
            stdin=subprocess.DEVNULL,
            env=dict(os.environ, MDAAI_ROOT=ROOT),
        )
        ready = [l.strip()[:90] for l in r.stdout.splitlines() if l.strip()][:3]
    except (OSError, subprocess.SubprocessError):
        pass
    if len(ready) < 3:
        try:
            q = [
                l.strip()[:90]
                for l in open(os.path.join(ROOT, "state/main/QUEUE.md"))
                if l.startswith("- ")
            ]
            ready += q[: 3 - len(ready)]
        except OSError:
            pass
    return (
        "CAPGATE (idle while ready work waits): "
        + ", ".join(idle)
        + f" under cap in {mode}. Oldest ready: "
        + (" || ".join(ready) or "none listed (check board/QUEUE)")
        + '. Launch/feed now, or add "<HH:MM> <lane> <reason>" to '
        "state/main/capidle-ok (valid 15 min)."
    )


def promise_block():
    if os.environ.get("CLAUDE_CODE_ENTRYPOINT") != "cli":
        return ""
    r = subprocess.run(
        [str(HERE.parent / "main-ops/promise-due"), "--gate"],
        capture_output=True,
        text=True,
        timeout=30,
        stdin=subprocess.DEVNULL,
        env=dict(os.environ, MDAAI_ROOT=ROOT),
    )
    if r.returncode != 1:
        return ""
    seen_path = os.path.join(ROOT, "state/cards/promise-seen.json")
    try:
        at = json.load(open(seen_path)).get("at", 0)
    except (OSError, ValueError):
        at = 0
    if time.time() - at < 3600:
        return ""
    os.makedirs(os.path.dirname(seen_path), exist_ok=True)
    json.dump({"at": time.time()}, open(seen_path, "w"))
    return r.stderr.strip()


def ask_orders():
    p = subprocess.Popen(
        [str(HERE.parent / "main-ops/orders"), "unsorted"],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=dict(os.environ, MDAAI_ROOT=ROOT),
        start_new_session=True,
    )
    try:
        out, err = p.communicate(timeout=ORDERS_MAX_S)
    except subprocess.TimeoutExpired:
        os.killpg(p.pid, signal.SIGKILL)
        return [], f"no answer in {ORDERS_MAX_S} s"
    lines = [l for l in out.decode("utf-8", "replace").split("\n") if l]
    said = " ".join(err.decode("utf-8", "replace").split())[:160]
    if p.returncode not in (0, 1, 3) or any(not UNSORTED.fullmatch(l) for l in lines):
        return [], f"rc={p.returncode}, unreadable answer: {said or lines[:1]}"
    if p.returncode != 3:
        fits = bool(lines) == (p.returncode == 1)
        return (lines, "") if fits else ([], f"rc={p.returncode} with {len(lines)} lines")
    return [] if any(w in said for w in NO_ANSWER) else lines, said or "rc=3"


def orders_fault(fault):
    seen_path = os.path.join(ROOT, "state/cards/orders-fault.json")
    try:
        seen = json.load(open(seen_path))
        if seen["fault"] == fault and 0 <= time.time() - seen["at"] < REPEAT_S:
            return
    except (OSError, ValueError, KeyError, TypeError):
        pass
    d = os.path.join(ROOT, "state/inbox")
    os.makedirs(d, exist_ok=True)
    stamp = datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC")).strftime("%Y-%m-%d %H:%M:%S")
    with open(os.path.join(d, ".bg.lock"), "a") as lock:
        for _ in range(10):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                time.sleep(0.1)
        with open(os.path.join(d, "inbox.tsv"), "a") as f:
            f.write(
                f"{stamp}\tgate\tbell-guard\tDIDNT\tALARM\torders unsorted failed, turn not checked: {fault}\t"
                "docs/ORDERS-REGISTER.md\n"
            )
    os.makedirs(os.path.dirname(seen_path), exist_ok=True)
    with open(seen_path, "w") as f:
        json.dump({"fault": fault, "at": time.time()}, f)


def tell_fault(fault):
    pid = os.fork()
    if not pid:
        try:
            os.setsid()
            null = os.open(os.devnull, os.O_RDWR)
            for fd in (0, 1, 2):
                os.dup2(null, fd)
            orders_fault(fault)
        finally:
            os._exit(0)
    end = time.monotonic() + WRITE_MAX_S
    while time.monotonic() < end and not os.waitpid(pid, os.WNOHANG)[0]:
        time.sleep(0.01)


def orders_block():
    try:
        try:
            lines, fault = ask_orders()
        except Exception as e:
            lines, fault = [], f"{type(e).__name__}: {e}"[:160]
        if lines:
            return (
                f"ORDERSGATE: {len(lines)} message(s) of the owner not sorted. Split each into its demands now "
                '(nothing to do in it: ... s <key> none "<reason>"):\n'
                + "\n".join(lines[:10])
                + (
                    f"\n... +{len(lines) - 10}: bin/main-ops/orders unsorted"
                    if len(lines) > 10
                    else ""
                )
                + (f"\nAlso to repair: {fault}" if fault else "")
            )
        if fault:
            tell_fault(fault)
    except Exception:
        pass
    return ""


def other_blocks():
    if not bell_alive():
        return (
            "BELL-GUARD: the bell is dead. Start it before ending the turn: Bash run_in_background "
            "`bin/main-ops/inbox-wait --every 300 --max-lines 20`"
        )
    if os.environ.get("BELL_GUARD_ONLY") == "capgate":
        return capgate_block()
    return idle5_block() or card_block() or promise_block() or capgate_block()


try:
    p = json.load(sys.stdin)
    sid = open(os.path.join(ROOT, "state/main/session-id")).read().strip()
    if p.get("session_id") != sid or os.path.exists(os.path.join(ROOT, "state/main/gates-off")):
        sys.exit(0)
    held = "" if os.environ.get("BELL_GUARD_ONLY") == "capgate" else orders_block()
    try:
        other = "" if p.get("stop_hook_active") else other_blocks()
    except Exception:
        other = ""
    if held or other:
        print("\n".join(t for t in (held, other) if t), file=sys.stderr)
        sys.exit(2)
except SystemExit:
    raise
except Exception:
    sys.exit(0)
