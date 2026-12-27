# ci_infra.py: tells a broken test machine apart from broken code and remembers trees that passed.
# Used by ci-local and ci-repo while they run checks.
# Without it, a lost connection looks like a code fault, or the same code is tested again.
import json
import os
import re
import statistics
import subprocess

INFRA_PATTERNS = [
    r"rc=-9\b",
    r"rc=137\b",
    r"rc=75\b",
    r"rc=255\b",
    r"\bKilled\b",
    r"Out of memory",
    r"oom-kill",
    r"signal 9",
    r"runner (?:has )?lost",
    r"lost communication",
    r"stdin EOF",
    r"ssh: connect",
    r"Connection (?:reset|closed|timed out)",
    r"ECONNRESET",
    r"ETIMEDOUT",
    r"EAI_AGAIN",
    r"Could not resolve host",
    r"TLS handshake timeout",
    r"Temporary failure in name resolution",
    r"ci-local error",
    r"No space left on device",
    r"Cannot connect to the Docker daemon",
]
_INFRA = re.compile("|".join(INFRA_PATTERNS), re.I)
_END = re.compile(r"=== END rc=(-?\d+) \d+s (.*)")


def is_infra_text(text):
    return bool(text and _INFRA.search(text))


def failed_is_infra(item, run_log_text=""):
    if is_infra_text(item.get("failed_step") or ""):
        return True
    step = (item.get("failed_step") or "").strip()
    for m in _END.finditer(run_log_text or ""):
        if int(m.group(1)) in (-9, 137, 75, 255) and (
            not step or m.group(2).strip() in step or step in m.group(2)
        ):
            return True
    return False


def all_infra(failed_items, run_log_text=""):
    return bool(failed_items) and all(failed_is_infra(x, run_log_text) for x in failed_items)


def is_green_result(results, expected):
    if expected <= 0 or not results or len(results) != expected:
        return False
    if all(x.get("status") == "skipped" for x in results):
        return False
    return all(
        x.get("status") == "pass"
        or (x.get("status") == "kept" and x.get("key"))
        or x.get("gating") is False
        for x in results
    )


_ANSI = re.compile(r"(?:\x1b|\\u001b)\[[0-9;]*[A-Za-z]")
_HARNESS_CUT = re.compile(
    r'^Compare run failed ".*?(?:\(ETIMEDOUT\)|The operation timed out\.|cut off after \d+ s, no test failed)'
)
_CUT_PLAIN = re.compile(r"cut off after \d+ s, no test failed")
_VT_OPEN = re.compile(r"^⎯+ Failed Tests (\d+) ⎯+$")
_VT_TIMEOUT = re.compile(r"^(?:TestTimeoutError|Error): Test timed out in \d+ms\b")
_OTHER_FAILURE = re.compile(
    r"AssertionError|assertion .*failed|assertion `|panicked at|error\[E\d+\]|error TS\d+|could not compile"
    r'|^\s*error(?!: (?:script )?"[^"]*" exited with code \d+)(?::|\[)'
    r"|\bFAIL(?:ED)?\b|\(fail\)|✗|✘|^\s*[1-9]\d* (?:fail|failed|errors?)\b|Unhandled (?:Errors?|Rejection)"
    r"|^\s*Errors\s+\d|^(?:::error|##\[error\])(?!.*timed out)"
)


