#!/bin/bash
# test-poolcut.sh
set -u
HERE=$(cd "$(dirname "$0")/.." && pwd)
python3 -B - "$HERE" <<'PY'
import sys

sys.path.insert(0, sys.argv[1])
from autoland_batch import only_time_limits

E = "\x1b"
HEAD = f"""=== BEGIN 12:00:00 Test web shard
 {E}[32m✓{E}[39m src/example.test.ts {E}[2m({E}[22m{E}[2m1 test{E}[22m{E}[2m){E}[22m
     {E}[32m✓{E}[39m renders the main view without errors 120ms
     {E}[32m✓{E}[39m handles a network error cleanly 140ms
"""


def title(t):
    return f"{E}[31m⎯⎯⎯⎯⎯⎯{E}[39m{E}[1m{E}[41m {t} {E}[49m{E}[22m{E}[31m⎯⎯⎯⎯⎯⎯{E}[39m\n"


def err(name, msg, caused=""):
    return f"{E}[31m{E}[1m{caused}{name}{E}[22m: {msg}{E}[39m\n{E}[90m {E}[2m❯{E}[22m listOnTimeout node:internal/timers:685:17\n"


WRAP = "[vitest-pool]: Failed to start forks worker for test files /w/apps/web/src/app.test.tsx."
WAIT = "[vitest-pool-runner]: Timeout waiting for worker to respond"
POOL = title("Unhandled Error") + err("Error", WRAP) + "\n" + err("Error", WAIT, "Caused by: ")
STARTING = title("Unhandled Error") + err("Error", "[vitest-pool]: Timeout starting forks runner.")
END = f"{E}[31m⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯⎯{E}[39m\n"


def log(blocks, errors=None, files="10 passed", tests="50 passed", before="", after=""):
    n = len(blocks) if errors is None else errors
    return (
        HEAD + before + title("Unhandled Errors")
        + f"Vitest caught {n} unhandled error during the test run.\n\n"
        + "\n".join(blocks) + "\n" + END + "\n"
        + f"{E}[2m Test Files {E}[22m {E}[1m{E}[32m{files}{E}[39m{E}[22m (10)\n"
        + f"{E}[2m      Tests {E}[22m {E}[1m{E}[32m{tests}{E}[39m{E}[22m (50)\n"
        + f"{E}[2m     Errors {E}[22m {E}[1m{E}[31m{n} error{'s' if n > 1 else ''}{E}[39m{E}[22m\n"
        + 'error: script "ci:test:web" exited with code 1\n=== END rc=1 60s Test web shard\n' + after
    )


FAILED = (
    title("Failed Tests 1")
    + " FAIL  src/a.test.ts > adds\nAssertionError: expected 1 to be 2\n" + END
)
SLOW = title("Failed Tests 1") + " FAIL  src/a.test.ts > adds\nError: Test timed out in 5000ms.\n" + END
OTHER = title("Unhandled Error") + err("TypeError", "x is not a function")
REJECT = title("Unhandled Rejection") + err("Error", "boom")
CRASH = title("Unhandled Error") + err("Error", WRAP) + "\n" + err("Error", "Worker exited unexpectedly", "Caused by: ")

CASES = [
    ("pool timeout alone", True, log([POOL])),
    ("'Timeout starting runner' alone", True, log([STARTING])),
    ("two pool timeouts", True, log([POOL, STARTING])),
    ("pool timeout + failed test", False,
     log([POOL], files="1 failed | 9 passed", tests="1 failed | 49 passed", before=FAILED)),
    ("pool timeout + failed test without its report block", False, log([POOL], tests="1 failed | 49 passed")),
    ("pool timeout + failed test file", False, log([POOL], files="1 failed | 9 passed")),
    ("pool timeout + another unhandled error", False, log([POOL, OTHER])),
    ("pool timeout + unhandled rejection", False, log([POOL, REJECT])),
    ("pool timeout + an error that is not shown", False, log([POOL], errors=2)),
    ("worker failed to start for another reason", False, log([CRASH])),
    ("pool timeout + a test time limit (a failed test)", False,
     log([POOL], tests="1 failed | 49 passed", before=SLOW)),
    ("pool timeout + another failed step", False,
     log([POOL], after="=== BEGIN 12:01:00 Lint\n✖ 3 problems\n=== END rc=1 9s Lint\n")),
    ("pool timeout + compile error", False, log([POOL], after="src/a.ts: error TS2322: no\n")),
    ("pool timeout killed by signal", False, log([POOL]).replace("END rc=1 ", "END rc=137 ")),
    ("pool text without a vitest report", False, f"Error: {WAIT}\n"),
    ("known: test timeout", True, " FAIL  a.test.ts > x\nError: Test timed out in 5000ms.\n      Tests  1 failed (1)\n"),
    ("known: ETIMEDOUT", True, "spawnSync bun ETIMEDOUT\n"),
    ("known: assertion beside a limit", False, "spawnSync bun ETIMEDOUT\nAssertionError: no\n"),
]
bad = 0
for name, want, text in CASES:
    got = only_time_limits(text)
    bad += got is not want
    print(f"{'PASS' if got is want else 'FAIL'} {name}: cut off = {got}")
print(f"test-poolcut: {len(CASES) - bad}/{len(CASES)}")
sys.exit(bool(bad))
PY
