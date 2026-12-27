#!/usr/bin/env bash
# test-worker-token-stop.sh
set -u
here=$(cd "$(dirname "$0")" && pwd)
T=$(mktemp -d "${TMPDIR:-/tmp}/tokstop.XXXXXX")
trap 'rm -rf "$T"' EXIT
export PYTHONDONTWRITEBYTECODE=1 HERE="$here" T
python3 - <<'PY'
import importlib.machinery, importlib.util, json, os, subprocess, sys
from pathlib import Path

HERE, T = Path(os.environ["HERE"]), Path(os.environ["T"])
MSGS = [tuple(map(int, l.split())) for l in """
0 2 16 24968 14112 421
0 2 16 3839 39080 582
0 2 8 19388 42919 659
0 2 7 6630 62307 1251
0 2 16 2300 68937 323
0 2 8 11401 71237 2993
0 2 43 3995 82638 868
0 1 8 7468 86633 1504
0 2 6 1701 94101 903
0 2 6 5468 95802 698
0 1 6 4316 101270 798
0 2 51 1832 105586 125
0 1 8 5082 107418 1305
0 1 8 7095 112500 3151
0 1 8 14902 119595 1354
0 2 4 2631 134497 2550
0 2 7 4820 137128 727
0 2 3 1584 141948 948
0 2 8 2530 143532 537
0 2 16 613 146062 244
0 2 4 675 146675 392
0 2 6 1918 147350 1331
0 2 9 1650 149268 436
0 2 65 1317 150918 274
0 2 6 1889 152235 2912
1 2 21 23302 0 139
1 2 21 23302 0 142
1 2 17 13970 9332 166
1 2 17 4273 23302 87
1 2 17 13970 9332 142
1 2 8 4267 23302 435
1 2 3 4373 23302 303
1 2 2 4267 23302 303
1 2 17 441 27675 593
1 2 17 405 27569 171
1 2 4 1644 27575 1063
1 2 2 3731 27569 902
1 2 3 3439 27974 153
1 2 3 11220 28116 435
1 1 2 23240 31413 1358
1 1 3 31423 39336 2220
1 2 2 1400 54653 398
1 2 17 3084 70759 1022
1 2 4 1065 56053 365
1 1 3 98413 31300 4739
1 1 2 150919 29219 4440
1 2 2 759 57118 1089
1 2 2 18776 73843 834
1 2 17 1353 92619 4322
1 2 3 17709 57877 700
1 2 17 1075 75586 3355
1 1 3 84417 180138 6778
1 1 2 101308 129713 7100
1 1 2 7454 231021 632
1 2 2 79097 93972 9762
1 2 2 58894 76661 6692
1 1 3 91848 135555 4070
1 2 2 4084 227403 3718
1 1 2 3849 231487 734
1 2 4 156678 173069 9200
1 2 17 860 235336 381
0 2 62 7141 154124 603
0 1 8 11650 161265 1184
0 2 8 9802 172915 1504
0 1 8 12046 182717 4119
0 1 8 9859 194763 3933
0 2 8 4692 204622 580
0 2 6 2012 209314 1438
0 1 8 2971 211326 1645
0 2 6 5238 214297 1762
0 1 8 2360 219535 1426
0 2 53 1973 221895 1784
1 2 17 23261 0 109
1 2 17 13929 9332 106
1 2 17 4349 23261 702
1 2 17 4349 23261 97
1 2 17 14093 9332 105
1 2 2 4317 23425 366
1 1 5 10080 27610 2154
1 1 5 19538 37690 3508
1 1 5 75044 27610 5308
1 1 3 31530 27742 4297
1 1 6 4918 59272 183
1 1 9 5466 102654 343
1 1 2 44982 57228 3325
0 2 16 2823 223868 315
0 1 5 3308 226691 403
0 1 2 1616 229999 699
0 1 8 1974 231615 644
0 2 8 2258 233589 242
0 2 51 636 235847 259
0 1 2 646 236483 1637
0 2 8 3153 237129 735
0 2 4 1362 240282 1474
0 2 7 2862 241644 624
0 1 8 1749 244506 1241
0 2 83 2656 246255 241
0 1 4 11824 248911 1536
1 2 838 393 236196 838
1 1 864 6910 264555 864
1 2 12 364 108120 12
1 1 926 9342 329747 926
1 2 20 3330 102210 20
1 2 658 655 238475 658
1 2 166 197 64190 166
""".split("\n") if l]
SEQ = [int(x) for x in """
0 0 1 1 1 2 2 2 2 2 3 3 3 3 4 4 4 5 5 5 5 5 6 6 6 6 6 7 7 8 8 8 8 9 9 9 9 10 10 10 11 11 12 12 12 12 12 13 13
13 13 13 13 13 14 14 15 15 16 16 17 17 17 18 18 19 20 20 21 21 22 22 23 23 24 24 24 24 24 24 25 26 27 28 29 30
30 31 32 33 33 33 33 33 33 33 34 34 35 35 36 36 35 35 36 35 36 35 35 36 36 37 38 39 40 41 42 42 42 42 43 42 42
42 42 42 44 42 42 42 44 45 44 45 44 45 45 44 44 46 46 46 46 46 46 46 46 46 46 46 46 47 48 48 48 48 48 48 49 48
48 48 48 48 48 48 48 50 50 48 48 50 48 50 48 50 50 48 48 50 48 50 48 50 50 48 50 51 48 48 50 48 50 50 48 52 48
50 48 50 48 50 50 48 48 50 48 50 48 50 50 48 48 50 50 50 50 50 50 53 54 54 54 54 54 54 54 54 54 54 55 55 54 55
54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54
55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55 54 55
55 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 54 56 57 58 59 60 61 61 61 61 61 62 62 62 62 63
63 63 63 64 64 64 64 65 65 66 66 67 67 67 67 68 68 68 69 69 70 70 71 71 71 71 71 72 73 74 74 74 75 76 74 74 74
77 77 77 78 78 78 78 78 78 78 78 78 78 78 78 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79 79
79 79 79 80 81 82 83 84 85 85 86 86 87 87 88 88 89 89 90 90 91 91 92 92 93 93 93 94 94 95 95 96 96 97 97 97 97
""".split()]
SID, WID = "aaaaaaaa-0000-4000-8000-000000000001", "W9999-CARD943310-R2"
ok = bad = 0