def _vitest_cut(lines):
    rest, total, i = [], 0, 0
    while i < len(lines):
        m = _VT_OPEN.match(lines[i].strip())
        if not m:
            rest.append(lines[i])
            i += 1
            continue
        heads = pending = 0
        i += 1
        while i < len(lines) and not lines[i].lstrip().startswith("Test Files "):
            ln = lines[i].strip()
            if ln.startswith("FAIL "):
                heads += 1
                pending += 1
            elif pending and ln:
                if not _VT_TIMEOUT.match(ln):
                    return None
                pending = 0
            elif re.match(r"\w*Error\b", ln) and not _VT_TIMEOUT.match(ln):
                return None
            elif re.search(r"Failed Suites|Unhandled|AssertionError", ln):
                return None
            i += 1
        counts = []
        while i < len(lines) and len(counts) == 0 and not lines[i].startswith("==="):
            c = re.match(r"\s*Tests\s+(\d+) failed\b", lines[i])
            if c:
                counts.append(int(c.group(1)))
            elif re.match(r"\s*Errors\s+\d", lines[i]):
                return None
            elif not lines[i].lstrip().startswith("Test Files "):
                rest.append(lines[i])
            i += 1
        if pending or not heads or counts != [heads] or heads != int(m.group(1)):
            return None
        total += heads
    return rest, total


def only_cut_off(log_text):
    text = _ANSI.sub("", log_text or "")
    lines = []
    for ln in text.split("\n"):
        lines.extend(ln.split("\\n") if ln.startswith("Compare run failed ") else [ln])
    steps, seg = [], []
    for ln in lines:
        m = _END.match(ln)
        if ln.startswith("=== BEGIN "):
            seg = []
        elif m:
            if int(m.group(1)) != 0:
                steps.append((int(m.group(1)), seg))
            seg = []
        else:
            seg.append(ln)
    if not steps:
        return False
    for rc, body in steps:
        if not 0 < rc < 128:
            return False
        if not any(
            _HARNESS_CUT.match(x) or _CUT_PLAIN.search(x) or _VT_OPEN.match(x.strip()) for x in body
        ):
            return False
    if any(x.startswith("Compare run failed ") for x in lines):
        if not all(
            _HARNESS_CUT.match(x) for x in text.split("\n") if x.startswith("Compare run failed ")
        ):
            return False
    vt = _vitest_cut(lines)
    if vt is None:
        return False
    rest, timed_out = vt
    if sum(x.lstrip().startswith("×") for x in rest) > timed_out:
        return False
    return not any(_OTHER_FAILURE.search(x) for x in rest)


_JOB_LIMIT = re.compile(r"^##\[error\].*exceeded timeout-minutes", re.M)
_CG_RUN = re.compile(r"^\s*Running (?:unittests )?(\S+\.rs)(?: \(([^\s)]+)\)?)?$")
_CG_DOC = re.compile(r"^\s*Doc-tests (\S+)$")
_CG_OTHER = re.compile(
    r"^\s*(?:Running|Compiling|Finished|Executable) "
)
_CG_SLOW = re.compile(r"^test (.+?) has been running for over \d+ seconds")
_CG_DONE = re.compile(r"\btest (\S+)(?: - should panic)? \.\.\. (?:ok|FAILED|ignored)\b")
_VT_FILE = re.compile(
    r"^\s*[✓❯×✗↓]\s+(?:.*?\s)?(\S+\.(?:test|spec)\.\w+)\s+(\(\d+ tests?\b|\d+/\d+)"
)
_VT_SAYS = re.compile(r"^(?:stdout|stderr) \| (\S+\.(?:test|spec)\.\w+ > .+)$")
_VT_CASE = re.compile(r"^\s*[✓×✗↓]\s+(?:.*?\s)?(\S+\.(?:test|spec)\.\w+ > .+)$")
_BUN_FILE = re.compile(r"^(\S+[._](?:test|spec)\.\w+):$")
_ZIG_TEST = re.compile(r"^\d+/\d+ (\S*\b(?:decl)?test\..*?)\.\.\.(.*)$")
_ZIG_WORD = re.compile(r"(?:^|\s|\.\.\.)(?:OK|SKIP|FAIL(?: \(.*\))?)$")


def _cargo_name(src, binary):
    m = re.search(r"/build/([^/]+)/[0-9a-f]+/out/", binary or "")
    if m:
        return "%s/%s" % (m.group(1), src)
    m = re.search(r"(?:^|/)deps/([^/]+)-([0-9a-f]+)$", binary or "")
    if not m:
        return src
    return "%s/%s" % (m.group(1), src) if src.startswith("src/") else "%s#%s" % (src, m.group(2))