def chk(name, cond, got=""):
    global ok, bad
    ok, bad = ok + bool(cond), bad + (not cond)
    print(("ok   " if cond else "FAIL ") + name + ("" if cond else f"  [{got}]"))


def rec(i, tag, final):
    sub, inp, out, cw, cr, fout = MSGS[i]
    return {"type": "assistant", "session_id": SID, "parent_tool_use_id": "toolu_sub" if sub else None,
            "message": {"id": f"{tag}{i}", "model": "claude-sonnet-5-6" if sub else "claude-opus-5-6", "content": [],
                        "usage": {"input_tokens": inp, "output_tokens": fout if final else out,
                                  "cache_creation_input_tokens": cw, "cache_read_input_tokens": cr}}}


def root_with(name, rounds):
    root, cfg = T / name, T / f"{name}-claude"
    for d in ("state/workers", "state/rules", "state/inbox", "state/out"):
        (root / d).mkdir(parents=True)
    import re

    limits = (HERE.parents[1] / "state/rules/WORKER-LIMITS").read_text()
    (root / "state/rules/WORKER-LIMITS").write_text(re.sub(r"TOKENS=\d+", "TOKENS=3000000", limits))
    proj = cfg / "projects/-opt-mdaai-work-worktrees-X"
    (proj / SID / "subagents").mkdir(parents=True)
    init = {"type": "system", "subtype": "init", "session_id": SID, "model": "claude-opus-5-6"}
    stream, main, sub = [init], [], []
    for r in range(rounds):
        stream += [rec(i, f"m{r}_", False) for i in SEQ]
        for i in range(len(MSGS)):
            (sub if MSGS[i][0] else main).append(rec(i, f"m{r}_", True))
    jl = lambda xs: "".join(json.dumps(x) + "\n" for x in xs)
    (root / f"state/workers/{WID}.events.jsonl").write_text(jl(stream))
    (proj / f"{SID}.jsonl").write_text(jl(main))
    (proj / SID / "subagents/agent-a1.jsonl").write_text(jl(sub))
    import time
    (T / f"{name}.units").write_text(f"{WID}\t{time.time() - 600}\n")
    env = dict(os.environ, MDAAI_ROOT=str(root), CLAUDE_CONFIG_DIR=str(cfg), BOARD_UNITS=str(T / f"{name}.units"))
    return root, env


def board(env, *a):
    return subprocess.run([sys.executable, str(HERE / "board"), *a], env=env, capture_output=True, text=True,
                          timeout=60)


def weighted(env):
    r = board(env, "--json")
    try:
        w = json.loads(r.stdout)["workers"][0]
        return w
    except (ValueError, KeyError, IndexError):
        sys.exit(f"FAIL board --json: {r.stderr[-800:]}")