def _open_tests(lines):
    runner, open_, slow = None, {}, {}

    def begin(name):
        nonlocal runner
        if runner != name:
            open_.clear()
            slow.clear()
        runner = name

    for ln in lines:
        m = _CG_RUN.match(ln) or _CG_DOC.match(ln)
        if m or _CG_OTHER.match(ln):
            begin("cargo")
            open_.clear()
            slow.clear()
            if m:
                name = "Doc-tests " + m[1] if m.re is _CG_DOC else _cargo_name(m[1], m[2])
                open_[name] = 1
            continue
        m = _CG_SLOW.match(ln)
        if m:
            begin("cargo")
            slow[m[1]] = 1
            continue
        if runner == "cargo":
            if ln.startswith("test result:"):
                open_.clear()
                slow.clear()
            for m in _CG_DONE.finditer(ln):
                slow.pop(m[1], None)
        if re.match(r"\s*RUN\s+v\d", ln):
            begin("vitest")
            open_.clear()
            continue
        m = _VT_FILE.match(ln)
        if m:
            begin("vitest")
            for k in [k for k in open_ if k == m[1] or k.startswith(m[1] + " > ")]:
                del open_[k]
            if not m[2].startswith("("):
                open_[m[1]] = 1
            continue
        m = _VT_SAYS.match(ln)
        if m:
            begin("vitest")
            open_[m[1]] = 1
            continue
        if runner == "vitest":
            m = _VT_CASE.match(ln)
            if m:
                for k in [k for k in open_ if (m[1] + " ").startswith(k + " ")]:
                    del open_[k]
            elif re.match(r"\s*Test Files\s", ln):
                open_.clear()
        m = _BUN_FILE.match(ln)
        if m:
            begin("bun")
            open_.clear()
            open_[m[1]] = 1
            continue
        if runner == "bun" and re.match(r"Ran \d+ tests? across ", ln):
            open_.clear()
        m = _ZIG_TEST.match(ln)
        if m:
            begin("zig")
            open_.clear()
            if not _ZIG_WORD.search("..." + m[2]):
                open_[m[1]] = 1
        elif runner == "zig" and (
            _ZIG_WORD.search(ln) or re.match(r"All \d+ tests passed|\d+ passed;", ln)
        ):
            open_.clear()
    if slow:
        where = next(iter(open_), None)
        return ["%s > %s" % (where, t) if where else t for t in slow]
    return list(open_)


def _harness_text(line):
    text = line[len("Compare run failed ") :]
    try:
        text = json.loads(text)
    except ValueError:
        text = text.strip().strip('"').replace("\\n", "\n")
    return re.sub(r"\A[^\n]*?(?:\(ETIMEDOUT\)|no test failed\)) - ", "", str(text))


def unfinished_tests(log_text):
    parts, seg = [], []
    for ln in (log_text or "").split("\n"):
        m = _END.match(ln)
        if m and int(m.group(1)) != 0:
            parts.append(seg)
        if m or ln.startswith("=== BEGIN "):
            seg = []
        elif not ln.startswith("##["):
            seg.append(ln)
    if any(x.strip() for x in seg):
        parts.append(seg)
    tests, tail = {}, []
    for body in parts:
        cut = [x for x in body if _HARNESS_CUT.match(_ANSI.sub("", x))]
        text = _harness_text(cut[-1]) if cut else "\n".join(body)
        lines = re.split(r"\r?\n|\r", _ANSI.sub("", text))
        for t in _open_tests(lines):
            tests[" ".join(t.split())] = 1
        tail = [x.strip()[:300] for x in lines if x.strip()][-5:] or tail
    return {"tests": list(tests), "last_lines": [] if tests else tail}


def is_time_cut(log_text):
    return only_cut_off(log_text) or bool(_JOB_LIMIT.search(log_text or ""))


def hung_tests(first_log, second_log):
    if not (only_cut_off(first_log) and only_cut_off(second_log)):
        return []
    again = set(unfinished_tests(second_log)["tests"])
    return [t for t in unfinished_tests(first_log)["tests"] if t in again]


def hang_line(test):
    return (
        "::error file=%s,title=RED HANG::AssertionError: RED HANG %s: not finished at two time limits"
        % (
            re.split(r"#| > ", test)[0],
            test,
        )
    )


def cut_off_plan(failed_items, job_of, log_of):
    cut, cancelled = set(), []
    for x in failed_items:
        label = x.get("job")
        if label not in job_of:
            return []
        if x.get("status") == "cancelled":
            cancelled.append(label)
        elif x.get("status") == "fail" and only_cut_off(log_of(x)):
            cut.add(label)
        else:
            return []
    jids = {job_of[x] for x in cut}
    if not cut or any(job_of[x] not in jids for x in cancelled):
        return []
    return sorted(cut) + sorted(cancelled)


_WHOLE_GREEN = re.compile(
    r"^\S+ \S+ \S+ \S+ (?:smoke|full|final) sha=([0-9a-f]{12,40}) GREEN (\d+)/(\2) (\d+\.\d)min (.*)$"
)
_REPEAT_RUNS, _REPEAT_MEDIAN_MIN = 10, 22.0


def _last_whole_green(state, repo, parts):
    path = os.path.join(state, "out", "ci-local", "summary.log")
    with open(path, errors="replace") as f:
        found = [m for m in map(_WHOLE_GREEN.match, f.read().splitlines()) if m]
    found = [
        m
        for m in reversed(found)
        if int(m[2]) >= parts and " reused=" not in m[5] and " kept " not in m[5]
    ]
    if not found:
        return []
    asked = subprocess.run(
        ["git", "-C", repo, "cat-file", "--batch-check"],
        input="".join(m[1] + "\n" for m in found),
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    ).stdout.splitlines()
    runs = [
        (float(m[4]), " timelimit_retry=" in m[5])
        for m, answer in zip(found, asked)
        if " commit " in answer
    ]
    return runs[:_REPEAT_RUNS]


def timelimit_repeat(state, repo, parts):
    try:
        runs = _last_whole_green(state, repo, parts)
    except (OSError, subprocess.SubprocessError):
        runs = []
    median = statistics.median(r[0] for r in runs) if len(runs) == _REPEAT_RUNS else None
    word = os.environ.get("CI_LOCAL_TIMELIMIT_REPEAT")
    if word in ("on", "off"):
        return word == "on", median
    off = median is not None and median <= _REPEAT_MEDIAN_MIN and not any(r[1] for r in runs)
    return not off, median


def tree_path(state, tree):
    return os.path.join(state, "ci-local", "tree", "%s.ok" % tree)


def read_tree_ok(state, tree):
    d = {}
    try:
        with open(tree_path(state, tree)) as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    d[k] = v
    except OSError:
        return None
    return d if d.get("result") == "green" and d.get("tree") == tree else None


def tree_covers(cached, mode, job_ids):
    if not cached:
        return False
    rank = {"smoke": 1, "full": 2}
    if rank.get(cached.get("mode"), 0) < rank.get(mode, 3):
        return False
    return set(job_ids) <= set(filter(None, cached.get("jobs", "").split(",")))


def write_tree_ok(state, tree, mode, job_ids, cid, where, minutes, ts, log):
    p = tree_path(state, tree)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w") as f:
        f.write(
            "result=green\ntree=%s\nmode=%s\njobs=%s\nfirst_id=%s\nwhere=%s\nminutes=%.1f\nts=%s\nlog=%s\n"
            % (tree, mode, ",".join(sorted(set(job_ids))), cid, where, minutes, ts, log)
        )
    os.replace(p + ".tmp", p)