BILLED = int(sum(m[1] + m[5] + m[3] + 0.1 * m[4] for m in MSGS))
sys.path.insert(0, str(HERE))
import worker_telemetry as wt

print("# replay of W9999-CARD943310-R2, billed", BILLED)
root, env = root_with("replay", 1)
os.environ["CLAUDE_CONFIG_DIR"] = env["CLAUDE_CONFIG_DIR"]
agg = wt.Telemetry(root, WID).load()
chk("replay counts each billed message once, with its real output", wt.weighted(agg) == BILLED, f"{wt.weighted(agg)} != {BILLED}")
agg = wt.Telemetry(root, WID).load()
chk("a second read from the cache gives the same count", wt.weighted(agg) == BILLED, wt.weighted(agg))
cache = root / f"state/workers/.tele/{WID}.json"
old = json.loads(cache.read_text())
old.pop("v", None)
old["cr"] += 90_000_000
cache.write_text(json.dumps(old))
agg = wt.Telemetry(root, WID).load()
chk("a cache written by the old count is read again from the start", wt.weighted(agg) == BILLED, wt.weighted(agg))
out = board(env, "--enforce", "--dry-run").stdout
chk("under 3M billed: no stop", f"WOULD-STOP {WID}" not in out, out[:300])

root, env = root_with("goeson", 2)
os.environ["CLAUDE_CONFIG_DIR"] = env["CLAUDE_CONFIG_DIR"]
full = (root / f"state/workers/{WID}.events.jsonl").read_text().splitlines(True)
tx = {p: p.read_text().splitlines(True) for p in Path(env["CLAUDE_CONFIG_DIR"]).rglob("*.jsonl")}
stopped_at = None
for step in range(1, 41):
    (root / f"state/workers/{WID}.events.jsonl").write_text("".join(full[: len(full) * step // 40]))
    for p, lines in tx.items():
        p.write_text("".join(lines[: len(lines) * step // 40]))
    row = weighted(env)
    if row["status"] == "STOP" and row["why"] == "LIMIT":
        stopped_at = wt.weighted(wt.Telemetry(root, WID).load())
        break
chk("a worker that goes on is stopped past 3M and before 3.6M", stopped_at and 3_000_000 <= stopped_at < 3_600_000, stopped_at)

print("# silent enforce pass")
import time

ld = importlib.machinery.SourceFileLoader("watchdog", str(HERE / "watchdog"))
wd = importlib.util.module_from_spec(importlib.util.spec_from_loader("watchdog", ld))
sys.modules["watchdog"] = wd
ld.exec_module(wd)
root, env = root_with("silent", 1)
os.environ.update({k: env[k] for k in ("CLAUDE_CONFIG_DIR", "BOARD_UNITS", "MDAAI_ROOT")})
stamp, inbox = root / "state/out/enforce-pass.last", root / "state/inbox/inbox.tsv"
loud = lambda: [l for l in (inbox.read_text().splitlines() if inbox.exists() else []) if "ENFORCE-SILENT" in l]


def aged(sec):
    stamp.write_text("x\n")
    os.utime(stamp, (time.time() - sec,) * 2)


aged(120)
wd.enforce_silent(root, time.time())
chk("pass 2 min old: no line", not loud(), loud())
aged(600)
wd.enforce_silent(root, time.time())
wd.enforce_silent(root, time.time())
chk("pass 10 min old with a worker running: one loud line, not repeated", len(loud()) == 1 and "10min" in loud()[0], loud())
(T / "silent.units").write_text("")
inbox.write_text("")
aged(900)
wd.enforce_silent(root, time.time())
chk("no worker running: no line", not loud(), loud())
(T / "silent.units").write_text(f"{WID}\t{time.time() - 600}\n")
stamp.unlink()
wd.enforce_silent(root, time.time())
chk("no record yet: the clock starts now, no line", stamp.exists() and not loud(), loud())
aged(600)
board(env, "--enforce", "--no-inbox")
chk("a finished enforce pass renews the record", time.time() - stamp.stat().st_mtime < 60)

order = []
wd.worker_limit_findings = lambda r, n: order.append("enforce") or []


class Dead:
    def scan(self, memory):
        order.append("scan")
        raise SystemExit("killed")


w = wd.Watchdog(root, root, None, time.time())
w.scan = Dead().scan
try:
    w.evaluate(False, False)
except SystemExit:
    pass
chk("the enforce pass runs before the slow scan", order[:2] == ["enforce", "scan"], order)
print(f"RESULT {ok} ok, {bad} failed")
sys.exit(1 if bad else 0)
PY
