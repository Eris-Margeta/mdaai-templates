#!/usr/bin/env python3
# ci_local_core.py: runs a project's CI jobs on your own machines and records if the commit passed.
# Used by ci-local, and by the land step, which checks that record before merging.
# Without it, broken work is only found after it has been pushed.
import argparse
import copy
import datetime
import errno
import fcntl
import fnmatch
import hashlib
import itertools
import json
import os
import re
import shlex
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request

WORKFLOWS = (".github/workflows/ci.yml", ".github/workflows/stack.yml")
OPTIONAL_WORKFLOW_JOBS = {".github/workflows/android.yml": ("android-unit",)}
ROOT = "/opt/mdaai/work/ci-local"
CACHE = ROOT + "/_cache"
HOST_MAIN_ROOT = "/opt/mdaai/data/ci-local"
HOST_MAIN_CACHE = HOST_MAIN_ROOT + "/_cache"
HOST_B_DISK = "/opt/mdaai/cicache/android/ci-local"
HOST_B_ROOT = "/home/user/.ci-cache"
HOST_B_CACHE = HOST_B_ROOT + "/_cache"
ROOTS = (ROOT, HOST_MAIN_ROOT, HOST_B_ROOT)
MACHINES_MD = os.environ.get("PLACE_RULES") or os.path.join(
    os.path.dirname(os.path.realpath(__file__)), "..", "..", "state", "rules", "MACHINES.md"
)


def cache_rows():
    text = os.environ.get("CI_LOCAL_CACHE_ROWS", "").replace(";", "\n")
    beside = os.path.join(os.path.dirname(os.path.realpath(__file__)), "MACHINES.md")
    for path in () if text else (MACHINES_MD, beside):
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
            break
        except OSError:
            continue
    rows = [ln.split() for ln in text.splitlines() if ln.startswith("CACHE ")]
    return [
        (w[1], w[2], dict(x.split("=", 1) for x in w[3:] if "=" in x)) for w in rows if len(w) > 3
    ]


def cache_row(folder):
    rows = [r for r in cache_rows() if r[1] == folder]
    here = [r for r in rows if socket.gethostname().endswith(r[0])]
    return (here or rows or [("", "", {})])[0][2]


def cache_limit(folder, key, default):
    try:
        return float(cache_row(folder)[key])
    except (KeyError, ValueError):
        return default


RUN_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,40}-\d{4}T\d{6}$")
RUN_ID_TS = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]{0,40})-(\d{4}T\d{6})$")


FAIL_HINT_RES = [
    re.compile(x)
    for x in (r"test result: FAILED", r"panicked at", r"---- .* stdout ----", r"FAILED", r"error\[")
]


def fail_hint(path):
    try:
        sz = os.path.getsize(path)
        with open(path, "rb") as f:
            if sz > 20 * 2**20:
                f.seek(-20 * 2**20, 2)
            lines = f.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    for rx in FAIL_HINT_RES:
        for ln in lines:
            if rx.search(ln):
                return ln.strip()[:160]
    return ""


def valid_scratch(scratch):
    if not RUN_NAME.match(os.path.basename(scratch)):
        return False
    d = os.path.dirname(os.path.abspath(scratch))
    allowed = set(ROOTS) | {os.path.realpath(r) for r in ROOTS if os.path.exists(r)}
    return d in allowed or (os.path.exists(d) and os.path.realpath(d) in allowed)


BUN_CANDIDATES = ("/usr/local/bin/bun", "$HOME/.bun/bin/bun")
BUN_MISSING = "ci-local: bun.lock present but no bun binary at /usr/local/bin/bun or ~/.bun/bin/bun (install bun 1.4.5)"


def rt_pick(candidates=BUN_CANDIDATES):
    find = "BUN="
    for b in candidates:
        find += '; [ -z "$BUN" ] && [ -x "%s" ] && BUN="%s"' % (b, b)
    return (
        'if [ -f "$(git rev-parse --show-toplevel)/bun.lock" ]; then ' + find + "; "
        'if [ -z "$BUN" ]; then echo "%s" >&2; exit 127; fi; '
        % BUN_MISSING
        + 'JS="$BUN"; NODE_TEST="$BUN test --timeout 600000"; VITEST="node ./node_modules/vitest/vitest.mjs"; '
        'else JS=node; NODE_TEST="node --test"; VITEST="npx vitest"; fi\n'
    )


RT_PICK = rt_pick()
TRINITY_PLAN = (
    "T=spec/trinity/check.test.mjs\n"
    'if [ ! -f "$T" ]; then echo "trinity plan: skipped, this commit has no $T"; exit 0; fi\n'
    + RT_PICK
    + r"""NAME='every \.cfg, \.lean, \.bend and check script has a run, and nothing is left over$'
if [ "$JS" = node ]; then BY="--test-reporter=tap --test-name-pattern"; PASSED="^ *ok [0-9]+ - $NAME"
else BY=-t; PASSED='^ *1 pass$'; fi
rc=0; OUT=$($NODE_TEST $BY "$NAME" "./$T" 2>&1) || rc=$?
printf '%s\n' "$OUT"
[ "$rc" = 0 ] || { echo "trinity plan: red (rc $rc), see above: a model without a run, a table without a test, or no test of that name" >&2; exit "$rc"; }
grep -Eq "$PASSED" <<<"$OUT" || { echo "trinity plan: red, this test of $T did not run and pass: $NAME" >&2; exit 1; }
"""
)
SMOKE_SCANNERS = [
    (
        "Scanner: web route parity (scans backend deepLink:)",
        "cd apps/site && " + RT_PICK + "$VITEST run src/lib/route-parity.test.ts",
    ),
    (
        "Scanner: contract lint G5",
        RT_PICK + "$NODE_TEST ./contracts/g5.test.mjs && $JS contracts/g5.mjs",
    ),
    (
        "Scanner: generated witnesses current",
        "umask 022\nnode spec/build/generate.mjs --check\ngit diff --exit-code --quiet -- spec/build",
    ),
    ("Scanner: destructive e2e lint", RT_PICK + "$JS scripts/e2e_destructive_lint.mjs"),
    (
        "Scanner: spec ledger",
        RT_PICK + 'umask 022\n$JS spec/ledger/check.mjs --base "$CI_LOCAL_BASE"',
    ),
    ("Scanner: trinity plan", TRINITY_PLAN),
]
FULL_PATHS = (".github/", "apps/server/", "tools/compare/", "contracts/", "vendor/")
AREAS = {
    "check": ("",),
    "backend-tests": (
        "apps/api/",
        "packages/backend/",
        "packages/shared/",
        "packages/contract/",
        "db/",
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "turbo.json",
        "tsconfig",
    ),
    "web-tests": (
        "apps/site/",
        "packages/frontend/",
        "packages/shared/",
        "packages/contract/",
        "apps/admin/api/",
        "spec/vectors/",
        "spec/lean/",
        "package.json",
        "pnpm-lock.yaml",
        "pnpm-workspace.yaml",
        "turbo.json",
        "tsconfig",
    ),
    "rust-backend": (
        "apps/server/",
        "tools/compare/",
        "contracts/",
        "db/",
        "rust-toolchain",
    ),
    "stack": ("",),
    "generate": ("spec/", "contracts/", "vendor/"),
    "android-unit": ("apps/phone/android/", "spec/vectors/", "spec/lean/"),
}
NODE_DIST = "https://nodejs.org/dist"
PNPM_DEFAULT = "10.24.0"
SCCACHE = (
    "0.20.1",
    "https://github.com/mozilla/sccache/releases/download/v0.20.1/"
    "sccache-v0.20.1-x86_64-unknown-linux-musl.tar.gz",
)
PG_POOL = "https://apt.postgresql.org/pub/repos/apt/pool/main/p/postgresql-18/"
PG_DEBS = json.loads(os.environ.get("CI_LOCAL_PG_DEBS") or "{}")


def timeout_scale():
    try:
        v = float(os.environ.get("CI_LOCAL_TIMEOUT_SCALE", "3"))
    except ValueError:
        v = 3.0
    return v if v >= 1 else 1.0


BUN_INSTALL_RE = re.compile(
    r"(?<![\w./-])(\$\{?BUN\}?|\$\{?JS\}?|\"\$BUN\"|\"\$JS\"|bun)\s+install\b"
)
PW_LAUNCH = r"(?:bunx|pnpx|npx|bun\s+x|bun\s+run|bun|pnpm\s+(?:exec|dlx)|pnpm|yarn\s+(?:dlx|exec)|yarn|node)"
PW_LAUNCH_FLAGS = r"(?:\s+(?:(?:-p|--package)(?:=|\s+)\S+|-{1,2}[\w-]+(?:=\S+)?))*"
PW_VER = r"(?:@[\w.^~-]+)?"
PW_BIN = (
    r'(?:"[^"\n]*/playwright' + PW_VER + r'"'
    r"|'[^'\n]*/playwright" + PW_VER + r"'"
    r"|(?:[^\s\"';|&()<>]*/)?playwright" + PW_VER + r")"
)
PW_INSTALL_RE = re.compile(
    r"(?<![\w./-])((?:" + PW_LAUNCH + PW_LAUNCH_FLAGS + r"\s+)?" + PW_BIN + r")\s+install\b"
)
PW_AFTER_LAUNCHER_RE = re.compile(
    r"(?:^|[;&|(]|\b(?:then|do|else)\s)\s*(?:\w+=\S*\s+)*" + PW_LAUNCH + r"\s[^;&|()]*$"
)
STALL_RC = 125


class Unreproducible(Exception):
    pass


_TOK = re.compile(
    r"\s*(?:(?P<str>'(?:[^']|'')*')|(?P<num>-?\d+(?:\.\d+)?)|(?P<op>==|!=|<=|>=|&&|\|\||[()!,<>\[\]])"
    r"|(?P<id>[A-Za-z_][A-Za-z0-9_-]*(?:\.(?:[A-Za-z0-9_-]+|\*))*))"
)


def ensure_turbo_link(cache, temp, jid):
    target = os.path.join(cache, "turbo", jid)
    os.makedirs(target, exist_ok=True)
    tc = os.path.join(temp, "turbo-cache")
    if not os.path.lexists(tc):
        os.symlink(target, tc)
    return tc


def heal_turbo_dir(env):
    d = (env or {}).get("TURBO_CACHE_DIR")
    if d and os.path.islink(d):
        try:
            os.makedirs(os.path.realpath(d), exist_ok=True)
        except OSError:
            pass


def _tokens(s):
    pos, out = 0, []
    s = s.strip()
    while pos < len(s):
        m = _TOK.match(s, pos)
        if not m or m.end() == pos:
            raise Unreproducible("cannot parse expression %r at %d" % (s, pos))
        pos = m.end()
        k = m.lastgroup
        v = m.group(k)
        out.append((k, v[1:-1].replace("''", "'") if k == "str" else v))
    return out


def _num(v):
    if isinstance(v, bool):
        return 1.0 if v else 0.0
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    try:
        return float(v.strip()) if v.strip() else 0.0
    except (ValueError, AttributeError):
        return float("nan")


def _eq(a, b):
    if isinstance(a, str) and isinstance(b, str):
        return a.lower() == b.lower()
    if type(a) is type(b):
        return a == b
    return _num(a) == _num(b)


def truthy(v):
    return not (
        v is None
        or v is False
        or v == ""
        or (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 0)
    )


def to_str(v):
    if v is None:
        return ""
    if v is True:
        return "true"
    if v is False:
        return "false"
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    if isinstance(v, (dict, list)):
        return json.dumps(v)
    return str(v)


class Ctx(dict):

    def lookup(self, path):
        parts = path.split(".")
        if parts[0] == "secrets":
            raise Unreproducible("needs GitHub secret %s" % path)
        if parts[0] not in self:
            raise Unreproducible("unknown expression context %r" % parts[0])
        vals = [self[parts[0]]]
        star = False
        for p in parts[1:]:
            nxt = []
            for v in vals:
                if p == "*":
                    star = True
                    nxt.extend(
                        v.values() if isinstance(v, dict) else v if isinstance(v, list) else []
                    )
                elif isinstance(v, dict):
                    hit = [v[k] for k in v if k.lower() == p.lower()]
                    nxt.append(hit[0] if hit else None)
                else:
                    nxt.append(None)
            vals = nxt
        return vals if star else vals[0]


def evaluate(expr, ctx):
    toks = _tokens(expr)
    pos = [0]

    def peek():
        return toks[pos[0]] if pos[0] < len(toks) else (None, None)

    def take(v=None):
        t = peek()
        if v is not None and t[1] != v:
            raise Unreproducible("expected %r in %r" % (v, expr))
        pos[0] += 1
        return t

    def call(name, args):
        n = name.lower()
        if n == "always":
            return True
        if n == "success":
            return not ctx.get("_failed", False)
        if n == "failure":
            return bool(ctx.get("_failed", False))
        if n == "cancelled":
            return False
        if n == "contains":
            h, x = args
            if isinstance(h, list):
                return any(_eq(i, x) for i in h)
            return to_str(x).lower() in to_str(h).lower()
        if n == "startswith":
            return to_str(args[0]).lower().startswith(to_str(args[1]).lower())
        if n == "endswith":
            return to_str(args[0]).lower().endswith(to_str(args[1]).lower())
        if n == "fromjson":
            return json.loads(to_str(args[0]))
        if n == "tojson":
            return json.dumps(args[0])
        if n == "format":
            s = to_str(args[0])
            for i, a in enumerate(args[1:]):
                s = s.replace("{%d}" % i, to_str(a))
            return s
        if n == "join":
            sep = to_str(args[1]) if len(args) > 1 else ","
            return (
                sep.join(to_str(i) for i in args[0])
                if isinstance(args[0], list)
                else to_str(args[0])
            )
        raise Unreproducible("expression function %s() not supported" % name)

    def primary():
        k, v = take()
        if k == "str":
            return v
        if k == "num":
            return float(v)
        if v == "(":
            r = orx()
            take(")")
            return r
        if v == "!":
            return not truthy(primary())
        if k == "id":
            if v in ("true", "false"):
                return v == "true"
            if v == "null":
                return None
            if peek()[1] == "(":
                take("(")
                args = []
                if peek()[1] != ")":
                    args.append(orx())
                    while peek()[1] == ",":
                        take(",")
                        args.append(orx())
                take(")")
                return call(v, args)
            return ctx.lookup(v)
        raise Unreproducible("unexpected %r in %r" % (v, expr))

    def cmp():
        a = primary()
        while peek()[1] in ("==", "!=", "<", ">", "<=", ">="):
            op = take()[1]
            b = primary()
            if op == "==":
                a = _eq(a, b)
            elif op == "!=":
                a = not _eq(a, b)
            else:
                x, y = _num(a), _num(b)
                a = {"<": x < y, ">": x > y, "<=": x <= y, ">=": x >= y}[op]
        return a

    def andx():
        a = cmp()
        while peek()[1] == "&&":
            take()
            b = cmp()
            a = b if truthy(a) else a
        return a

    def orx():
        a = andx()
        while peek()[1] == "||":
            take()
            b = andx()
            a = a if truthy(a) else b
        return a

    r = orx()
    if pos[0] != len(toks):
        raise Unreproducible("trailing tokens in expression %r" % expr)
    return r


_INTERP = re.compile(r"\$\{\{(.*?)\}\}", re.S)


def interp(value, ctx):
    if isinstance(value, dict):
        return {k: interp(v, ctx) for k, v in value.items()}
    if isinstance(value, list):
        return [interp(v, ctx) for v in value]
    if not isinstance(value, str):
        return value
    m = _INTERP.fullmatch(value.strip())
    if m:
        return evaluate(m.group(1), ctx)
    return _INTERP.sub(lambda mm: to_str(evaluate(mm.group(1), ctx)), value)


def cond(expr, ctx, default="success()"):
    if expr is None or expr == "":
        expr = default
    if isinstance(expr, bool):
        return expr
    s = str(expr).strip()
    m = _INTERP.fullmatch(s)
    if m:
        s = m.group(1)
    if not re.search(r"\b(always|success|failure|cancelled)\s*\(", s):
        s = "success() && (%s)" % s
    return truthy(evaluate(s, ctx))


def load_yaml(path):
    import yaml

    with open(path) as f:
        d = yaml.safe_load(f)
    if isinstance(d, dict) and True in d:
        d["on"] = d.pop(True)
    return d


def expand_matrix(strategy):
    if not strategy or "matrix" not in strategy:
        return [None]
    m = strategy["matrix"]
    if isinstance(m, str):
        raise Unreproducible("dynamic matrix expression %r" % m)
    base_keys = [k for k in m if k not in ("include", "exclude")]
    for k in base_keys:
        if not isinstance(m[k], list):
            raise Unreproducible("matrix key %s is not a list" % k)
    combos = (
        [dict(zip(base_keys, vals)) for vals in itertools.product(*[m[k] for k in base_keys])]
        if base_keys
        else []
    )
    for ex in m.get("exclude") or []:
        combos = [c for c in combos if not all(_eq(c.get(k), v) for k, v in ex.items())]
    originals = [dict(c) for c in combos]
    for inc in m.get("include") or []:
        merged = False
        for c, orig in zip(combos, originals):
            if all(k not in orig or _eq(orig[k], v) for k, v in inc.items()):
                c.update(inc)
                merged = True
        if not merged:
            combos.append(dict(inc))
            originals.append(dict(inc))
    return combos or [None]


def report_only(job, matrix):
    v = job.get("continue-on-error")
    if v is None or isinstance(v, bool):
        return bool(v)
    ctx = Ctx(
        github={},
        matrix=matrix or {},
        env={},
        runner={},
        steps={},
        needs={},
        inputs={},
        strategy={},
        vars={},
    )
    return truthy(interp(v, ctx))


def gating_pass(x):
    return x["status"] == "pass" or is_kept(x) or x.get("gating") is False


def is_kept(x):
    return x.get("status") == "kept" and bool(x.get("key"))


def instance_label(job, matrix):
    if not matrix:
        return job
    return "%s (%s)" % (job, ", ".join(to_str(v) for v in matrix.values()))


def slug(s):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", s).strip("_")[:80]


NOOP_ACTIONS = ("actions/cache", "actions/upload-artifact")
BUILTINS = {
    "actions/checkout",
    "pnpm/action-setup",
    "actions/setup-node",
    "oven-sh/setup-bun",
    "actions/cache",
    "actions/setup-java",
    "mozilla-actions/sccache-action",
    "actions/upload-artifact",
}


def uses_name(u):
    n = u.split("@", 1)[0]
    return "actions/cache" if n in ("actions/cache/restore", "actions/cache/save") else n


def step_refs_matrix(step):
    return "matrix." in json.dumps(step)


GITHUB_ONLY_JOBS = {"tree-green", "record-green", "ci-result"}
_DYN_SHARDS = re.compile(r"^\$\{\{\s*fromJSON\(needs\.tree-green\.outputs\.web_shards\)\s*\}\}$")


def _local_matrix(job):
    m = (job.get("strategy") or {}).get("matrix") or {}
    if isinstance(m.get("shard"), str) and _DYN_SHARDS.match(m["shard"].strip()):
        job = json.loads(json.dumps(job))
        job["strategy"]["matrix"]["shard"] = ["1/4", "2/4", "3/4", "4/4"]
    return job


def load_jobs(src):
    out = []
    for wf in WORKFLOWS:
        p = os.path.join(src, wf)
        if not os.path.exists(p):
            raise Unreproducible("workflow %s missing in the shipped tree" % wf)
        d = load_yaml(p)
        for jid, j in (d.get("jobs") or {}).items():
            if (
                jid in GITHUB_ONLY_JOBS
            ):
                continue
            if j.get(
                "needs"
            ):
                nd = [
                    n
                    for n in ([j["needs"]] if isinstance(j["needs"], str) else j["needs"])
                    if n not in GITHUB_ONLY_JOBS
                ]
                j = dict(j)
                if nd:
                    j["needs"] = nd
                else:
                    j.pop("needs")
            j = _local_matrix(j)
            out.append((wf, d, jid, j))
    for wf, keep in OPTIONAL_WORKFLOW_JOBS.items():
        p = os.path.join(src, wf)
        if not os.path.exists(p):
            continue
        d = load_yaml(p)
        for jid, j in (d.get("jobs") or {}).items():
            if jid in keep:
                out.append((wf, d, jid, _local_matrix(j)))
    return out


def job_skip_reason(job):
    if re.search(r"\$\{\{\s*secrets\.", json.dumps(job)):
        return "post-deploy job (uses GitHub secrets against a deployed server): not a pre-push check"
    return None


def check_job_reproducible(jid, job):
    for k in ("services", "container"):
        if job.get(k):
            raise Unreproducible("job %s uses %s:" % (jid, k))
    if job.get("uses"):
        raise Unreproducible("job %s calls a reusable workflow" % jid)


def shell_argv(shell, path):
    if shell is None:
        return ["bash", "-e", path]
    if shell == "bash":
        return ["bash", "--noprofile", "--norc", "-eo", "pipefail", path]
    if shell == "sh":
        return ["sh", "-e", path]
    raise Unreproducible("shell %r not supported" % shell)


_DOCKER = re.compile(r"(^|[\s;&|(`])docker(\s|$)")
_PG_PULL = re.compile(r"^\s*docker pull postgres:18\s*$")


def classify_run(script):
    if _PG_PULL.match(script.strip()):
        return "pg-pull"
    for line in script.splitlines():
        code = line.split("#", 1)[0]
        if _DOCKER.search(code):
            raise Unreproducible(
                "run step uses docker (%s); the CI host has no docker" % code.strip()[:80]
            )
    return "run"


def static_check_steps(steps, src, where):
    for st in steps:
        if "uses" in st:
            u = uses_name(st["uses"])
            if u.startswith("./"):
                act = composite_action(src, u)
                static_check_steps(act["runs"]["steps"], src, where + " > " + u)
            elif u not in BUILTINS:
                raise Unreproducible(
                    "%s: action %s has no ci-local equivalent" % (where, st["uses"])
                )
            if u == "pnpm/action-setup" and truthy(
                (st.get("with") or {}).get("run_install", False)
            ):
                raise Unreproducible("%s: pnpm/action-setup run_install is not supported" % where)
        elif "run" in st:
            if st.get("shell") not in (None, "bash", "sh"):
                raise Unreproducible("%s: shell %r not supported" % (where, st.get("shell")))
            classify_run(st["run"])
        else:
            raise Unreproducible("%s: step without run/uses" % where)


def composite_action(src, rel):
    for name in ("action.yml", "action.yaml"):
        p = os.path.join(src, rel, name)
        if os.path.exists(p):
            d = load_yaml(p)
            if (d.get("runs") or {}).get("using") != "composite":
                raise Unreproducible("local action %s is not composite" % rel)
            return d
    raise Unreproducible("local action %s not found" % rel)


LOCKFILES = (
    "pnpm-lock.yaml",
    "bun.lock",
    "Cargo.lock",
    "rust-toolchain",
    ".github/",
)
CONTRACT_PATHS = (
    "contracts/",
    "packages/contract/",
    "spec/build/",
)
GATE_EXTRA = (
    "generate",
    "backend-tests",
    "rust-backend",
)
MODES = ("smoke", "quick", "gate", "full", "final")
MODE_CORE = {
    "quick": "smoke",
    "final": "full",
}


def core_mode(mode):
    return MODE_CORE.get(mode, mode)


CONTRACT_JOBS = (
    "backend-tests",
    "rust-backend",
    "web-tests",
    "generate",
)
SELECTABLE_JOBS = tuple(dict.fromkeys(tuple(AREAS) + CONTRACT_JOBS + ("rust-backend",)))


PATH_ONLY_JOBS = (
    "android-unit",
)


PART_INPUTS = {
    "models": (
        "spec/",
        "vendor/shared-stack/",
        "*/tests/trinity_*",
        "apps/site/src/styles/globals.css",
        "packages/frontend/web/src/motion.generated.css",
        "apps/phone/ios-app/Motion.generated.swift",
        "apps/phone/ios-app/Tests/SurfaceVectors.jsonl",
        ".github/workflows/stack.yml",
    ),
    "migration-parity": (
        "apps/server/migrations/",
        "apps/server/Cargo.lock",
        "apps/server/crates/sa-server/Cargo.toml",
        "apps/server/crates/sa-server/src/main.rs",
        "apps/server/crates/sa-server/src/migrate.rs",
        "apps/server/crates/sa-server/src/predump.rs",
        "db/",
        "scripts/migration-parity/",
        ".github/workflows/ci.yml",
        ".github/actions/",
    ),
}
BASE_READERS = (
    "check",
    "models",
)
RELEASE_ONLY = {}


def is_lockfile(path):
    return path.startswith(LOCKFILES) or os.path.basename(path) in LOCKFILES


def reads(inputs, path):
    return any(fnmatch.fnmatchcase(path, p) if "*" in p else path.startswith(p) for p in inputs)


def selects(job, path):
    if any(p == "" or path.startswith(p) for p in AREAS.get(job, ())):
        return True
    if job in CONTRACT_JOBS and path.startswith(CONTRACT_PATHS):
        return True
    if reads(PART_INPUTS.get(job, ()), path):
        return True
    return job in SELECTABLE_JOBS and job not in PATH_ONLY_JOBS and is_lockfile(path)


def changed_areas(files, mode="smoke"):
    sel = {j for j in (*SELECTABLE_JOBS, *PART_INPUTS) if any(selects(j, f) for f in files)}
    if mode == "gate":
        sel |= set(GATE_EXTRA)
    return sel


def needs_full(files):
    return sorted(
        {
            f
            for f in files
            if f.startswith(FULL_PATHS) or os.path.basename(f) in ("Cargo.toml", "Cargo.lock")
        }
    )


FULL_POWER_UW = int(os.environ.get("CI_LOCAL_FULL_POWER_UW") or 0)


def crunch_mode(mode_path=None):
    path = mode_path or os.environ.get("MDAAI_MODE_FILE", "/opt/mdaai/hq/state/rules/MODE")
    try:
        with open(path) as f:
            modes = re.findall(r"(?m)^MODE=(\w+)", f.read())
    except OSError:
        return False
    return bool(modes) and modes[-1].upper() == "CRUNCH"


def is_host_main_night(
    now_dt=None, power_path="/opt/mdaai/hq/state/main/power-check.json", mode_path=None
):
    try:
        with open(power_path) as f:
            d = json.load(f)
        if time.time() - float(d.get("t", 0)) < 7200:
            gov, _, cap = str(d.get("observed", "")).partition(" cap=")
            if gov == "powersave":
                return True
            if gov == "performance" and cap.isdigit():
                return int(cap) < FULL_POWER_UW
    except Exception:
        pass
    if crunch_mode(mode_path):
        return False
    if now_dt is None:
        try:
            from zoneinfo import ZoneInfo

            now_dt = datetime.datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC"))
        except Exception:
            now_dt = datetime.datetime.now()
    return now_dt.hour < 8 or now_dt.hour >= 20


def instance_cost(jid, matrix):
    m = matrix or {}
    shard = to_str(m.get("shard", ""))
    pkg = to_str(m.get("package", ""))
    if jid == "rust-backend":
        return (240.0 if to_str(m.get("part", "")) == "parity" else 420.0), True
    if jid == "backend-tests":
        if shard == "demo-seed":
            return 215.0, True
        if shard == "1/8":
            return 210.0, False
        if pkg.endswith("backend-core"):
            return 20.0, False
        if shard == "8/8":
            return 75.0, False
        return 105.0, False
    if jid == "web-tests":
        return (95.0 if shard == "1/4" else 80.0), False
    if jid == "stack":
        return 75.0, False
    if jid == "check":
        return 70.0, False
    if jid == "generate":
        return 40.0, False
    return 80.0, False


def full_slice_for(planned_runs):
    return {jid: list(range(len(mats))) for _, _, jid, _, mats in planned_runs}


PART_MEM_GB = {
    "rust-backend (tests)": (40, 18),
    "rust-backend (lint)": (9, 8),
    "rust-backend (replay)": (9, 8),
    "rust-backend": (40, 18),
    "web-tests (1/4)": (3, 3),
    "web-tests (2/4)": (2, 2),
    "web-tests (3/4)": (2, 2),
    "web-tests (4/4)": (4, 4),
    "web-tests": (4, 4),
    "check": (6, 6),
    "generate": (2, 2),
    "stack": (3, 3),
    "migration-parity": (6, 6),
    "models": (6, 6),
}
PART_MEM_OTHER = (8, 8)
PART_MEM_HOST_C_DISK = {
    "rust-backend (tests)": 8,
    "rust-backend (lint)": 4,
    "rust-backend (replay)": 4,
    "rust-backend": 8,
}
HOST_C_CARDS_DISK = "/opt/mdaai/cache/shopapp-rust-cards"
HOST_C_LINKS = "/opt/mdaai/cache/links.tsv"
HOST_C_DISK_ROOM_GB = cache_limit(HOST_C_CARDS_DISK, "free", 40)
HOST_C_DISK_TARGET_GB = cache_limit(HOST_C_CARDS_DISK, "one", 30)
PART_MEM_HOST_B = {
    "rust-backend (tests)": 12,
    "rust-backend (lint)": 5,
    "rust-backend (replay)": 7,
    "web-tests": 4,
    "check": 6,
    "generate": 2,
    "stack": 2,
    "models": 3,
}
WARM_TARGET_GB = (
    20
)
HOST_C_UNKNOWN = {"one": 16.0, "free": 26.0, "warm": False, "disk": False, "known": False}


def part_mem_gb(jid, matrix, warm=False, host="host-c", disk=False):
    if host == "host-b":
        need = PART_MEM_HOST_B.get(instance_label(jid, matrix)) or PART_MEM_HOST_B.get(jid)
        if need:
            return need
    if (
        disk if host == "host-c" else host != "host-b"
    ):
        need = PART_MEM_HOST_C_DISK.get(instance_label(jid, matrix)) or PART_MEM_HOST_C_DISK.get(jid)
        if need:
            return need
    row = PART_MEM_GB.get(instance_label(jid, matrix)) or PART_MEM_GB.get(jid) or PART_MEM_OTHER
    return row[1 if warm else 0]


def _gb(word):
    m = re.match(r"^(\d+(?:\.\d+)?)([MGT]?)", word)
    if not m:
        return float("inf")
    return float(m.group(1)) * {"M": 1 / 1024.0, "T": 1024.0}.get(m.group(2), 1.0)


def host_c_mem_room(text, own=None):
    row, scopes = {}, []
    mine = [part_job(rid) for rid in own or {}]
    for line in (text or "").splitlines():
        w = line.split()
        if w[:1] == ["scope"] and len(w) >= 4:
            scopes.append((w[1], float(w[2]) / 1024.0, float(w[3])))
        elif w:
            row[w[0]] = w[1:]
    try:
        on, one, cap, floor, reserve = row["limit"]
        avail, cards, ci = (float(row[k][0]) / 1024.0 for k in ("avail", "cards", "ci"))
        target = float((row.get("target") or ["0"])[0]) / 1024.0
    except (KeyError, IndexError, ValueError):
        return dict(HOST_C_UNKNOWN)
    left, open_gb = dict(own or {}), 0.0
    for unit, held, need in scopes:
        for rid in list(left):
            if unit.startswith("cards-%s-" % rid):
                need = max(need, left.pop(rid))
        open_gb += max(0.0, need - held)
    open_gb += sum(left.values())
    jobs = [part_job(u) for u, _, _ in scopes] + [part_job(rid) for rid in left]
    free = avail - max(float(floor), float(reserve) - ci)
    if on != "0":
        free = min(free, _gb(cap) - cards)
    return {
        "one": _gb(one) if on != "0" else float("inf"),
        "free": free - open_gb,
        "warm": target >= WARM_TARGET_GB,
        "disk": "disk" in row,
        "known": True,
        "mine": mine,
        "builds": jobs.count("rust-backend"),
        **({"cores": int(row["cores"][0])} if row.get("cores") else {}),
    }


def slice_parts(sl, planned_runs):
    out = []
    for _, _, jid, _, mats in planned_runs:
        if sl is not None and jid not in sl:
            continue
        ixs = None if sl is None else sl[jid]
        for i in range(len(mats)) if ixs is None else ixs:
            if 0 <= i < len(mats):
                out.append((jid, i, instance_label(jid, mats[i]), mats[i]))
    return out


def host_c_part_needs(sl, planned_runs, warm, host="host-c", disk=False):
    parts = slice_parts(sl, planned_runs)
    warm = warm and sum(p[0] == "rust-backend" for p in parts) == 1
    return sorted(
        ((part_mem_gb(p[0], p[3], warm, host, disk), p[0], p[1], p[2]) for p in parts), reverse=True
    )


def need_now(part, room, host="host-c"):
    room["wait"] = start_blocked(next(iter(part[3]), ""), room, host)
    if host == "host-c" and room.get("disk") and part[4] in PART_MEM_HOST_C_DISK:
        return PART_MEM_HOST_C_DISK[part[4]]
    return part[1] if room["warm"] else part[0]


def host_c_fits(need, room):
    return not room.get("wait") and need <= room["one"] and need <= room["free"]


SMALL_JOBS = frozenset(("generate", "stack"))
PART_THREADS = {"rust-backend": 8}
PART_THREADS_OTHER = 4
ONE_BUILD = frozenset(("host-b",))


def part_job(unit):
    m = re.match(r"(?:cards-)?cilocal-.+-\d{4}T\d{6}-(.+?)-\d+(?:-\d+\.scope)?$", unit)
    return m[1] if m else ""


def part_threads(jid):
    return PART_THREADS.get(jid, PART_THREADS_OTHER)


def start_blocked(jid, room, host):
    if jid == "rust-backend" and host in ONE_BUILD and room.get("builds"):
        return "another compilation of the server runs on %s" % host
    mine, most = room.get("mine") or [], MACHINE_THREADS.get(host)
    if jid and mine and most and sum(map(part_threads, mine)) + part_threads(jid) > most:
        return "the %d threads of %s are taken" % (most, host)
    return ""


def other_machines(path=None):
    names = []
    try:
        with open(path or MACHINES_MD, encoding="utf-8") as f:
            for w in (ln.split() for ln in f):
                if (
                    w[:1] == ["HOST"]
                    and len(w) >= 3
                    and re.match(r"[A-Za-z0-9][\w.-]*$", w[1], re.A)
                ):
                    if re.match(r"/[\w./-]*$", w[2], re.A) and w[1] not in names + ["host-main"]:
                        names.append(w[1])
    except (OSError, ValueError):
        names = []
    return tuple(names) or ("host-b", "host-c")


OTHER_MACHINES = other_machines()


def machine_threads(path=None):
    try:
        with open(path or MACHINES_MD, encoding="utf-8") as f:
            rows = [w for w in map(str.split, f) if w[:1] == ["THREADS"] and len(w) >= 3]
    except (OSError, ValueError):
        return {}
    return {w[1]: int(w[2]) for w in rows if w[2].isdigit() and int(w[2]) > 0}


MACHINE_THREADS = machine_threads()


def read_machines(path=None):
    only, park, speed = {}, {}, {}
    try:
        with open(path or MACHINES_MD, encoding="utf-8") as f:
            for ln in f:
                w = ln.split()
                if w[:1] == ["ONLY"] and ln.count("|") >= 2:
                    host, part, why = (x.strip() for x in ln[5:].split("|", 2))
                    only[part] = (host, why)
                elif w[:1] == ["PARK"] and len(w) >= 3:
                    park[w[1]] = (w[2], " ".join(w[3:]))
                elif w[:1] == ["SPEED"] and len(w) >= 3:
                    speed[w[1]] = max(0.1, float(w[2]))
    except (OSError, ValueError) as e:
        print("ci-local: MACHINES.md not read whole: %r" % e, flush=True)
    return {"only": only, "park": park, "speed": speed}


def drop_parked(planned, park, named=(), today=None):
    today = today or datetime.date.today().isoformat()
    keep = []
    for run in planned["run"]:
        until, why = park.get(run[2], ("", ""))
        if today < until and run[2] not in named:
            planned["skip"].append((run[2], "parked until %s (%s)" % (until, why)))
        else:
            keep.append(run)
    planned["run"] = keep
    return planned


def short_tmp(scratch, temp):
    if len(temp) <= 70:
        return temp
    return os.path.join(scratch, "t", hashlib.sha256(temp.encode()).hexdigest()[:8])


def part_barred(host, jid, label, place, only):
    want, why = only.get(label) or only.get(jid) or (host, "")
    if want != host:
        return why
    if jid in MEDIA_JOBS and not place.get("png", True):
        return "a library the tests need is missing"
    return ""


def part_seconds(jid, label, matrix, times):
    if label in times:
        return times[label]
    return instance_cost(jid, matrix)[0] * times.get("*", 1.0)


def part_times(store, repo, planned_runs, speed, last=9):
    seen, folder = {}, os.path.join(store, repo)
    for n in os.listdir(folder) if os.path.isdir(folder) else []:
        doc = _part_read(os.path.join(folder, n)) if n.endswith(".json") else None
        try:
            if doc["host"] and doc["host"] != "host-main" and doc["seconds"] > 0:
                row = (float(doc["ts"]), doc["seconds"] * speed.get(doc["host"], 1.0))
                seen.setdefault(doc["part"], []).append(row)
        except (KeyError, TypeError, ValueError):
            continue
    out = {k: statistics.median(x[1] for x in sorted(v)[-last:]) for k, v in seen.items()}
    rate = [
        out[lab] / instance_cost(jid, m)[0]
        for jid, _, lab, m in slice_parts(None, planned_runs)
        if lab in out
    ]
    if rate:
        out["*"] = statistics.median(rate)
    return out


LOAD_WORDS = re.compile(r"^load (\d+(?:\.\d+)?) % of its cores \(limit (\d+(?:\.\d+)?)\)$")


def load_wait(p, usual):
    over = p.get("over") or ""
    m = LOAD_WORDS.match(over)
    if not m:
        return p, 0.0, bool(over)
    load, most = float(m[1]), max(1.0, float(m[2]))
    p = dict(p)
    if p.get("threads"):
        p["threads"] /= max(0.05, 1 - load / 100.0)
    return p, usual * load / most, False


def part_end(p, runs, delay, secs, need, alone=False):
    gb, thr = need
    room, free = p["room"]["free"], p.get("threads") or float("inf")
    secs *= max(1.0, thr / max(1.0, free))
    for t in sorted({delay} | {r[1] for r in runs}):
        live = [r for r in runs if r[1] > t]
        fits = sum(r[2] for r in live) + gb <= room and sum(r[3] for r in live) + thr <= free
        fits = fits and not (alone and any(r[4] for r in live))
        if not live or (len(live) < max(1, p.get("par", 1)) and fits):
            return t, t + secs
    raise AssertionError("after the last end nothing runs")


def place_split(planned_runs, places, rules=None, skip=()):
    rules = rules or {"only": {}, "speed": {}}
    h1, times = places.get("host-main") or {}, rules.get("times") or {}
    parts = []
    for n, (jid, i, label, m) in enumerate(slice_parts(None, planned_runs)):
        parts.append((jid in SMALL_JOBS, -part_seconds(jid, label, m, times), n, jid, i, label, m))
    one_rust = sum(p[3] == "rust-backend" for p in parts) == 1
    usual = statistics.median(-p[1] for p in parts) if parts else 0.0
    able = {
        h: load_wait(p, usual)
        for h, p in sorted(places.items())
        if h != "host-main" and h not in skip and p.get("answers")
    }
    runs = {h: [] for h in able}
    hosts, left, whys = {}, [], {}
    for small, cost, _, jid, i, label, m in sorted(parts, key=lambda p: p[:3]):
        found, never = [], []
        for h, (p, wait, short) in able.items():
            bar = part_barred(h, jid, label, p, rules["only"])
            room = p["room"]
            need = part_mem_gb(jid, m, one_rust and room["warm"], h, room.get("disk"))
            if not bar and need > room["one"] and h != "host-c":
                bar = "needs %d GB, one part may take %d" % (need, room["one"])
            if bar:
                never.append("not %s: %s" % (h, bar))
                continue
            use = (need, part_threads(jid))
            secs = -cost / rules["speed"].get(h, 1.0)
            alone = jid == "rust-backend" and h in ONE_BUILD
            start, fin = part_end(p, runs[h], float(p.get("delay", 0)) + wait, secs, use, alone)
            late = short or need > min(room["one"], room["free"])
            has = sum(r[1] - r[0] for r in runs[h])
            found.append(((late, fin, has, h), (start, fin) + use + (alone,)))
        found.sort()
        if small and "host-main" not in skip and h1.get("ok") and not h1.get("held"):
            win, why = "host-main", "small, host-main is below its limits"
        elif found:
            (late, fin, _, win), run = found[0]
            runs[win].append(run)
            why = "%d-%d s" % (run[0], fin) + (", waits for memory" if late else "")
            never = [
                "%s %d s%s" % (k[3], k[1], " but short of memory" if k[0] and not late else "")
                for k, _ in found[1:]
            ] + never
            why += "".join("; " + x for x in never)
        else:
            win, why = "host-main", "; ".join(["no other machine can take it"] + never)
            if not small:
                left.append(label)
        whys[label] = "%s->%s (%s)" % (label, win, why)
        hosts.setdefault(win, {}).setdefault(jid, []).append(i)
    if "host-main" in hosts and h1.get("held"):
        return pool_hold_plan("host-main: %s; %s" % (h1["held"], away_note(places)))
    hosts = {h: {j: sorted(x) for j, x in hosts[h].items()} for h in sorted(hosts)}
    n = ["%s=%d" % (h, sum(map(len, sl.values()))) for h, sl in hosts.items()]
    note = away_note(places)
    return {
        "hosts": hosts,
        "primary": "split" if len(hosts) > 1 else next(iter(hosts), None),
        "reason": " ".join(n)
        + (" (%s)" % note if note else "")
        + "".join(" | " + w for w in whys.values()),
        "left": left,
        "ends": {h: max(r[1] for r in x) for h, x in runs.items() if x},
        "why": whys,
    }


def away_note(places):
    out = []
    for h in sorted(places):
        p = places[h]
        why = p.get("over") or ""
        if (p.get("why") or "").startswith("POOL-HOLD"):
            why = "is held: " + p["why"]
        elif h != "host-main" and not p.get("answers"):
            why = "does not answer: " + (p.get("why") or "?")
        if why:
            out.append("%s %s" % (h, why))
    return "; ".join(out)


def inbox_alarm(kind, text):
    try:
        with open(os.environ.get("CI_LOCAL_INBOX", INBOX_TSV), "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(
                "%s\thelper\t%s\tALARM\t-\t%s\t-\n"
                % (now_local(), kind, re.sub(r"\s+", " ", text)[:400])
            )
    except OSError:
        pass


def disk_of(path):
    try:
        d = os.stat(path).st_dev
    except FileNotFoundError:
        return ""
    link = os.path.realpath("/sys/dev/block/%d:%d" % (os.major(d), os.minor(d)))
    if os.path.exists(os.path.join(link, "partition")):
        link = os.path.dirname(link)
    try:
        with open(os.path.join(link, "dev")) as f:
            return f.read().strip()
    except OSError:
        return ""


IO_MAX_SH = (
    'g=/sys/fs/cgroup$(cut -d: -f3 /proc/self/cgroup); n=$1; shift; while [ "$n" -gt 0 ]; do echo "$1" >"$g/io.max"; '
    'shift; n=$((n - 1)); done; echo "ci-local: disk limit $(tr "\\n" ";" <"$g/io.max" | grep . || echo NONE, not accepted)"; '
    'exec "$@"'
)


def io_max_argv(mb, ops, paths=("/opt/mdaai/data", "/")):
    rows = [
        "%s rbps=%d wbps=%d riops=%d wiops=%d" % (d, mb * 10**6, mb * 10**6, ops, ops)
        for d in dict.fromkeys(disk_of(p) for p in paths)
        if d
    ]
    return ["bash", "-c", IO_MAX_SH, "io-max", str(len(rows)), *rows]


def machine_limit(key, default, host):
    try:
        return int(_load_tool("place-run").limits()[0].get((host, key), default))
    except OSError:
        return default


def run_disk_limited(run, cmd, scratch):
    unit = "run-cilocal-%s-%d" % (re.sub(r"[^A-Za-z0-9_-]", "-", run)[:44], os.getpid())
    argv = ["systemd-run", "--user", "--scope", "-q", "--unit=" + unit]
    argv += ["--description=" + scope_label(run), "-p", "TimeoutStopSec=%d" % SCOPE_STOP_S]
    argv += io_max_argv(
        machine_limit("io_mb", 60, "host-main"), machine_limit("io_ops", 400, "host-main")
    )
    env = dict(os.environ)
    env["XDG_RUNTIME_DIR"] = env.get("XDG_RUNTIME_DIR") or "/run/user/%d" % os.getuid()
    note = note_part("scope", run, unit=unit + ".scope", scratch=scratch, label=scope_label(run))
    try:
        p = subprocess.run(argv + cmd, capture_output=True, text=True, env=env)
    finally:
        end_part(note)
    if not p.stdout.startswith("ci-local: disk limit "):
        p.returncode = 2
        p.stderr += "\nno group with a disk limit on this machine: " + p.stderr.strip()[-200:]
    return p


def drop_cut_off(results, labels=None):
    return [
        x
        for x in results or []
        if x.get("status") in ("pass", "kept")
        or (labels is not None and x.get("job") not in labels)
    ]


POOL_HOLD_HOST = {"host-main": "web-host", "host-b": "host-b"}
POOL_FLEET_DIR = os.environ.get("CI_LOCAL_FLEET_DIR", "/opt/mdaai/hq/state/fleet")
HOST_MAIN_ROOT_MIN_GB = (
    30.0
)


POOL_REST_GB = 100


def pool_has_room(f, txt, now=None):
    m = re.search(
        r"^reason=\S+ data ([\d.]+)% meta ([\d.]+)% pool free (\d+)G .*guest-visible free (\d+)G\s*$",
        txt,
        re.M,
    )
    if not m or not re.search(r"^level=HIGH$", txt, re.M):
        return False
    try:
        age = (time.time() if now is None else now) - os.path.getmtime(f)
    except OSError:
        return False
    data, meta, free, inside = map(float, m.groups())
    return -60 <= age < 5400 and max(data, meta) < 70 and free >= max(POOL_REST_GB, inside * 1.2)


def pool_holds(fleet_dir=None):
    d = fleet_dir or POOL_FLEET_DIR
    out = {}
    for h, px in POOL_HOLD_HOST.items():
        f = os.path.join(d, "POOL-HOLD-" + px)
        if os.path.exists(f):
            try:
                with open(f) as fh:
                    txt = fh.read()
            except OSError:
                txt = ""
            if pool_has_room(f, txt):
                continue
            m = re.search(r"^level=(\S+)", txt, re.M)
            r = re.search(r"^reason=(.*)$", txt, re.M)
            out[h] = "POOL-HOLD-%s %s %s" % (
                px,
                m.group(1) if m else "?",
                (r.group(1) if r else "")[:120],
            )
    return out


def root_avail_gb():
    try:
        r = subprocess.run(
            ["df", "-BG", "--output=avail", "/"], capture_output=True, text=True, timeout=20
        )
        return (
            float(r.stdout.strip().splitlines()[-1].strip().rstrip("G"))
            if r.returncode == 0
            else None
        )
    except Exception:
        return None


def pool_guard_status(fleet_dir=None):
    return {"held": pool_holds(fleet_dir), "host_main_root_gb": root_avail_gb()}


def pool_hold_plan(why):
    return {"hosts": {}, "primary": None, "pool_hold": True, "reason": "WHY:POOL-HOLD " + why}


def plan_dispatch(planned_runs, where="split", h1=None, h2=None, second="host-c", pool=None):
    S = second
    full = full_slice_for(planned_runs)
    held = dict((pool or {}).get("held") or {})
    h1_low = (pool or {}).get("host_main_root_gb")
    h1_low = h1_low is not None and h1_low < HOST_MAIN_ROOT_MIN_GB
    if h1_low and "host-main" not in held:
        held["host-main"] = "host-main / has %.0fG avail < %.0fG" % (
            (pool or {})["host_main_root_gb"],
            HOST_MAIN_ROOT_MIN_GB,
        )
    if pool is not None and where in ("host-main", "host-b") and where in held:
        return pool_hold_plan("%s refused: %s" % (where, held[where]))
    if where in ("host-main", "host-b", "host-c") + OTHER_MACHINES:
        return {"hosts": {where: full}, "primary": where, "reason": "forced " + where}
    h1 = h1 or {}
    h2 = h2 or {}
    if held:
        h_main, h_sec = "host-main" in held, S in held
        if h_main and h_sec:
            return pool_hold_plan(
                "every host held: " + "; ".join("%s: %s" % kv for kv in sorted(held.items()))
            )
        if h_main:
            return {
                "hosts": {S: full},
                "primary": S,
                "reason": "pool-hold host-main (%s) -> %s" % (held["host-main"], S),
            }
        if h_sec:
            return {
                "hosts": {"host-main": full},
                "primary": "host-main",
                "reason": "pool-hold %s (%s) -> host-main" % (S, held[S]),
            }
    h1_ok = bool(
        h1.get("ok")
        and h1.get("avail_gb", 0) >= 12.0
        and h1.get("mem_psi", 0) < 35.0
        and h1.get("disk_gb", 0) >= 5.0
    )
    h2_ok = bool(
        h2.get("ok")
        and h2.get("avail_gb", 0) >= 3.0
        and h2.get("mem_psi", 0) < 35.0
        and h2.get("disk_gb", 0) >= 4.0
    )
    if h1_ok and not h2_ok:
        return {
            "hosts": {"host-main": full},
            "primary": "host-main",
            "reason": "fallback host-main (%s unavailable: %s)"
            % (S, h2.get("reason") or "unhealthy"),
        }
    if h2_ok and not h1_ok:
        return {
            "hosts": {S: full},
            "primary": S,
            "reason": "fallback %s (host-main constrained: %s)"
            % (S, h1.get("reason") or "low headroom"),
        }
    if not h1_ok and not h2_ok:
        win = "host-main" if h1.get("ok") else (S if h2.get("ok") else "host-main")
        return {"hosts": {win: full}, "primary": win, "reason": "degraded->" + win}
    night = bool(h1.get("night"))
    h1_heavy = (0.45 if night else 1.0) / (
        1.0 + float(h1.get("cpu_psi", 0.0)) / 15.0 + 0.25 * int(h1.get("gh_busy", 0))
    )
    w_h, w_t = (1.6, 1.0) if S == "host-c" else (2.0, 1.75)
    h2_heavy = w_h / (1.0 + float(h2.get("cpu_psi", 0.0)) / 15.0 + 0.65 * int(h2.get("gh_busy", 0)))
    h1_tp = (0.6 if night else 1.25) / (
        1.0 + float(h1.get("cpu_psi", 0.0)) / 20.0 + 0.2 * int(h1.get("gh_busy", 0))
    )
    h2_tp = w_t / (1.0 + float(h2.get("cpu_psi", 0.0)) / 20.0 + 0.55 * int(h2.get("gh_busy", 0)))
    scores = {
        "h1_heavy": round(h1_heavy, 2),
        "h2_heavy": round(h2_heavy, 2),
        "h1_tp": round(h1_tp, 2),
        "h2_tp": round(h2_tp, 2),
        "night": night,
    }
    total_inst = sum(len(j[4]) for j in planned_runs)
    if total_inst == 1:
        jid0, m0 = planned_runs[0][2], planned_runs[0][4][0]
        _, heavy0 = instance_cost(jid0, m0)
        if heavy0 or night:
            win = S if h2_heavy * 0.9 >= h1_heavy else "host-main"
            why = "single-%s->%s" % ("night" if night else "heavy", win)
        else:
            win = "host-main" if float(h1.get("cpu_psi", 0.0)) < 30.0 else S
            why = "fast-loop->" + win
        return {"hosts": {win: full}, "primary": win, "reason": why, "scores": scores}
    items = []
    mats_len = {}
    idx = 0
    for _, _, jid, _, mats in planned_runs:
        mats_len[jid] = len(mats)
        for mi, mat in enumerate(mats):
            cost, is_heavy = instance_cost(jid, mat)
            items.append((cost, 1 if is_heavy else 0, idx, jid, mi))
            idx += 1
    items.sort(key=lambda x: (-x[1], -x[0], x[2]))
    loads = {"host-main": 0.0, S: 0.0}
    assigned = {"host-main": {}, S: {}}
    for cost, is_heavy, _, jid, mi in items:
        s1 = 15.0 if (jid not in assigned["host-main"] and mats_len[jid] > 1) else 0.0
        s2 = 15.0 if (jid not in assigned[S] and mats_len[jid] > 1) else 0.0
        f1 = loads["host-main"] + (cost + s1) / (h1_heavy if is_heavy else h1_tp)
        f2 = loads[S] + (cost + s2) / (h2_heavy if is_heavy else h2_tp)
        win = S if f2 < f1 else "host-main"
        loads[win] += (cost + (s2 if win == S else s1)) / (h2_tp if win == S else h1_tp)
        assigned[win].setdefault(jid, []).append(mi)
    hosts = {}
    for h in ("host-main", S):
        if assigned[h]:
            hosts[h] = {jid: sorted(ixs) for jid, ixs in assigned[h].items()}
    prim = "split" if len(hosts) == 2 else next(iter(hosts))
    n1 = sum(len(v) for v in hosts.get("host-main", {}).values())
    n2 = sum(len(v) for v in hosts.get(S, {}).values())
    return {
        "hosts": hosts,
        "primary": prim,
        "scores": scores,
        "reason": "%s h1=%d %s=%d (%s)" % (prim, n1, S, n2, "night" if night else "day"),
    }


def queue_start_delay(slots, ahead, median_s):
    slots = max(1, int(slots))
    return max(0, int(ahead) - slots + 1) * float(median_s) / slots


def place_slices(jobs, slots, ahead, median_s):
    hosts = list(slots)
    placed = {h: [] for h in hosts}
    for j in jobs:
        best, best_f = None, None
        for h in hosts:
            n = len(placed[h]) + 1
            f = queue_start_delay(slots[h], ahead.get(h, 0), median_s) + -(
                -n // max(1, slots[h])
            ) * float(median_s)
            if best_f is None or f < best_f - 1e-9:
                best, best_f = h, f
        placed[best].append(j)
    return {h: v for h, v in placed.items() if v}


MEDIA_JOBS = frozenset(["rust-backend"])
MEDIALIB_PROBE = "command -v vips >/dev/null"
FFMPEG_PROBE = "command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null"
HOSTCAP_PROBE = "(%s) && (%s)" % (MEDIALIB_PROBE, FFMPEG_PROBE)
MEDIALIB_TTL_S = 300.0


def probe_medialib(host, run, cache_path=None, ttl=MEDIALIB_TTL_S, now=time.time):
    cache_path = cache_path or os.environ.get(
        "CI_LOCAL_HOSTCAP_CACHE", "/tmp/ci-local-hostcap.json"
    )
    try:
        with open(cache_path) as f:
            cache = json.load(f)
    except (OSError, ValueError):
        cache = {}
    t = now()
    e = cache.get(host)
    if isinstance(e, dict) and t - e.get("t", 0) < ttl:
        return bool(e.get("png"))
    try:
        png = run(host, HOSTCAP_PROBE) == 0
    except Exception:
        png = False
    cache[host] = {"t": t, "png": png}
    try:
        tmp = "%s.%d" % (cache_path, os.getpid())
        with open(tmp, "w") as f:
            json.dump(cache, f)
        os.replace(tmp, cache_path)
    except OSError:
        pass
    return png


def host_can_run(host, sl, caps):
    return caps.get(host, True) or not (set(sl or {}) & MEDIA_JOBS)


def filter_hosts_by_cap(hosts_map, caps):
    out = {h: dict(sl) for h, sl in hosts_map.items()}
    good = [h for h in out if caps.get(h, True)]
    unplaced = []
    for h in list(out):
        if caps.get(h, True):
            continue
        for jid in sorted(set(out[h]) & MEDIA_JOBS):
            if not good:
                unplaced.append(jid)
                continue
            dst = out[good[0]]
            dst[jid] = sorted(set(dst.get(jid) or []) | set(out[h].pop(jid) or []))
    return out, unplaced


def rebalance_for_queue(hosts_map, slots, ahead, median_s):
    if len(hosts_map) < 2 or not any(ahead.get(h, 0) >= slots.get(h, 1) for h in hosts_map):
        return hosts_map
    inst = []
    for h, sl in hosts_map.items():
        for jid, ixs in sl.items():
            inst.extend((jid, i) for i in ixs)
    inst.sort(key=lambda x: (x[0], x[1]))
    pl = place_slices(inst, {h: slots.get(h, 1) for h in hosts_map}, ahead, median_s)
    out = {}
    for h, items in pl.items():
        d = {}
        for jid, i in items:
            d.setdefault(jid, []).append(i)
        out[h] = {k: sorted(v) for k, v in d.items()}
    return out


def missing_slice(assigned_slice, planned_runs, completed_results):
    done = {x.get("job") for x in (completed_results or []) if x.get("job")}
    by_jid = {jid: mats for _, _, jid, _, mats in planned_runs}
    out = {}
    for jid, idxs in (assigned_slice or {}).items():
        mats = by_jid.get(jid) or []
        cand = range(len(mats)) if idxs is None else idxs
        rem = [i for i in cand if i < len(mats) and instance_label(jid, mats[i]) not in done]
        if rem:
            out[jid] = rem
    return out


def missing_labels(planned_runs, results):
    done = {x.get("job") for x in (results or []) if x.get("job")}
    want = {instance_label(jid, m) for _, _, jid, _, mats in (planned_runs or []) for m in mats}
    return sorted(want - done)


def host_result_gap(rc, res, assigned_slice, planned_runs, label, pull_err=""):
    if rc not in (0, 1) or planned_runs is None or assigned_slice is None:
        return rc, ""
    miss = missing_slice(assigned_slice, planned_runs, (res or {}).get("results", []))
    if not miss:
        return rc, ""
    by = {jid: mats for _, _, jid, _, mats in planned_runs}
    names = sorted(instance_label(j, by[j][i]) for j, idxs in miss.items() for i in idxs)
    return 2, "%s results unreadable after rc=%d (%s): missing %s" % (
        label,
        rc,
        pull_err or ("partial results only" if (res or {}).get("partial") else "no results"),
        ", ".join(names),
    )


FULL_CACHE = [
    True
]
RUST_GATE = [
    False
]


RUST_READS = (
    "Cargo.toml",
    "Cargo.lock",
    "rust-toolchain",
    "rust-toolchain.toml",
    "build.rs",
    ".cargo/",
    "apps/server/",
    "tools/",
    "scripts/",
    "contracts/",
    "db/",
    "migrations/",
    "spec/",
    "sql/",
    ".github/",
    "packages/contract/",
    "bin/",
)


def rust_selecting(changed):
    if "rust-backend" in changed_areas(changed, "full"):
        return True
    for f in changed:
        b = os.path.basename(f)
        if (
            f.startswith(RUST_READS)
            or "/" not in f
            or f.endswith((".sql", ".rs", ".toml", ".lock"))
            or b in ("build.rs", "Cargo.toml", "Cargo.lock", "compare")
        ):
            return True
    return False


RUST_CRATES_DIR = "apps/server/crates/"
TARGETED_VERSION = (
    "fc2-1"
)
_DEP_RE = re.compile(r"(?m)^\s*([A-Za-z0-9_-]+)\s*(?:=|\.workspace\b|\.path\b)")
TARGETED_TEST = r"""set -euo pipefail
# targeted crate tests (ci-local smoke); the full workspace + recorded-case replay run once per bundle.
: "${COMPARE_PG_BIN:?ci-local provides COMPARE_PG_BIN (userspace Postgres 18)}"
(cd apps/server && cargo test --locked %(pkgs)s --no-run)
pgd=$(mktemp -d)
port=$(python3 -c 'import socket;s=socket.socket();s.bind(("127.0.0.1",0));print(s.getsockname()[1])')
"$COMPARE_PG_BIN/initdb" -D "$pgd/data" -U compare_db --auth=trust --no-locale -E UTF8 --nosync >/dev/null
trap '"$COMPARE_PG_BIN/pg_ctl" -D "$pgd/data" -m fast -w stop >/dev/null 2>&1 || true; rm -rf "$pgd"' EXIT
"$COMPARE_PG_BIN/pg_ctl" -D "$pgd/data" -l "$pgd/postgres.log" -w start -o "-h 127.0.0.1 -p $port -k '' -c jit=off -c fsync=off -c max_locks_per_transaction=1024" >/dev/null
export DATABASE_URL="postgres://compare_db@127.0.0.1:$port/postgres"
(cd apps/server && cargo test --locked %(pkgs)s)
"""


def _crate_of(path):
    if not path.startswith(RUST_CRATES_DIR):
        return None
    c = path[len(RUST_CRATES_DIR) :].split("/", 1)
    return c[0] if len(c) == 2 and c[0] and c[1] else None


def targeted_crates(changed, src=None):
    touched = set()
    for f in changed:
        c = _crate_of(f)
        if c:
            touched.add(c)
        elif selects("rust-backend", f) or (
            f.startswith("apps/server/") or os.path.basename(f) in ("Cargo.toml", "Cargo.lock")
        ):
            return []
    if not touched or not src:
        return sorted(touched)
    root = os.path.join(src, RUST_CRATES_DIR)
    deps = {}
    try:
        names = sorted(
            n for n in os.listdir(root) if os.path.isfile(os.path.join(root, n, "Cargo.toml"))
        )
    except OSError:
        return sorted(touched)
    for n in names:
        try:
            txt = open(os.path.join(root, n, "Cargo.toml"), errors="replace").read()
        except OSError:
            continue
        deps[n] = {
            m for m in _DEP_RE.findall(txt.split("[dependencies]", 1)[-1]) if m in names and m != n
        }
    if not touched <= set(names):
        return []
    out, grew = set(touched), True
    while grew:
        grew = False
        for n, ds in deps.items():
            if n not in out and ds & out:
                out.add(n)
                grew = True
    return sorted(out)


def _pkg_name(src, crate):
    try:
        txt = open(os.path.join(src, RUST_CRATES_DIR, crate, "Cargo.toml"), errors="replace").read()
        m = re.search(r'(?ms)^\[package\][^\[]*?^\s*name\s*=\s*"([^"]+)"', txt)
        return m.group(1) if m else crate
    except OSError:
        return crate


def targeted_rust_job(job, src, crates):
    steps = list(job.get("steps") or [])
    idx = [
        i
        for i, st in enumerate(steps)
        if isinstance(st.get("run"), str)
        and "cargo test --locked --workspace" in st["run"]
        and 'COMPARE_PHASE" == tests' in st["run"]
    ]
    parts = (((job.get("strategy") or {}).get("matrix") or {}).get("part")) or []
    if len(idx) != 1 or "tests" not in parts or not crates:
        return None
    pkgs = " ".join("-p " + shlex.quote(_pkg_name(src, c)) for c in crates)
    st = dict(steps[idx[0]])
    st["name"] = "Targeted crate tests (smoke): cargo test %s" % pkgs
    st["run"] = TARGETED_TEST % {"pkgs": pkgs}
    steps[idx[0]] = st
    j = dict(job)
    j["steps"] = steps
    return j, [p for p in parts if p != "replay"]


def plan(src, mode, changed, jobs_filter=None):
    alljobs = load_jobs(src)
    names = [j[2] for j in alljobs]
    if len(set(names)) != len(names):
        raise Unreproducible("duplicate job ids across workflows: %s" % names)
    if jobs_filter:
        unknown = sorted(set(jobs_filter) - set(names))
        if unknown:
            raise Unreproducible(
                "unknown job(s) %s (known: %s)" % (",".join(unknown), ",".join(names))
            )
    wanted = (
        set(jobs_filter)
        if jobs_filter
        else (set(names) if mode == "full" else changed_areas(changed, mode))
    )
    run, skip = [], []
    rust_skip = None
    targets = targeted_crates(changed, src) if mode == "smoke" and not jobs_filter else []
    if RUST_GATE[0] and mode == "full" and not jobs_filter and "rust-backend" in names:
        if not rust_selecting(changed):
            rust_skip = "no file under the Rust paths (apps/server, tools/compare, contracts, lockfiles) changed vs base; use final/--no-cache to force"
    for wf, wfd, jid, job in alljobs:
        if jid == "rust-backend" and rust_skip and jid in wanted:
            skip.append((jid, rust_skip))
            continue
        if jid not in wanted:
            skip.append((jid, "not selected (%s)" % ("--jobs" if jobs_filter else mode)))
            continue
        why = job_skip_reason(job)
        if why:
            skip.append((jid, why))
            continue
        check_job_reproducible(jid, job)
        if job.get("needs"):
            raise Unreproducible("job %s has needs: (ordering not reproduced)" % jid)
        if job.get("if") is not None and not cond(
            job["if"],
            Ctx(
                github={"event_name": "push", "ref": "refs/heads/develop", "ref_name": "develop"},
                needs={},
                vars={},
            ),
        ):
            skip.append((jid, "job if: false on a develop push"))
            continue
        mats = expand_matrix(job.get("strategy"))
        if jid == "rust-backend" and mode == "smoke" and not jobs_filter and targets:
            tj = targeted_rust_job(job, src, targets)
            if tj:
                job, keep = tj
                mats = [m for m in mats if to_str((m or {}).get("part", "")) in keep] or mats
                skip.append(
                    (
                        "rust-backend (replay)",
                        "targeted smoke (%s): replay runs in the bundle's full run"
                        % ",".join(targets),
                    )
                )
            else:
                targets = []
        static_check_steps(job.get("steps") or [], src, "%s:%s" % (wf, jid))
        run.append((wf, wfd, jid, job, mats))
    if not run:
        raise Unreproducible("no runnable job selected")
    return {
        "run": run,
        "skip": skip,
        "targets": targets if "rust-backend" in {r[2] for r in run} else [],
    }


def release_only_parts(src):
    full = plan(src, "full", ["Cargo.lock"])["run"]
    ruled = {*SELECTABLE_JOBS, *PART_INPUTS}
    return {jid: RELEASE_ONLY.get(jid, "") for _, _, jid, _, _ in full if jid not in ruled}


DOC_EXCLUDE = (
    "docs/",
)
TOOLCHAIN_FILES = (
    "rust-toolchain",
    "rust-toolchain.toml",
    ".nvmrc",
    ".node-version",
    ".bun-version",
    ".tool-versions",
    "package.json",
    "bun.lock",
    "bunfig.toml",
    "pnpm-lock.yaml",
    "Cargo.lock",
    "Cargo.toml",
    "pnpm-workspace.yaml",
    "turbo.json",
)
ALWAYS_KEYED = (".github/",) + tuple(
    CONTRACT_PATHS
)
KEY_ENV = (
    "CI_LOCAL_BASE_URL",
    "CI_LOCAL_SKIP",
    "CI_LOCAL_TIMEOUT_SCALE",
    "SQLX_OFFLINE",
    "RUSTFLAGS",
    "CARGO_BUILD_TARGET",
    "NODE_OPTIONS",
    "TEST_POSTGRES_URL",
)


def job_inputs(jid):
    return tuple(AREAS.get(jid, ("",))) + ALWAYS_KEYED + tuple(LOCKFILES)


BROAD_PREFIXES = ("scripts/", "tools/", "spec/", "e2e/", "test/", "tests/", "fixtures/", "bin/")


def input_listing(entries, jid, whole=False):
    inc = job_inputs(jid) + BROAD_PREFIXES
    out = []
    for path, blob in entries:
        if (
            selects(
                jid, path
            )
            or os.path.basename(path) in TOOLCHAIN_FILES
            or path.startswith(".github/")
            or path.startswith("apps/server/.sqlx")
        ):
            out.append((path, blob))
            continue
        if path.startswith(DOC_EXCLUDE) or path in ("LICENSE",):
            continue
        if whole or "/" not in path or any(p == "" or path.startswith(p) for p in inc):
            out.append((path, blob))
    return sorted(out)


_TOOL_CACHE = {}


def host_toolchain():
    if "v" not in _TOOL_CACHE:
        parts = [
            PNPM_DEFAULT,
            "py" + sys.version.split()[0],
            SCCACHE[0],
            PG_POOL,
            json.dumps(PG_DEBS, sort_keys=True, default=str),
        ]
        for cmd in (
            ["node", "--version"],
            ["rustc", "--version"],
            ["cargo", "--version"],
            ["pnpm", "--version"],
        ):
            try:
                parts.append(
                    subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout.strip()
                )
            except Exception:
                parts.append("none")
        try:
            parts.append(hashlib.sha256(open(os.path.abspath(__file__), "rb").read()).hexdigest())
        except OSError:
            parts.append("nofile")
        parts += ["%s=%s" % (k, os.environ.get(k, "")) for k in KEY_ENV]
        _TOOL_CACHE["v"] = "|".join(parts)
    return _TOOL_CACHE["v"]


def cache_key(jid, entries, flavor="", toolchain=None):
    h = hashlib.sha256()
    h.update(
        ("job=%s\nflavor=%s\ntool=%s\n" % (jid, flavor, toolchain or host_toolchain())).encode()
    )
    for path, blob in input_listing(entries, jid, whole=flavor.startswith("full")):
        h.update(("%s %s\n" % (blob, path)).encode())
    return "%s-%s" % (re.sub(r"[^A-Za-z0-9_.-]", "_", jid), h.hexdigest()[:24])


def tree_entries(repo, sha):
    out = subprocess.run(
        ["git", "-C", repo, "ls-tree", "-r", "-z", sha], check=True, capture_output=True, text=True
    ).stdout
    res = []
    for rec in out.split("\0"):
        if rec:
            meta, path = rec.split("\t", 1)
            res.append((path, meta.split()[2]))
    return res


def cache_dir(cache):
    return os.path.join(cache, "green")


def cache_get(cache, key):
    try:
        return json.load(open(os.path.join(cache_dir(cache), key + ".json")))
    except (OSError, ValueError):
        return None


def cache_put(cache, key, doc):
    d = cache_dir(cache)
    os.makedirs(d, exist_ok=True)
    tmp = os.path.join(d, key + ".json.tmp%d" % os.getpid())
    json.dump(doc, open(tmp, "w"))
    os.replace(tmp, os.path.join(d, key + ".json"))


def cache_prune(cache, max_age_s=14 * 86400):
    d = cache_dir(cache)
    n = 0
    for f in os.listdir(d) if os.path.isdir(d) else []:
        p = os.path.join(d, f)
        if time.time() - os.path.getmtime(p) > max_age_s:
            os.unlink(p)
            n += 1
    return n


PART_MAX_AGE_S = 7 * 86400
PART_NEVER_READ = re.compile(
    r"^(DAILY|IDLE|BISECT|SHIP|BUNDLE|REL)-|-REL\d"
)
PART_CODE = ("rs", "mjs", "cjs", "js", "ts", "toml", "sh", "py")
PART_ROOTS = ("", "apps/", "apps/server/", "packages/", "tools/", "scripts/")
PART_ALWAYS = (".github/", ".cargo/")
PART_ALWAYS_NAMES = TOOLCHAIN_FILES + (".gitattributes", ".npmrc")


def part_rows(path, repo):
    rows = {}
    try:
        with open(path) as f:
            for ln in f:
                c = ln.rstrip("\n").split("\t")
                if (
                    not ln.startswith("#")
                    and len(c) == 3
                    and c[0] == repo
                    and c[1]
                    and c[2].split()
                ):
                    rows[c[1]] = c[2].split()
    except (OSError, UnicodeDecodeError):
        return {}
    return rows


def part_tools():
    out = ["py" + sys.version.split()[0]]
    for cmd in (
        ["ffmpeg", "-version"],
        ["vips", "--version"],
        ["cc", "--version"],
        ["ld.lld", "--version"],
    ):
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=20)
            out.append((r.stdout.splitlines() or ["none"])[0])
        except (OSError, subprocess.SubprocessError):
            out.append("none")
    with open(os.path.abspath(__file__), "rb") as f:
        out.append(hashlib.sha256(f.read()).hexdigest())
    return "|".join(out + ["%s=%s" % (k, os.environ.get(k, "")) for k in KEY_ENV])


def part_named_paths(repo, sha, dirs, files):
    if not dirs:
        return set()
    r = subprocess.run(
        ["git", "-C", repo, "grep", "-I", "-h", "-oE", "[\"'`][A-Za-z0-9_.@/-]+[\"'`]", sha, "--"]
        + [":(glob)%s**/*.%s" % (d, x) for d in dirs for x in PART_CODE],
        capture_output=True,
        text=True,
    )
    if r.returncode not in (0, 1):
        raise RuntimeError("git grep rc=%d: %s" % (r.returncode, r.stderr.strip()[-200:]))
    folders = set()
    for f in files:
        while "/" in f:
            f = f.rsplit("/", 1)[0]
            folders.add(f)
    out = set()
    for tok in set(r.stdout.splitlines()):
        tok = tok[1:-1]
        rel = "/".join(x for x in tok.split("/") if x not in ("", ".", ".."))
        if "/" not in rel and not tok.startswith("../"):
            continue
        for root in PART_ROOTS:
            if root + rel in files:
                out.add(root + rel)
            elif root + rel in folders:
                out.add(root + rel + "/")
    return out


class PartKeys:

    def __init__(self, repo, sha, base, name, rows):
        self.repo, self.sha, self.base, self.name, self.rows = repo, sha, base, name, rows
        self.tools = part_tools()
        out = subprocess.run(
            ["git", "-C", repo, "ls-tree", "-r", "-z", sha],
            check=True,
            capture_output=True,
            text=True,
        ).stdout
        self.tree = sorted(tuple(x.split("\t", 1)[::-1]) for x in out.split("\0") if x)
        self.inputs = {}

    def _inputs(self, row):
        k = None if row is None else tuple(row)
        if k not in self.inputs:
            use = self.tree
            if row is not None:
                code = [p[5:] for p in row if p.startswith("code:")]
                paths = {p[5:] if p.startswith("code:") else p for p in row}
                paths |= part_named_paths(self.repo, self.sha, code, {p for p, _ in self.tree})
                pre = tuple(p for p in paths if p.endswith("/")) + PART_ALWAYS
                use = [
                    (p, m)
                    for p, m in self.tree
                    if p in paths
                    or p.startswith(pre)
                    or p.endswith(".lock")
                    or is_lockfile(p)
                    or os.path.basename(p) in PART_ALWAYS_NAMES
                ]
            self.inputs[k] = hashlib.sha256(json.dumps(use).encode()).hexdigest()
        return self.inputs[k]

    def key(self, label, jid, definition):
        row = self.rows.get(label) or self.rows.get(jid)
        doc = [self.name, label, definition, self.tools, row]
        doc += [None if row else self.base, self._inputs(row)]
        h = hashlib.sha256(json.dumps(doc, sort_keys=True, default=str).encode()).hexdigest()
        return "%s-%s" % (slug(label), h[:24])


def part_green(doc, key, part, now=None):
    now = time.time() if now is None else now
    return (
        isinstance(doc, dict)
        and doc.get("status") == "green"
        and doc.get("key") == key
        and doc.get("part") == part
        and isinstance(doc.get("ts"), (int, float))
        and -300 <= now - doc["ts"] < PART_MAX_AGE_S
        and isinstance(doc.get("log"), str)
        and bool(doc["log"])
    )


def _part_read(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) and isinstance(d.get("ts"), (int, float)) else None
    except (OSError, ValueError):
        return None


def _part_write(path, doc):
    tmp = "%s.tmp%d" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(doc, f)
    os.replace(tmp, path)


def part_snapshot(store, repo, rows_file, read):
    green = {}
    d = os.path.join(store, repo)
    for n in sorted(os.listdir(d)) if read and os.path.isdir(d) else []:
        if not n.endswith(".json"):
            continue
        rp = os.path.join(d, n[:-5] + ".red")
        doc, red = _part_read(os.path.join(d, n)), _part_read(rp)
        if red is None and os.path.exists(rp):
            continue
        if part_green(doc, n[:-5], (doc or {}).get("part")) and not (
            red and red["ts"] >= doc["ts"]
        ):
            green[n[:-5]] = doc
    return {"read": bool(read), "repo": repo, "rows": part_rows(rows_file, repo), "green": green}


def part_store(store, repo, results, log_dir, sha, now=None):
    now = time.time() if now is None else now
    d = os.path.join(store, repo)
    for x in results:
        key = x.get("part_key")
        if not key or key != os.path.basename(key) or x.get("status") not in ("pass", "fail"):
            continue
        os.makedirs(d, exist_ok=True)
        with Locked(os.path.join(store, "lock")):
            if x["status"] == "fail":
                _part_write(os.path.join(d, key + ".red"), {"ts": now, "part": x["job"]})
                continue
            p = os.path.join(d, key + ".json")
            old = _part_read(p)
            if not x.get("log") or (old and old["ts"] >= now):
                continue
            doc = {"status": "green", "key": key, "part": x["job"], "ts": now, "sha": sha}
            doc.update(host=x.get("host", ""), seconds=x.get("seconds", 0))
            _part_write(p, dict(doc, log=os.path.join(log_dir, x["log"])))


def part_prune(store, now=None):
    now = time.time() if now is None else now
    n = 0
    if not os.path.isdir(store):
        return n
    with Locked(os.path.join(store, "lock")):
        for repo in os.listdir(store):
            d = os.path.join(store, repo)
            if not os.path.isdir(d):
                continue
            docs = {
                os.path.join(d, f): _part_read(os.path.join(d, f))
                for f in os.listdir(d)
                if f.endswith((".json", ".red"))
            }
            newest = {}
            for p, doc in docs.items():
                if doc and p.endswith(".json"):
                    newest[doc.get("part")] = max(
                        newest.get(doc.get("part"), (0, "")), (doc["ts"], p)
                    )
            keep = {p for _, p in newest.values()}
            for p, doc in docs.items():
                ts = doc["ts"] if doc else os.path.getmtime(p)
                if p not in keep and now - ts >= PART_MAX_AGE_S:
                    os.unlink(p)
                    n += 1
    return n


def part_load(path):
    try:
        with open(path) as f:
            d = json.load(f)
        if (
            isinstance(d["repo"], str)
            and isinstance(d["rows"], dict)
            and isinstance(d["green"], dict)
        ):
            return d
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return None


def ok_path(state, cid):
    return os.path.join(state, "ci-local", "%s.ok" % cid)


def last_path(state, cid):
    return os.path.join(state, "ci-local", "%s.last" % cid)


def write_last(state, cid, result, head, tree, mode, log, ts, snapshot="", base=""):
    os.makedirs(os.path.join(state, "ci-local"), exist_ok=True)
    p = last_path(state, cid)
    with open(p + ".tmp", "w") as f:
        f.write(
            "result=%s\nid=%s\nhead=%s\nsnapshot=%s\ntree=%s\nbase=%s\nmode=%s\nts=%s\nlog=%s\n"
            % (result, cid, head, snapshot, tree, base, mode, ts, log)
        )
    os.replace(p + ".tmp", p)
    LAST_RUN.clear()
    LAST_RUN.update(
        state=state, cid=cid, result=result, mode=mode, log=log, ts=ts, snapshot=snapshot, base=base
    )


LAST_RUN = {}
CARD_MERGE = re.compile(r"^(?:Merge branch '(?:refs/heads/)?|batch: merge )card/([\w.-]+)")


def _run_results(state, log):
    try:
        with open(os.path.join(os.path.dirname(os.path.abspath(state)), log, "results.json")) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def _parts_seen_by_cards(state, repo, commits):
    seen, gone, whole = set(), 0, set()
    d = os.path.join(state, "ci-local")
    for n in os.listdir(d):
        rec = read_ok(os.path.join(d, n)) if n.endswith((".ok", ".last")) else None
        if rec and rec.get("mode") in ("full", "final"):
            whole.add(rec.get("snapshot"))
        elif rec and rec.get("head") in commits and rec.get("mode") != "docs":
            results = _run_results(state, rec.get("log", "")).get("results") or []
            seen |= {x["job"] for x in results if x.get("status") in ("pass", "fail", "kept")}
            gone += not results
    store = os.path.join(d, "parts", repo)
    for n in os.listdir(store) if os.path.isdir(store) else []:
        doc = _part_read(os.path.join(store, n)) if n.endswith(".json") else None
        if doc and doc.get("sha") in commits - whole:
            seen.add(doc["part"])
    return seen, gone


def note_late_red(wt, repo, run):
    state, span = run["state"], "%s..%s" % (run["base"], run["snapshot"])
    doc = _run_results(state, run["log"])
    red = [
        x["job"]
        for x in doc.get("results") or []
        if x["status"] == "fail" and x["job"] != "screens" and not gating_pass(x)
    ]
    if not red:
        return []
    commits = set(git(wt, "rev-list", span).split())
    seen, gone = _parts_seen_by_cards(state, repo, commits | {run["snapshot"]})
    late = [j for j in red if j not in seen]
    if not late:
        return []
    cards = {}
    for ln in git(wt, "log", "--merges", "--format=%H %s", span).splitlines():
        sha, _, subject = ln.partition(" ")
        m = CARD_MERGE.match(subject)
        if m:
            files = git(wt, "diff", "--name-only", "%s^1...%s^2" % (sha, sha)).splitlines()
            cards.setdefault(m.group(1), set()).update(files)
    snap = part_load(
        os.path.join(os.path.dirname(os.path.abspath(state)), run["log"], "part-reuse.json")
    )
    rows = (snap or {}).get("rows") or {}
    path, out = os.path.join(state, "main", "LOST-MINUTES.tsv"), []
    try:
        with open(path) as f:
            old = f.read()
    except FileNotFoundError:
        old = ""
    for label in late:
        jid = label.split(" (")[0]
        declared = [p.removeprefix("code:") for p in rows.get(label) or rows.get(jid) or []]
        hit = sorted(
            c for c, fs in cards.items() if any(selects(jid, f) or reads(declared, f) for f in fs)
        )
        what = "release check %s red in the part %s" % (run["snapshot"][:9], label)
        if "\t%s\t%s\t" % (repo, what) in old:
            continue
        why = (
            "no check of its cards ran this part; its inputs were changed by " + ", ".join(hit)
            if hit
            else "no check of its cards ran this part, and no card changed its declared inputs"
        )
        why += "; %d checks left no results to read" % gone if gone else ""
        minutes = "%.0f" % (float(doc.get("seconds") or 0) / 60)
        guard = "PART_INPUTS in bin/main-ops/ci_local_core.py"
        out.append("\t".join([run["ts"][:10], minutes, repo, what, why, guard]))
    if out:
        with open(path, "a") as f:
            f.write(("" if not old or old.endswith("\n") else "\n") + "\n".join(out) + "\n")
    return out


def read_ok(path):
    d = {}
    try:
        with open(path) as f:
            for line in f:
                if "=" in line:
                    k, v = line.rstrip("\n").split("=", 1)
                    d[k] = v
    except FileNotFoundError:
        return None
    return d


DOCS_ONLY_RE = re.compile(r"(?:.*\.md|docs/.*|LICENSE[^/]*)")


def docs_only(changed, repo=None):
    if not changed or not all(DOCS_ONLY_RE.fullmatch(f) for f in changed):
        return False
    if repo:
        wf = os.path.join(repo, ".github", "workflows")
        try:
            names = [n for n in os.listdir(wf) if n.endswith((".yml", ".yaml"))]
        except OSError:
            names = []
        for n in names:
            try:
                txt = open(os.path.join(wf, n), errors="replace").read()
            except OSError:
                continue
            if any(f in txt for f in changed):
                return False
    return True


def skip_allowed(changed):
    full_paths = needs_full(changed)
    return (not full_paths), full_paths


def gate_decision(ok, tree, changed, skip_reason, last=None):
    full_paths = skip_allowed(changed)[1]
    need = "full" if full_paths else "smoke"
    if skip_reason:
        if full_paths:
            return (
                False,
                "diff touches %s: ci-local --smoke required (targeted; skip '%s' not allowed)"
                % (",".join(full_paths[:3]), skip_reason),
            )
        return True, "ci-local SKIPPED: %s (logged)" % skip_reason
    if last and last.get("tree") == tree:
        if last.get("result") != "green":
            return (
                False,
                "ci-local RED on the current tree %s: fix it (log %s)"
                % (tree[:12], last.get("log") or "?"),
            )
        if not ok or ok.get("tree") != tree:
            ok = last
    if not ok:
        return (
            False,
            "no ci-local result: autoland runs bin/main-ops/ci-local <worktree> --smoke%s before landing"
            % (" (targeted: %s)" % ",".join(full_paths[:3]) if need == "full" else ""),
        )
    if ok.get("result") != "green":
        return False, "ci-local result is not green"
    if ok.get("tree") != tree:
        return (
            False,
            "ci-local ran on tree %s, card tree is %s: rerun ci-local on the current head"
            % (ok.get("tree", "?")[:12], tree[:12]),
        )
    if ok.get("mode") == "docs":
        if docs_only(changed):
            return True, "ci-local docs green for tree %s" % tree[:12]
        return False, "ci-local mode 'docs' is only valid for a docs-only diff"
    if ok.get("mode") not in ("smoke", "gate", "full"):
        return False, "ci-local mode %r is not a gate mode (--jobs runs do not count)" % ok.get(
            "mode"
        )
    return True, "ci-local %s green for tree %s" % (ok.get("mode"), tree[:12])


def git(repo, *a, **kw):
    return subprocess.run(
        ["git", "-C", repo] + list(a), check=True, text=True, capture_output=True, **kw
    ).stdout.strip()


def _tree_of(repos, rev):
    for r in repos:
        try:
            return git(r, "rev-parse", rev + "^{tree}")
        except Exception:
            continue
    return ""


def _read_rows(path):
    try:
        ls = open(path).read().splitlines()
    except OSError:
        return []
    return [
        l.split("\t")
        for l in ls
        if l.strip() and not l.startswith("#") and not l.startswith("card\t")
    ]


def _red_results(state, root, repos, want_tree, cid=None):
    if not want_tree:
        return None
    try:
        lines = (
            open(os.path.join(state, "out", "ci-local", "summary.log"), errors="replace")
            .read()
            .splitlines()
        )
    except OSError:
        return None
    for line in reversed(lines):
        f = line.split()
        if len(f) < 6 or " RED " not in line or (cid and f[3] != cid):
            continue
        m = re.search(r" log=(\S+)", line)
        if not m:
            continue
        try:
            doc = json.load(open(os.path.join(root, m.group(1), "results.json")))
        except (OSError, ValueError):
            continue
        if _tree_of(repos, doc.get("sha", "")) != want_tree:
            continue
        failed = {x["job"] for x in doc.get("results", []) if not gating_pass(x)}
        if failed:
            return failed
    return None


def ci_exception(cid, repo, tip, base, state):
    root = os.path.dirname(os.path.abspath(state))
    row = next(
        (
            r
            for r in _read_rows(os.path.join(state, "rules", "CI-EXCEPTIONS.tsv"))
            if len(r) >= 3 and r[0] == cid
        ),
        None,
    )
    if not row:
        return False, "no CI exception row for %s" % cid, "", ""
    gates = {g.strip() for g in row[1].split(",") if g.strip()}
    order = row[2].strip()
    if (
        not order
        or "/" in order
        or not os.path.isfile(os.path.join(root, "private", "orders", order))
    ):
        return False, "CI exception order file %r missing under private/orders/" % order, "", ""
    repos = [repo, root]
    fails = _red_results(state, root, repos, _tree_of([repo], tip), cid)
    if not fails:
        return False, "no recorded RED ci-local result for %s on this tree" % cid, "", ""
    if not fails <= gates:
        return (
            False,
            "failed jobs %s not all in exception gates %s"
            % (",".join(sorted(fails)), ",".join(sorted(gates))),
            "",
            "",
        )
    base_fails = _red_results(state, root, repos, _tree_of([repo], base))
    if base_fails is None:
        return (
            False,
            "no recorded RED ci-local result for the base tree: cannot show %s red on base"
            % ",".join(sorted(fails)),
            "",
            "",
        )
    if not fails <= base_fails:
        return (
            False,
            "job(s) %s not red on base (base red: %s)"
            % (",".join(sorted(fails - base_fails)), ",".join(sorted(base_fails))),
            "",
            "",
        )
    g = ",".join(sorted(fails))
    return True, "CI-EXCEPTION %s gates=%s order=%s" % (cid, g, order), g, order


def ddd_gate(main_repo, wt, base, head):
    return 0


def card_changed_files(repo, tip):

    def ok(*a):
        r = subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True)
        return r.returncode == 0, r.stdout.strip()

    base = None
    has_o = ok("rev-parse", "-q", "--verify", "refs/remotes/origin/develop")[0]
    has_l = ok("rev-parse", "-q", "--verify", "refs/heads/develop")[0]
    if (
        has_o
        and has_l
        and ok("merge-base", "--is-ancestor", "refs/remotes/origin/develop", "refs/heads/develop")[
            0
        ]
    ):
        base = "refs/heads/develop"
    elif has_o:
        base = "refs/remotes/origin/develop"
    elif has_l:
        base = "refs/heads/develop"
    else:
        base = "HEAD"
    good, mb = ok("merge-base", base, tip)
    if not good or not mb:
        return None
    good, out = ok("diff", "--name-only", mb, tip)
    return [f for f in out.splitlines() if f] if good else None


def batch_decision(repo, ok, tip, tree):
    bid, prefix, ptree, ctip = (
        ok.get("batch"),
        ok.get("prefix", ""),
        ok.get("tree", ""),
        ok.get("card_tip", ""),
    )
    if ok.get("result") != "green":
        return False, "batch %s stamp is not green" % bid

    def g(*a):
        r = subprocess.run(["git", "-C", repo] + list(a), capture_output=True, text=True)
        return r.returncode, r.stdout.strip()

    rc, real = g("rev-parse", "--verify", "-q", prefix + "^{tree}")
    if rc or not prefix or real != ptree:
        return (
            False,
            "batch %s stamp refused: prefix %s has tree %s, stamp says %s (tampered or gone)"
            % (
                bid,
                prefix[:12] or "?",
                (real or "?")[:12],
                ptree[:12] or "?",
            ),
        )
    if not ctip or g("merge-base", "--is-ancestor", ctip, prefix)[0]:
        return False, "batch %s stamp refused: card tip %s is not in the batch prefix %s" % (
            bid,
            ctip[:12] or "?",
            prefix[:12],
        )
    if tree == ptree:
        return True, "ci-local batch %s green for the batch prefix tree %s (run %s)" % (
            bid,
            tree[:12],
            ok.get("batch_run", "?"),
        )
    if tip == ctip:
        own = set(g("diff", "--name-only", prefix + "^1", prefix)[1].splitlines())
        extra = set(g("diff", "--name-only", tip, prefix)[1].splitlines())
        both = sorted(f for f in own & extra if f)
        if not both:
            return (
                True,
                "ci-local batch %s green, carry: tip %s = stamped card tip, prefix %s differs only off the card's files"
                % (
                    bid,
                    tip[:12],
                    ptree[:12],
                ),
            )
        return False, (
            "ci-local ran on tree %s, card tree is %s: batch %s carry refused (prefix differs on the card's own %s): "
            "merge the base into the card" % (ptree[:12], tree[:12], bid, ",".join(both[:3]))
        )
    return False, (
        "ci-local ran on tree %s, card tree is %s: rerun ci-local on the current head (batch %s stamp is for card tip %s)"
        % (ptree[:12], tree[:12], bid, ctip[:12])
    )


def cmd_gate(a):
    tree = git(a.repo, "rev-parse", a.tip + "^{tree}")
    changed = card_changed_files(a.repo, a.tip)
    if changed is None:
        changed = [f for f in git(a.repo, "diff", "--name-only", a.base, a.tip).splitlines() if f]
    skip = os.environ.get("CI_LOCAL_SKIP", "").strip()
    okd = read_ok(ok_path(a.state, a.id))
    if okd and okd.get("batch") and not skip:
        ok, msg = batch_decision(a.repo, okd, a.tip, tree)
    else:
        ok, msg = gate_decision(
            okd,
            tree,
            changed,
            skip,
            read_ok(last_path(a.state, a.id)),
        )
    if skip:
        d = os.path.join(a.state, "out", "ci-local")
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, "skips.log"), "a") as f:
            f.write(
                "%s %s tip=%s reason=%s\n"
                % (now_local(), a.id, a.tip[:12], skip.replace("\n", " "))
            )
    if not ok and not skip:
        eok, emsg, egates, eorder = ci_exception(a.id, a.repo, a.tip, a.base, a.state)
        if eok:
            d = os.path.join(a.state, "out", "ci-local")
            os.makedirs(d, exist_ok=True)
            with open(os.path.join(d, "exceptions.log"), "a") as f:
                f.write(
                    "%s %s tip=%s gates=%s order=%s\n"
                    % (now_local(), a.id, a.tip[:12], egates, eorder)
                )
            print(emsg)
            print("OK ci-local exception for %s (was: %s)" % (a.id, msg))
            return 0
        msg += " | exception refused: " + emsg
    print(("OK " if ok else "FAIL %s: " % a.id) + msg)
    return 0 if ok else 1


def now_local():
    try:
        from zoneinfo import ZoneInfo

        return datetime.datetime.now(ZoneInfo(os.environ.get("TZ") or "UTC")).strftime("%Y-%m-%d %H:%M:%S %Z")
    except Exception:
        return datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    return h.hexdigest()


def fetch(url, dest):
    tmp = dest + ".part"
    with urllib.request.urlopen(url, timeout=300) as r, open(tmp, "wb") as f:
        shutil.copyfileobj(r, f)
    os.replace(tmp, dest)


class Locked:
    def __init__(self, path):
        self.path = path

    def __enter__(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        self.f = open(self.path, "a")
        fcntl.flock(self.f, fcntl.LOCK_EX)
        return self

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


class Tools:

    def __init__(self, cache, log):
        self.cache, self.log = cache, log

    def node(self, version):
        version = version.strip().lstrip("v")
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise Unreproducible("node version %r is not exact x.y.z" % version)
        d = os.path.join(self.cache, "node", version)
        with Locked(os.path.join(self.cache, "locks", "node-%s" % version)):
            if not os.path.exists(os.path.join(d, "bin", "node")):
                name = "node-v%s-linux-x64.tar.xz" % version
                tmp = tempfile.mkdtemp(dir=os.path.join(self.cache, "tmp"))
                try:
                    fetch("%s/v%s/SHASUMS256.txt" % (NODE_DIST, version), tmp + "/SHASUMS256.txt")
                    want = [
                        l.split()[0]
                        for l in open(tmp + "/SHASUMS256.txt")
                        if l.strip().endswith(" " + name)
                    ]
                    fetch("%s/v%s/%s" % (NODE_DIST, version, name), tmp + "/" + name)
                    if not want or sha256_file(tmp + "/" + name) != want[0]:
                        raise RuntimeError("node %s checksum mismatch" % version)
                    os.makedirs(tmp + "/x")
                    subprocess.run(
                        ["tar", "-xJf", tmp + "/" + name, "-C", tmp + "/x", "--strip-components=1"],
                        check=True,
                    )
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    os.replace(tmp + "/x", d)
                    self.log("installed node %s" % version)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        return os.path.join(d, "bin")

    def bun(self, version):
        version = to_str(version).strip().lstrip("v")
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise Unreproducible("bun version %r is not exact x.y.z" % version)
        d = os.path.join(self.cache, "bun", version)
        with Locked(os.path.join(self.cache, "locks", "bun-%s" % version)):
            if not os.path.exists(os.path.join(d, "bin", "bun")):
                base = "https://github.com/oven-sh/bun/releases/download/bun-v%s" % version
                name = "bun-linux-x64.zip"
                tmp = tempfile.mkdtemp(dir=os.path.join(self.cache, "tmp"))
                try:
                    fetch(base + "/SHASUMS256.txt", tmp + "/SHASUMS256.txt")
                    want = [
                        l.split()[0]
                        for l in open(tmp + "/SHASUMS256.txt")
                        if l.strip().endswith(" " + name)
                    ]
                    fetch(base + "/" + name, tmp + "/" + name)
                    if not want or sha256_file(tmp + "/" + name) != want[0]:
                        raise RuntimeError("bun %s checksum mismatch" % version)
                    import zipfile

                    os.makedirs(tmp + "/x/bin")
                    with zipfile.ZipFile(tmp + "/" + name) as z:
                        with (
                            z.open("bun-linux-x64/bun") as src,
                            open(tmp + "/x/bin/bun", "wb") as dst,
                        ):
                            shutil.copyfileobj(src, dst)
                    os.chmod(tmp + "/x/bin/bun", 0o755)
                    os.symlink("bun", tmp + "/x/bin/bunx")
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    os.replace(tmp + "/x", d)
                    self.log("installed bun %s" % version)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        return os.path.join(d, "bin")

    def pnpm(self, version, node_bin):
        version = to_str(version).strip()
        if not re.fullmatch(r"\d+\.\d+\.\d+", version):
            raise Unreproducible("pnpm version %r is not exact" % version)
        d = os.path.join(self.cache, "pnpm", version)
        with Locked(os.path.join(self.cache, "locks", "pnpm-%s" % version)):
            if not os.path.exists(os.path.join(d, "bin", "pnpm")):
                tmp = tempfile.mkdtemp(dir=os.path.join(self.cache, "tmp"))
                env = {
                    "PATH": node_bin + ":/usr/bin:/bin",
                    "HOME": os.path.join(self.cache, "home"),
                    "npm_config_cache": os.path.join(self.cache, "npm-cache"),
                }
                try:
                    subprocess.run(
                        [node_bin + "/npm", "install", "-g", "--prefix", tmp, "pnpm@" + version],
                        check=True,
                        env=env,
                        capture_output=True,
                    )
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    os.replace(tmp, d)
                    self.log("installed pnpm %s" % version)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        return os.path.join(d, "bin")

    def sccache(self):
        version, url = SCCACHE
        d = os.path.join(self.cache, "sccache", version)
        with Locked(os.path.join(self.cache, "locks", "sccache")):
            if not os.path.exists(d + "/sccache"):
                tmp = tempfile.mkdtemp(dir=os.path.join(self.cache, "tmp"))
                try:
                    fetch(url, tmp + "/s.tgz")
                    fetch(url + ".sha256", tmp + "/s.sha")
                    if open(tmp + "/s.sha").read().split()[0] != sha256_file(tmp + "/s.tgz"):
                        raise RuntimeError("sccache checksum mismatch")
                    subprocess.run(["tar", "-xzf", tmp + "/s.tgz", "-C", tmp], check=True)
                    os.makedirs(tmp + "/out")
                    found = [
                        os.path.join(r, "sccache") for r, _, fs in os.walk(tmp) if "sccache" in fs
                    ]
                    shutil.copy2(found[0], tmp + "/out/sccache")
                    os.makedirs(os.path.dirname(d), exist_ok=True)
                    os.replace(tmp + "/out", d)
                    self.log("installed sccache %s" % version)
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        return d

    def postgres(self):
        d = os.path.join(self.cache, "pg18")
        with Locked(os.path.join(self.cache, "locks", "pg18")):
            if not os.path.exists(d + "/wrap/pg_ctl"):
                tmp = tempfile.mkdtemp(dir=os.path.join(self.cache, "tmp"))
                try:
                    debs = os.path.join(self.cache, "debs")
                    os.makedirs(debs, exist_ok=True)
                    if not PG_DEBS:
                        raise Unreproducible('no PostgreSQL packages pinned: set CI_LOCAL_PG_DEBS')
                    for name, want in PG_DEBS.items():
                        p = os.path.join(debs, name)
                        if not os.path.exists(p):
                            fetch(PG_POOL + name, p)
                        if sha256_file(p) != want:
                            os.unlink(p)
                            raise RuntimeError("%s checksum mismatch" % name)
                        subprocess.run(["dpkg-deb", "-x", p, tmp + "/root"], check=True)
                    real = tmp + "/root/usr/lib/postgresql/18/bin"
                    os.makedirs(tmp + "/wrap")
                    final = d + "/root"
                    for b in os.listdir(real):
                        w = os.path.join(tmp, "wrap", b)
                        with open(w, "w") as f:
                            f.write(
                                "#!/bin/sh\nLD_LIBRARY_PATH=%s/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH} "
                                'exec %s/usr/lib/postgresql/18/bin/%s "$@"\n' % (final, final, b)
                            )
                        os.chmod(w, 0o755)
                    shutil.rmtree(d, ignore_errors=True)
                    os.makedirs(d)
                    os.replace(tmp + "/root", final)
                    os.replace(tmp + "/wrap", d + "/wrap")
                    self.log("installed postgres 18 userspace")
                finally:
                    shutil.rmtree(tmp, ignore_errors=True)
        return d + "/wrap"


def free_port():
    for _ in range(200):
        s = socket.socket()
        try:
            s.bind(("127.0.0.1", 0))
            p = s.getsockname()[1]
        finally:
            s.close()
        if p >= 32768:
            return p
    raise RuntimeError("no free ephemeral port")


class Postgres:
    def __init__(self, bindir, root, log):
        self.bindir, self.root, self.log = bindir, root, log
        self.port = None

    def start(self):
        data, sock = os.path.join(self.root, "data"), os.path.join(self.root, "sock")
        os.makedirs(sock, exist_ok=True)
        subprocess.run(
            [
                self.bindir + "/initdb",
                "-D",
                data,
                "-U",
                "postgres",
                "--auth=trust",
                "--no-locale",
                "-E",
                "UTF8",
                "--nosync",
            ],
            check=True,
            capture_output=True,
        )
        self.port = free_port()
        opts = (
            "-h 127.0.0.1 -p %d -k %s -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c jit=off "
            "-c max_connections=500 -c shared_buffers=256MB" % (self.port, sock)
        )
        subprocess.run(
            [
                self.bindir + "/pg_ctl",
                "-D",
                data,
                "-l",
                os.path.join(self.root, "postgres.log"),
                "-w",
                "-t",
                "60",
                "-o",
                opts,
                "start",
            ],
            check=True,
            capture_output=True,
        )
        self.log("postgres 18 on 127.0.0.1:%d" % self.port)
        return "postgres://postgres@127.0.0.1:%d/postgres" % self.port

    def stop(self):
        data = os.path.join(self.root, "data")
        if os.path.exists(data + "/postmaster.pid"):
            subprocess.run(
                [self.bindir + "/pg_ctl", "-D", data, "-m", "immediate", "-w", "stop"],
                capture_output=True,
            )


SCOPE_STOP_S = 5
_NOTES = {}
_NOTES_LOCK = threading.RLock()
_ENDING = [False]


def proc_start(pid):
    try:
        with open("/proc/%d/stat" % pid) as f:
            st = f.read().rsplit(")", 1)[1].split()
        with open("/proc/sys/kernel/random/boot_id") as f:
            return "" if st[0] in "ZX" else "%s:%s" % (f.read().strip(), st[19])
    except (OSError, IndexError):
        return ""


def signal_exact(pid, start, sig):
    try:
        fd = os.pidfd_open(pid)
    except OSError:
        return False
    try:
        if not start or proc_start(pid) != start:
            return False
        signal.pidfd_send_signal(fd, sig)
        return True
    except OSError:
        return False
    finally:
        os.close(fd)


def run_databases(dirs):
    roots = tuple(os.path.realpath(d) + "/" for d in dirs if d)
    out = {}
    for e in os.listdir("/proc") if roots else ():
        if not e.isdigit():
            continue
        try:
            exe = os.readlink("/proc/%s/exe" % e).removesuffix(" (deleted)")
            if os.path.basename(exe) != "postgres":
                continue
            if not os.readlink("/proc/%s/cwd" % e).startswith(roots):
                continue
            start = proc_start(int(e))
            with open("/proc/%s/stat" % e) as f:
                ppid = int(f.read().rsplit(")", 1)[1].split()[1])
        except (OSError, IndexError, ValueError):
            continue
        if start:
            out[int(e)] = (start, ppid)
    return out


def stop_databases(dirs):
    dbs = run_databases(dirs)
    for pid, (start, ppid) in dbs.items():
        if ppid not in dbs:
            signal_exact(pid, start, signal.SIGQUIT)
    for sig, wait in ((None, 3), (signal.SIGKILL, 2)):
        end = time.time() + wait
        while dbs:
            if sig:
                for pid, (start, _) in dbs.items():
                    signal_exact(pid, start, sig)
            time.sleep(0.05)
            dbs = run_databases(dirs)
            if time.time() > end:
                break
    return not dbs


def _sysctl(*args, timeout=20):
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
    return subprocess.run(
        ["systemctl", "--user", *args],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
        env=env,
        timeout=timeout,
    )


def _unit(unit):
    r = _sysctl("show", unit, "-p", "LoadState,ActiveState,Description,ExecStart", timeout=10)
    if r.returncode != 0:
        raise OSError("systemctl show %s: %s" % (unit, r.stderr.strip()[-200:]))
    return dict(x.split("=", 1) for x in r.stdout.splitlines() if "=" in x)


def _unit_gone(u):
    return u.get("LoadState") == "not-found" or u.get("ActiveState") in ("inactive", "failed")


def _await_unit(unit, max_s):
    end = time.time() + max_s
    try:
        while not _ENDING[0] and time.time() < end and not _unit_gone(_unit(unit)):
            time.sleep(0.2)
    except (OSError, subprocess.SubprocessError):
        pass


def runs_dir():
    return os.path.join(HOST_MAIN_CACHE, "runs")


def scope_label(run):
    return "ci-local run %s driver %d %s" % (run, os.getpid(), proc_start(os.getpid()))


def note_part(kind, run, **what):
    note = dict(what, kind=kind, run=run, pid=os.getpid(), start=proc_start(os.getpid()))
    path = os.path.join(runs_dir(), "%s.%d.%s.json" % (run, os.getpid(), kind))
    note["path"] = path
    with _NOTES_LOCK:
        _NOTES[path] = note
    try:
        os.makedirs(runs_dir(), exist_ok=True)
        with open(path + ".tmp", "w") as f:
            json.dump(note, f)
        os.replace(path + ".tmp", path)
    except OSError as e:
        print("ci-local: WARN no note for %s of %s: %r" % (kind, run, e), flush=True)
    return note


def _end_scope(note):
    unit = note["unit"]
    done = True
    if valid_scratch(note["scratch"]):
        shm = os.path.join(SHM, "cilocal-" + os.path.basename(note["scratch"]))
        done = stop_databases([note["scratch"], shm])
    u = _unit(unit)
    if _unit_gone(u) or u.get("Description") != note["label"]:
        return done
    _sysctl("stop", unit)
    return _unit_gone(_unit(unit)) and done


def _end_mac(note):
    u = _unit(note["unit"])
    if _unit_gone(u) or note["co"] not in re.split(r"[\s;]+", u.get("ExecStart", "")):
        return True
    if u.get("ActiveState") != "deactivating":
        print("ci-local: Mac job %s given back (its run has ended)" % note["unit"], flush=True)
        _sysctl("stop", "--no-block", note["unit"])
    return False


def end_part(note):
    try:
        done = (_end_scope if note["kind"] == "scope" else _end_mac)(note)
        if done:
            with _NOTES_LOCK:
                _NOTES.pop(note["path"], None)
            if os.path.exists(note["path"]):
                os.unlink(note["path"])
        return done
    except Exception as e:
        print("ci-local: WARN could not end %s: %r" % (note.get("unit"), e), flush=True)
        return False


def end_own_parts():
    with _NOTES_LOCK:
        _ENDING[0] = True
        notes = list(_NOTES.values())
    for note in notes:
        end_part(note)


_NOTE_UNIT = {
    "scope": re.compile(r"^run-cilocal-[A-Za-z0-9_-]+\.scope$"),
    "mac": re.compile(r"^mdaai-bg-[A-Za-z0-9_.-]+-iosvec$"),
}


def clean_dead_runs():
    cleaned = []
    try:
        names = sorted(x for x in os.listdir(runs_dir()) if x.endswith(".json"))
    except OSError:
        return cleaned
    for n in names:
        path = os.path.join(runs_dir(), n)
        try:
            with open(path) as f:
                note = json.load(f)
            if proc_start(note["pid"]) == note["start"]:
                continue
            note["path"] = path
            if not _NOTE_UNIT[note["kind"]].match(note["unit"]):
                raise ValueError("unit %r" % note["unit"])
            if not end_part(note):
                continue
            co = note.get("co", "")
            if os.path.basename(co).startswith("ci-local-iosvec-"):
                shutil.rmtree(co, ignore_errors=True)
            cleaned.append(note["run"])
            print("ci-local: cleaned up after killed run %s (%s)" % (note["run"], note["unit"]))
        except FileNotFoundError:
            continue
        except Exception as e:
            print("ci-local: WARN bad run note %s: %r" % (path, e), flush=True)
    return cleaned


def parse_env_file(path):
    out = {}
    if not os.path.exists(path):
        return out
    lines = open(path, encoding="utf-8", errors="replace").read().split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        if not line.strip():
            continue
        m = re.match(r"^([^=<]+)<<(.+)$", line)
        if m and ("=" not in line or line.index("<<") < line.index("=")):
            name, delim, buf = m.group(1), m.group(2), []
            while i < len(lines) and lines[i] != delim:
                buf.append(lines[i])
                i += 1
            i += 1
            out[name] = "\n".join(buf)
        elif "=" in line:
            k, v = line.split("=", 1)
            out[k] = v
    return out


def cgroup_dir():
    try:
        with open("/proc/self/cgroup") as f:
            for line in f:
                if line.startswith("0::"):
                    p = "/sys/fs/cgroup" + line.split(":", 2)[2].strip()
                    return p if os.path.isdir(p) else None
    except OSError:
        pass
    return None


def read_cgroup_mem(cg, fname):
    if not cg:
        return 0
    try:
        with open(os.path.join(cg, fname)) as f:
            v = f.read().strip()
        return int(v) if v.isdigit() else 0
    except OSError:
        return 0


def held_mem(cg):
    try:
        with open(os.path.join(cg or "/none", "memory.stat")) as f:
            rows = dict(ln.split() for ln in f)
        return sum(int(rows.get(k, 0)) for k in ("anon", "shmem", "kernel"))
    except (OSError, ValueError):
        return 0


def _disk_gb(path):
    r = subprocess.run(["du", "-skx", path], capture_output=True, text=True)
    return float((r.stdout.split() or ["0"])[0]) / 2**20


def trim_build_folders(cache, disk, log, stays, keep=None, dry_run=False):
    slots = [os.path.join(cache, "ws", "rust-backend.%d" % n) for n in range(8)]
    slots = [(w, os.path.join(disk, _ws_slot_hash(w))) for w in slots]
    slots = [x for x in slots if x[1] != keep and os.path.isdir(x[1] + "/target")]
    gone = []
    for ws, d in sorted(slots, key=lambda x: os.path.getmtime(x[1])):
        if stays(d, gone):
            continue
        os.makedirs(os.path.dirname(ws), exist_ok=True)
        with open(ws + ".lock", "a") as f:
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                continue
            log(
                "over the limit or disk short of room: build folder %s %s, no run holds it"
                % (d, "WOULD go" if dry_run else "removed")
            )
            if not dry_run:
                shutil.rmtree(d + "/target")
        gone.append(d)
    return gone


def trim_cards_disk(disk, cache=None, log=print, dry_run=False, free=None):
    top = cache_limit(disk, "max", float("inf"))
    size = {}
    for n in os.listdir(disk):
        size[os.path.join(disk, n)] = _disk_gb(os.path.join(disk, n))
    before = sum(size.values())
    free = free or (lambda: shutil.disk_usage(disk).free / 2.0**30)

    big = trim_build_folders(
        cache or CACHE, disk, log, lambda d, _: size.get(d, 0) <= HOST_C_DISK_TARGET_GB, dry_run=dry_run
    )

    def stays(d, gone):
        freed = sum(size.get(x, 0) for x in big + gone)
        room = free() + (freed if dry_run else 0)
        return d in big or (before - freed <= top and room >= HOST_C_DISK_ROOM_GB)

    done = big + trim_build_folders(cache or CACHE, disk, log, stays, dry_run=dry_run)
    return before, before - sum(size.get(x, 0) for x in done)


def shopapp_target(cache, digest, log, disk=None, links=None, free=None):
    disk, links = disk or HOST_C_CARDS_DISK, links or HOST_C_LINKS
    free = free or (lambda: shutil.disk_usage(disk).free / 2.0**30)
    if not os.path.isdir(os.path.dirname(disk)):
        return None
    os.makedirs(disk, exist_ok=True)
    tgt = os.path.join(tool_cache_path(cache), "shopapp-rust", digest, "target")
    dst = os.path.join(disk, digest, "target")
    if os.path.isdir(dst) and _disk_gb(dst) > HOST_C_DISK_TARGET_GB:
        log("build folder %s is above %d GB on disk: starts empty" % (digest, HOST_C_DISK_TARGET_GB))
        shutil.rmtree(dst)
    trim_build_folders(cache, disk, log, lambda *_: free() >= HOST_C_DISK_ROOM_GB, os.path.dirname(dst))
    if free() < HOST_C_DISK_ROOM_GB:
        raise OSError(
            errno.ENOSPC,
            "No space left on device: %.0f GB free for build folders, %.0f needed"
            % (free(), HOST_C_DISK_ROOM_GB),
            disk,
        )
    if os.path.isdir(tgt) and not os.path.islink(tgt):
        if os.listdir(tgt) and not os.path.isdir(dst):
            log("build folder %s moves from memory to disk" % digest)
            shutil.rmtree(dst + ".new", ignore_errors=True)
            shutil.copytree(tgt, dst + ".new", symlinks=True)
            os.rename(dst + ".new", dst)
        shutil.rmtree(tgt)
    os.makedirs(dst, exist_ok=True)
    os.makedirs(os.path.dirname(tgt), exist_ok=True)
    os.utime(os.path.join(disk, digest))
    if not os.path.islink(tgt) or os.readlink(tgt) != dst:
        if os.path.islink(tgt):
            os.unlink(tgt)
        os.symlink(dst, tgt)
    row = "%s\t%s\n" % (tgt, dst)
    with open(links, "a+") as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        f.seek(0)
        if row not in f.readlines():
            f.write(row)
    return dst


def seed_sqlx_tools(slot_tools, user_cargo="/home/user/.cargo"):
    if os.path.exists(os.path.join(slot_tools, "bin", "cargo-sqlx")):
        return
    b1 = os.path.join(user_cargo, "bin", "cargo-sqlx")
    b2 = os.path.join(user_cargo, "bin", "sqlx")
    c2 = os.path.join(user_cargo, ".crates2.json")
    if not (os.path.exists(b1) and os.path.exists(b2) and os.path.exists(c2)):
        return
    try:
        v = subprocess.run(
            [b2, "--version"], capture_output=True, text=True, timeout=5
        ).stdout.strip()
        if v != "sqlx-cli 0.8.6":
            return
        d = json.load(open(c2))
        ks = [k for k in d.get("installs", {}) if k.startswith("sqlx-cli 0.8.6 ")]
        if not ks:
            return
        os.makedirs(os.path.join(slot_tools, "bin"), exist_ok=True)
        shutil.copy2(b1, os.path.join(slot_tools, "bin", "cargo-sqlx"))
        shutil.copy2(b2, os.path.join(slot_tools, "bin", "sqlx"))
        json.dump(
            {"installs": {ks[0]: d["installs"][ks[0]]}},
            open(os.path.join(slot_tools, ".crates2.json"), "w"),
        )
        with open(os.path.join(slot_tools, ".crates.toml"), "w") as f:
            f.write('[v1]\n"%s" = ["cargo-sqlx", "sqlx"]\n' % ks[0])
    except Exception:
        pass


def _sccache_ensure_path():
    for p in (
        os.path.join(os.path.dirname(os.path.realpath(__file__)), "sccache-ensure.sh"),
        "/opt/mdaai/hq/bin/main-ops/sccache-ensure.sh",
    ):
        if os.path.exists(p):
            return p
    return None


def _sccache_nums(var, default):
    try:
        v = [float(x) for x in os.environ.get(var, default).split(",") if x.strip()]
    except ValueError:
        v = []
    return v or [float(x) for x in default.split(",")]


def _sccache_warm(se, env, log=None):
    tos = _sccache_nums("CI_LOCAL_SCCACHE_TIMEOUTS", "15,45,90")
    bo = _sccache_nums("CI_LOCAL_SCCACHE_BACKOFF", "2,5")
    for i, to in enumerate(tos):
        try:
            subprocess.run([se], env=env, timeout=to, check=False)
            return True
        except (subprocess.TimeoutExpired, OSError):
            if i + 1 < len(tos):
                time.sleep(bo[min(i, len(bo) - 1)])
    env["RUSTC_WRAPPER"] = ""
    msg = (
        "ci-local: WARN sccache-ensure timed out %d times; running job without sccache (slower)"
        % len(tos)
    )
    try:
        if log is not None:
            try:
                log.write((msg + "\n").encode())
            except TypeError:
                log.write(msg + "\n")
            log.flush()
        else:
            print(msg, file=sys.stderr)
    except Exception:
        pass
    return False


def _apply_sccache_env(env, shim_dir):
    se = _sccache_ensure_path()
    if not se:
        return None
    if shim_dir:
        if not os.path.exists(os.path.join(shim_dir, "sccache")):
            try:
                subprocess.run([se, "--shim-dir", shim_dir], timeout=10, check=False)
            except (subprocess.TimeoutExpired, OSError):
                env["RUSTC_WRAPPER"] = ""
                shim_dir = None
    if shim_dir:
        cur_path = env.get("PATH", "")
        if shim_dir not in cur_path.split(":"):
            env["PATH"] = shim_dir + (":" + cur_path if cur_path else "")
    rw = env.get("RUSTC_WRAPPER")
    if rw != "":
        if rw and os.path.basename(rw) == "sccache" and os.path.sep in rw:
            env.setdefault("SCCACHE_BIN", rw)
        if rw is None or os.path.basename(rw) == "sccache":
            env["RUSTC_WRAPPER"] = se
    return se


PEAK_RUN_GB = 15
CHECKOUT_KEEP_MIN = 6
CHECKOUT_BUDGET_GB = 12
CHECKOUT_IDLE_S = (
    2 * 3600
)


def tmpfs_free_gb(path=ROOT):
    try:
        return shutil.disk_usage(path).free / float(1 << 30)
    except OSError:
        return None


def _dir_gb(path):
    try:
        r = subprocess.run(["du", "-sk", path], capture_output=True, text=True, timeout=120)
        return int(r.stdout.split()[0]) / float(1 << 20)
    except Exception:
        return 0.0


def _dir_live(path):
    try:
        return subprocess.run(["fuser", "-s", path], timeout=60).returncode == 0
    except Exception:
        return True


def _evict_tree(path, ignore_errors=True):
    gone = path + ".evicting"
    try:
        shutil.rmtree(gone, ignore_errors=True)
        os.rename(path, gone)
    except OSError:
        gone = path
    shutil.rmtree(gone, ignore_errors=ignore_errors)
    return not os.path.exists(gone)


def trim_checkouts(
    cache,
    free_gb,
    need_gb=PEAK_RUN_GB,
    budget_gb=CHECKOUT_BUDGET_GB,
    du=_dir_gb,
    live=_dir_live,
    now=None,
    rm=_evict_tree,
):
    base = os.path.join(cache, "home", ".cache", "shopapp-android", "checkouts")
    now = time.time() if now is None else now
    try:
        ents = [
            (os.path.getmtime(os.path.join(base, d)), d)
            for d in os.listdir(base)
            if os.path.isdir(os.path.join(base, d))
        ]
    except OSError:
        return []
    ents.sort(reverse=True)
    sizes = {d: du(os.path.join(base, d)) for _, d in ents}
    total = sum(sizes.values())
    removed = []
    for mt, d in reversed(ents[CHECKOUT_KEEP_MIN:]):
        if total <= budget_gb and free_gb >= need_gb:
            break
        if now - mt < CHECKOUT_IDLE_S or live(os.path.join(base, d)):
            continue
        if rm(os.path.join(base, d), ignore_errors=True) is False:
            continue
        total -= sizes[d]
        free_gb += sizes[d]
        removed.append(d)
    return removed


TOOLCACHE_DIR = "toolcache"
LEGACY_TOOLCACHE_DIR = (
    "tc"
)
CACHE_CAP_GB = 30.0


def cache_cap(cache, tight=False):
    if os.environ.get("CI_LOCAL_CACHE_CAP_GB"):
        return float(os.environ["CI_LOCAL_CACHE_CAP_GB"])
    cap = cache_limit(cache, "max", CACHE_CAP_GB)
    return min(cap, cache_limit(cache, "full", cap)) if tight else cap


GRADLE_RO_DIRNAME = (
    "gradle-ro-cache"
)


def gradle_ro_dir():
    return os.environ.get("CI_LOCAL_GRADLE_RO_DIR") or os.path.join(
        os.path.expanduser("~"), GRADLE_RO_DIRNAME
    )


def gradle_ro_env(jid, ro_dir=None):
    ro_dir = ro_dir or gradle_ro_dir()
    if jid != "android-unit":
        return {}
    try:
        if os.listdir(os.path.join(ro_dir, "modules-2", "files-2.1")):
            return {"GRADLE_RO_DEP_CACHE": ro_dir}
    except OSError:
        pass
    return {}


GRADLE_MIRROR_INIT = """// ci-local only: CI_LOCAL_MAVEN_MIRROR names a mirror to try before Maven Central.
// Installed into GRADLE_USER_HOME/init.d for the Android unit job; the build files of the project stay as they are.
def mirrorUrl = '@MIRROR@'
def centralHosts = ['https://repo.maven.apache.org/maven2', 'https://repo1.maven.org/maven2']
def withMirror = { repos ->
    def hasCentral = repos.any { r -> r instanceof MavenArtifactRepository && centralHosts.any { h -> r.url.toString().startsWith(h) } }
    def hasMirror = repos.any { r -> r.name == 'ciLocalCentralMirror' }
    if (hasCentral && !hasMirror) {
        def m = repos.maven { url = mirrorUrl; name = 'ciLocalCentralMirror' }
        repos.remove(m)
        repos.addFirst(m)
    }
}
settingsEvaluated { s ->
    withMirror(s.pluginManagement.repositories)
    withMirror(s.dependencyResolutionManagement.repositories)
}
allprojects {
    buildscript { withMirror(repositories) }
    afterEvaluate { withMirror(repositories) }
}
"""


def gradle_mirror_install(jid, env):
    guh = env.get("GRADLE_USER_HOME")
    if jid != "android-unit" or not guh:
        return None
    d = os.path.join(guh, "init.d")
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, "ci-local-central-mirror.init.gradle")
    with open(path, "w") as f:
        f.write(GRADLE_MIRROR_INIT.replace("@MIRROR@", os.environ.get("CI_LOCAL_MAVEN_MIRROR") or "https://repo.maven.apache.org/maven2/"))
    return path


def _gradle_ro_tool():
    return os.environ.get("CI_LOCAL_GRADLE_RO_TOOL") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "gradle-ro-cache"
    )


def gradle_ro_prime_hook(jid, env, logf, ro_dir=None):
    guh = env.get("GRADLE_USER_HOME")
    if jid != "android-unit" or not guh or os.path.exists(os.path.join(guh, "caches", "modules-2")):
        return
    try:
        r = subprocess.run(
            [_gradle_ro_tool(), "prime", "--from", ro_dir or gradle_ro_dir(), "--to", guh],
            capture_output=True,
            text=True,
        )
        out = r.stdout if not r.returncode else r.stderr
        msg = "ci-local: gradle-ro-cache prime%s: %s\n" % (
            " failed (job continues on the RO cache)" if r.returncode else "",
            (out.strip().splitlines() or ["rc=%d" % r.returncode])[-1],
        )
    except Exception as e:
        msg = "ci-local: gradle-ro-cache prime failed (job continues on the RO cache): %r\n" % e
    try:
        logf.write(msg.encode())
    except Exception:
        pass


def gradle_ro_merge_hook(jid, ok, env, logf, ro_dir=None):
    guh = env.get("GRADLE_USER_HOME")
    if jid != "android-unit" or not ok or not guh:
        return
    try:
        r = subprocess.run(
            [_gradle_ro_tool(), "merge", "--from", guh, "--to", ro_dir or gradle_ro_dir()],
            capture_output=True,
            text=True,
        )
        line = (r.stdout.strip().splitlines() or [""])[-1]
        if r.returncode:
            line = "rc=%d %s" % (r.returncode, (r.stderr.strip().splitlines() or [""])[-1])
        msg = "ci-local: gradle-ro-cache merge: %s\n" % line
        if r.returncode:
            msg = "ci-local: gradle-ro-cache merge failed (job result unchanged): %s\n" % line
    except Exception as e:
        msg = "ci-local: gradle-ro-cache merge failed (job result unchanged): %r\n" % e
    try:
        logf.write(msg.encode())
    except Exception:
        pass


def tool_cache_path(cache):
    return os.path.join(cache, TOOLCACHE_DIR)


RUNNER_WS_SUFFIX = "shopapp/shopapp"
PROTECTED_TOOLS = (
    "shopapp-rust",
    "shopapp-rustup",
)


def _ws_slot_hash(ws):
    return hashlib.sha256(ws.encode()).hexdigest()[:16]


def _cache_activity(cache):
    busy = False
    hashes = set()
    ws_root = os.path.join(cache, "ws")
    try:
        locks = [n for n in os.listdir(ws_root) if n.endswith(".lock")]
    except FileNotFoundError:
        locks = []
    except OSError:
        return True, None
    for n in locks:
        try:
            with open(os.path.join(ws_root, n), "a") as f:
                try:
                    fcntl.flock(f, fcntl.LOCK_SH | fcntl.LOCK_NB)
                    fcntl.flock(f, fcntl.LOCK_UN)
                    continue
                except BlockingIOError:
                    pass
        except OSError:
            return True, None
        busy = True
        hashes.add(_ws_slot_hash(os.path.join(ws_root, n[: -len(".lock")])))
    root = os.path.dirname(os.path.abspath(cache))
    try:
        works = [n for n in os.listdir(root) if n.startswith("_work")]
    except OSError:
        return True, None
    for n in works:
        w = os.path.join(root, n)
        try:
            if not os.path.isdir(w) or not os.listdir(w):
                continue
        except OSError:
            return True, None
        hashes.add(_ws_slot_hash(os.path.join(w, RUNNER_WS_SUFFIX)))
    return busy, hashes


def _hold_slot(cache, digest):
    ws_root = os.path.join(cache, "ws")
    held = []
    try:
        for n in os.listdir(ws_root) if os.path.isdir(ws_root) else []:
            if not n.endswith(".lock") or _ws_slot_hash(os.path.join(ws_root, n[:-5])) != digest:
                continue
            f = open(os.path.join(ws_root, n), "a")
            held.append(f)
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        for f in held:
            f.close()
        return None
    return held


def _is_tool_version(path):
    try:
        return any(n.endswith(".complete") for n in os.listdir(path))
    except OSError:
        return False


def _cache_candidates(cache):
    out = []

    def kids(d):
        try:
            return [
                os.path.join(d, n)
                for n in sorted(os.listdir(d))
                if os.path.isdir(os.path.join(d, n)) and n != GRADLE_RO_DIRNAME
            ]
        except OSError:
            return []

    for slot in kids(os.path.join(cache, LEGACY_TOOLCACHE_DIR, "shopapp-rust")):
        out.append((0, slot))
    home = os.path.join(cache, "home")
    for d in kids(home):
        if os.path.basename(d) != ".cache":
            out.append((1, d))
    for d in kids(os.path.join(home, ".cache")):
        if os.path.basename(d) != "shopapp-android":
            out.append((1, d))
    cko = sorted(
        kids(os.path.join(home, ".cache", "shopapp-android", "checkouts")),
        key=os.path.getmtime,
        reverse=True,
    )
    out.extend(
        (1, d) for d in cko[CHECKOUT_KEEP_MIN:]
    )
    tc = tool_cache_path(cache)
    slots = sorted(kids(os.path.join(tc, "shopapp-rust")), key=os.path.getmtime, reverse=True)
    out.extend((2, slot) for slot in slots[1:])
    for tool in kids(
        tc
    ):
        if os.path.basename(tool) in PROTECTED_TOOLS:
            continue
        vers = [v for v in kids(tool) if _is_tool_version(v)]
        vers.sort(key=os.path.getmtime, reverse=True)
        out.extend((3, v) for v in vers[1:])
    return out


def trim_cache_total(
    cache,
    cap_gb=None,
    du=_dir_gb,
    live=_dir_live,
    now=None,
    rm=_evict_tree,
    dry_run=False,
    log=print,
    credit_gb=0.0,
    activity=_cache_activity,
):
    cap_gb = cache_cap(cache) if cap_gb is None else cap_gb
    now = time.time() if now is None else now
    total = du(cache) - credit_gb
    before = total
    removed = []
    cands = []
    for g, path in _cache_candidates(cache):
        try:
            cands.append((g, os.path.getmtime(path), path))
        except OSError:
            continue
    cands.sort(key=lambda c: (c[0], c[1]))

    def in_use(g, path):
        if g:
            ci_busy, hashes = activity(cache)
            if hashes is None:
                return True
            if g in (1, 3) and ci_busy:
                return True
            if g == 3 and hashes:
                return True
            if g == 2 and os.path.basename(path) in hashes:
                return True
        return live(path)

    for g, mt, path in cands:
        if total <= cap_gb:
            break
        if (g and now - mt < CHECKOUT_IDLE_S) or in_use(g, path):
            continue
        gb = du(path)
        if not dry_run:
            if in_use(g, path):
                continue
            held = _hold_slot(cache, os.path.basename(path)) if g == 2 else []
            if held is None:
                continue
            try:
                if rm(path, ignore_errors=True) is False:
                    log("ci-local: cache cap %.0fG: could not remove %s" % (cap_gb, path))
                    continue
            finally:
                for f in held:
                    f.close()
        total -= gb
        removed.append((path, gb))
        log(
            "ci-local: cache cap %.0fG: %s %s (%.2fG freed)"
            % (cap_gb, "WOULD TRIM" if dry_run else "trimmed", path, gb)
        )
    if total > cap_gb:
        log(
            "ci-local: cache cap %.0fG: NOT ENOUGH SPACE: still %.1fG, removed %d folder(s); the rest is in use, recent or protected"
            % (cap_gb, total, len(removed))
        )
    log(
        "ci-local: cache cap %.0fG: _cache %.1fG -> %.1fG%s"
        % (cap_gb, before, total, " (dry-run)" if dry_run else "")
    )
    return removed, before, total


def admit_disk(
    cache,
    log,
    need_gb=PEAK_RUN_GB,
    free_fn=tmpfs_free_gb,
    sleep=time.sleep,
    max_wait_s=6 * 3600,
    trim=trim_checkouts,
):
    waited = 0
    while True:
        free = free_fn()
        if free is None:
            return waited
        trim(cache, free, need_gb)
        if trim is trim_checkouts:
            try:
                trim_cache_total(cache, log=log)
            except Exception as e:
                log("ci-local: cache cap trim skipped: %s" % e)
        free = free_fn()
        if free is None or free >= need_gb:
            return waited
        if waited >= max_wait_s:
            log(
                "ci-local: NOT ENOUGH SPACE: %.1fG free < %dG after waiting %d min; starting anyway"
                % (free, need_gb, waited // 60)
            )
            return waited
        log(
            "ci-local: WAIT disk: %.1fG free < %dG needed for one run; waiting for other runs to finish"
            % (free, need_gb)
        )
        sleep(60)
        waited += 60


def only_cut_off_log(path, log):
    try:
        import ci_infra

        with open(path, errors="replace") as f:
            return ci_infra.only_cut_off(f.read())
    except (ImportError, OSError) as e:
        log("ci-local: time-limit check of %s not possible: %s" % (os.path.basename(path), e))
        return False


def results_name(part="", partial=False):
    return "results.%s%sjson" % ("partial." if partial else "", "part-%s." % part if part else "")


def join_part_results(d):
    docs = {}
    for fn in sorted(os.listdir(d)):
        m = re.match(r"^results\.(partial\.)?part-([\w-]+)\.json$", fn)
        if not m:
            continue
        try:
            with open(os.path.join(d, fn)) as f:
                doc = json.load(f)
        except (OSError, ValueError):
            continue
        if not m.group(1) or m.group(2) not in docs:
            docs[m.group(2)] = doc
    out = {}
    for doc in docs.values():
        for k, v in doc.items():
            if k not in ("results", "peak_ram_gb", "seconds", "green"):
                out.setdefault(k, v)
        peak = doc.get("peak_ram_gb")
        for x in doc.get("results", []):
            if peak is not None and x.get("status") != "kept":
                x["peak_ram_gb"] = peak
            out.setdefault("results", []).append(x)
        if peak is not None:
            out["peak_ram_gb"] = max(peak, out.get("peak_ram_gb", 0))
    return out


def plan_checkout(mirror, sha, src):
    shutil.rmtree(src, ignore_errors=True)
    subprocess.run(
        ["git", "clone", "-q", "--shared", "--no-checkout", mirror, src],
        check=True,
        stderr=subprocess.DEVNULL,
    )
    subprocess.run(["git", "-C", src, "checkout", "-q", sha, "--", ".github"], check=True)


def last_part_out(lock, path):
    lock.close()
    try:
        with open(path) as f:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return False
    except OSError:
        pass
    return True


class Runner:
    slot_of = {}

    def __init__(self, a):
        self.a = a
        self.host_label = getattr(a, "host_label", "") or ""
        self.part = getattr(a, "part", "") or ""
        self.scratch = os.path.join(a.scratch, "part-" + self.part) if self.part else a.scratch
        self.logs = os.path.join(a.scratch, "logs")
        os.makedirs(self.logs, exist_ok=True)
        for sub in ("tmp", "locks", "home", "rust-sccache", "rust-tools", "turbo"):
            os.makedirs(os.path.join(a.cache, sub), exist_ok=True)
        self.tools = Tools(a.cache, self.log)
        self.slots = threading.BoundedSemaphore(a.parallel)
        self.results = []
        self.rlock = threading.Lock()
        self.pg = None
        self.pg_url = None
        self.pg_lock = threading.Lock()
        self.children = set()
        self.child_job = {}
        self.cancelled = set()
        self.fail_origin = set()
        self.tl = threading.local()
        self.fail_fast = not getattr(a, "no_fail_fast", False)
        self.dead = False
        self.ws_locks = []
        self.ws_used = []
        self.killed_steps = False
        self.slot_of = {}
        self.ws_killed = set()
        self.ws_installed = set()
        self.ws_broken = set()
        self.ws_installing = {}
        self.checkout_slots = threading.BoundedSemaphore(
            2
        )
        self.shm_dir = None
        try:
            if (
                os.path.isdir("/dev/shm")
                and shutil.disk_usage("/dev/shm").free >= 10 * 2**30
                and RUN_NAME.match(os.path.basename(a.scratch))
            ):
                self.shm_dir = os.path.join(
                    "/dev/shm", "cilocal-" + os.path.basename(a.scratch), self.part
                ).rstrip("/")
                os.makedirs(self.shm_dir, exist_ok=True)
        except OSError:
            self.shm_dir = None
        self.cg = cgroup_dir()
        self.held_peak = 0
        self.sampled_peak = (
            read_cgroup_mem(self.cg, "memory.current")
            if (self.cg and self.cg.endswith(".scope"))
            else 0
        )
        if self.cg and self.cg.endswith(".scope"):
            threading.Thread(target=self._sample_mem, daemon=True).start()

    def _sample_mem(self):
        while not self.dead:
            cur = read_cgroup_mem(self.cg, "memory.current")
            if cur > self.sampled_peak:
                self.sampled_peak = cur
            self.held_peak = max(self.held_peak, held_mem(self.cg))
            time.sleep(1.0)

    def peak_ram_gb(self):
        cur = read_cgroup_mem(self.cg, "memory.current")
        if cur > self.sampled_peak:
            self.sampled_peak = cur
        kp = (
            read_cgroup_mem(self.cg, "memory.peak")
            if (self.cg and self.cg.endswith(".scope"))
            else 0
        )
        return round(max(kp, self.sampled_peak) / float(1 << 30), 2)

    def log(self, msg):
        line = "%s %s" % (time.strftime("%H:%M:%S"), msg)
        try:
            with open(os.path.join(self.logs, "run.log"), "a") as f:
                f.write(line + "\n")
        except OSError:
            pass
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass

    def need_pg(self):
        with self.pg_lock:
            if not self.pg_url:
                pg_root = os.path.join(self.shm_dir or self.scratch, "pg")
                self.pg = Postgres(self.tools.postgres(), pg_root, self.log)
                self.pg_url = self.pg.start()
        return self.pg_url

    def workspace(self, name):
        root = os.path.join(self.a.cache, "ws")
        os.makedirs(root, exist_ok=True)
        for n in range(8):
            ws = os.path.join(root, "%s.%d" % (name, n))
            f = open(ws + ".lock", "a")
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                f.close()
                continue
            with self.rlock:
                self.ws_locks.append(f)
                self.ws_used.append(ws)
                self.slot_of[name] = ws
            with self.checkout_slots:
                self.ws_check_busy(ws)
                if not os.path.isdir(os.path.join(ws, ".git")):
                    shutil.rmtree(ws, ignore_errors=True)
                    subprocess.run(
                        ["git", "clone", "-q", "--shared", "--no-checkout", self.a.mirror, ws],
                        check=True,
                        stderr=subprocess.DEVNULL,
                    )
                subprocess.run(
                    ["git", "-C", ws, "checkout", "-q", "-f", "--detach", self.a.sha], check=True
                )
                self.ws_clean(ws)
                subprocess.run(["git", "-C", ws, "reset", "-q", "--hard", self.a.sha], check=True)
            return ws
        raise RuntimeError("no free workspace slot for %s" % name)

    def ws_clean(self, ws):
        ls = subprocess.run(
            ["git", "-C", ws, "ls-tree", "-r", "--name-only", "-z", self.a.sha],
            check=True,
            capture_output=True,
        ).stdout.decode("utf-8", "surrogateescape")
        keep = {"/node_modules"}
        for p in ls.split("\0"):
            if p == "package.json" or p.endswith("/package.json"):
                keep.add("/" + p[: -len("package.json")] + "node_modules")
        cmd = ["git", "-C", ws, "clean", "-ffdxq"]
        for k in sorted(keep):
            cmd += ["-e", k]
        out = subprocess.run(
            cmd, check=True, capture_output=True, text=True, errors="replace"
        ).stdout
        stale = sum(1 for l in out.splitlines() if l.startswith("Removing "))
        if stale:
            self.log(
                "workspace %s: removed %d stale untracked/ignored path(s)"
                % (os.path.basename(ws), stale)
            )

    def ws_check_busy(self, ws):
        busy = ws + ".busy"
        if os.path.exists(busy) and os.path.isdir(os.path.join(ws, "node_modules")):
            self.log(
                "slot %s: previous run did not finish cleanly, removing node_modules" % ws
            )
            shutil.rmtree(os.path.join(ws, "node_modules"), ignore_errors=True)
        with open(busy, "w") as f:
            f.write("%d\n" % os.getpid())

    def ws_trust(self, ws):
        try:
            os.unlink(ws + ".busy")
        except OSError:
            pass

    def mark_killed(self, jid):
        ws = self.slot_of.get(jid)
        if ws:
            self.ws_killed.add(ws)
        else:
            self.killed_steps = True

    def package_begin(self, ws):
        with self.rlock:
            self.ws_installing[ws] = self.ws_installing.get(ws, 0) + 1
            with open(ws + ".busy", "w") as f:
                f.write("%d\n" % os.getpid())

    def package_end(self, ws, ok):
        with self.rlock:
            self.ws_installing[ws] -= 1
            if not ok:
                self.ws_broken.add(ws)
            else:
                self.ws_installed.add(ws)
            if (
                not self.dead
                and ws in self.ws_installed
                and ws not in self.ws_broken
                and not self.ws_installing[ws]
            ):
                self.ws_trust(ws)

    def ws_release(self):
        with self.rlock:
            for ws in self.ws_used:
                dirty = (
                    ws in self.ws_broken
                    or self.ws_installing.get(ws, 0) > 0
                    or (ws not in self.ws_installed and (self.killed_steps or ws in self.ws_killed))
                )
                if not dirty:
                    self.ws_trust(ws)
        for f in self.ws_locks:
            f.close()
        self.ws_locks = []

    def lock_installs(self, script):
        lock = os.path.join(self.a.cache, "locks", "bun-install.lock")
        script = BUN_INSTALL_RE.sub(
            lambda m: "flock %s %s install" % (shlex.quote(lock), m.group(1)), script
        )
        pwlock = os.path.join(self.a.cache, "locks", "playwright-install.lock")

        def pw(m):
            line = script[script.rfind("\n", 0, m.start()) + 1 : m.start()]
            if PW_AFTER_LAUNCHER_RE.search(line):
                return m.group(
                    0
                )
            return "flock %s %s install" % (shlex.quote(pwlock), m.group(1))

        return PW_INSTALL_RE.sub(pw, script)

    def run_script(self, script, shell, cwd, env, timeout, logf):
        code = re.sub(r"(?m)^\s*#.*$", "", script)
        ws = self.slot_of.get(getattr(self.tl, "jid", None))
        if not (ws and BUN_INSTALL_RE.search(code)):
            return self._run_script(script, shell, cwd, env, timeout, logf)
        self.package_begin(ws)
        rc = None
        try:
            rc = self._run_script(script, shell, cwd, env, timeout, logf)
            return rc
        finally:
            self.package_end(ws, rc == 0)

    def _run_script(self, script, shell, cwd, env, timeout, logf):
        script = self.lock_installs(script)
        fd, path = tempfile.mkstemp(dir=env["RUNNER_TEMP"], suffix=".sh")
        with os.fdopen(fd, "w") as f:
            f.write(script)
        p = subprocess.Popen(
            shell_argv(shell, path),
            cwd=cwd,
            env=env,
            stdout=logf,
            stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )
        with self.rlock:
            self.children.add(p.pid)
            jid_ = getattr(self.tl, "jid", None)
            self.child_job[p.pid] = jid_
            if jid_ in self.cancelled:
                self.mark_killed(jid_)
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        try:
            return self.wait_step(p, timeout, logf)
        finally:
            with self.rlock:
                self.children.discard(p.pid)
                self.child_job.pop(p.pid, None)
            os.unlink(path)

    def wait_step(self, p, timeout, logf):
        try:
            stall = float(os.environ.get("CI_LOCAL_STALL_S", "600")) * timeout_scale()
        except ValueError:
            stall = 600.0 * timeout_scale()
        start = last_change = time.monotonic()
        try:
            last_size = os.fstat(logf.fileno()).st_size
        except (OSError, ValueError):
            last_size = -1
            stall = 0
        poll = min(10.0, max(0.2, stall / 4)) if stall > 0 else 10.0
        while True:
            try:
                return p.wait(timeout=max(0.05, min(poll, timeout - (time.monotonic() - start))))
            except subprocess.TimeoutExpired:
                pass
            now = time.monotonic()
            if now - start >= timeout:
                self.mark_killed(getattr(self.tl, "jid", None))
                logf.write(
                    ("\n##[error] step exceeded its %d s limit: killed\n" % timeout).encode()
                )
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                return 124
            if stall > 0:
                try:
                    size = os.fstat(logf.fileno()).st_size
                except (OSError, ValueError):
                    continue
                if size != last_size:
                    last_size, last_change = size, now
                elif now - last_change >= stall:
                    self.mark_killed(getattr(self.tl, "jid", None))
                    logf.write(
                        (
                            "\n##[error] no output for %d s: killed (WHY:INFRA-HANG)\n"
                            % (now - last_change)
                        ).encode()
                    )
                    try:
                        os.killpg(p.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    p.wait()
                    return STALL_RC

    def builtin(self, uses, w, st, state, logf):
        env = state["env"]
        if uses == "actions/checkout":
            ref = to_str(w.get("ref", ""))
            if ref and ref != self.a.sha:
                raise Unreproducible(
                    "checkout of ref %r (ci-local runs the shipped commit only)" % ref
                )
            return 0
        if uses in ("actions/cache", "actions/upload-artifact"):
            logf.write(
                (
                    "ci-local: %s is a no-op (persistent local caches / logs in MDAAI-HQ)\n" % uses
                ).encode()
            )
            return 0
        if uses == "oven-sh/setup-bun":
            if w.get("bun-version"):
                v = to_str(w["bun-version"])
            elif w.get("bun-version-file"):
                v = open(os.path.join(state["ws"], to_str(w["bun-version-file"]))).read().strip()
            else:
                raise Unreproducible("setup-bun without an exact version")
            state["path"].insert(0, self.tools.bun(v))
            logf.write(("ci-local: bun %s\n" % v).encode())
            return 0
        if uses == "pnpm/action-setup":
            state["pnpm"] = to_str(w.get("version") or PNPM_DEFAULT)
            if state.get("node_bin"):
                state["path"].insert(0, self.tools.pnpm(state["pnpm"], state["node_bin"]))
            return 0
        if uses == "actions/setup-node":
            if w.get("node-version"):
                v = to_str(w["node-version"])
            elif w.get("node-version-file"):
                v = open(os.path.join(state["ws"], to_str(w["node-version-file"]))).read().strip()
            else:
                raise Unreproducible("setup-node without an exact version")
            nb = self.tools.node(v)
            state["node_bin"] = nb
            state["path"].insert(0, nb)
            if state.get("pnpm"):
                state["path"].insert(0, self.tools.pnpm(state["pnpm"], nb))
            logf.write(("ci-local: node %s\n" % v).encode())
            return 0
        if uses == "actions/setup-java":
            want = to_str(w.get("java-version")).split(".")[0]
            out = subprocess.run(["java", "-version"], capture_output=True, text=True).stderr
            m = re.search(r'version "(\d+)', out)
            if not m or m.group(1) != want:
                raise Unreproducible(
                    "java %s required, host-b has %s" % (want, m.group(1) if m else "none")
                )
            logf.write(("ci-local: system java %s\n" % m.group(1)).encode())
            return 0
        if uses == "mozilla-actions/sccache-action":
            d = self.tools.sccache()
            state["path"].insert(0, d)
            env["SCCACHE_PATH"] = d + "/sccache"
            return 0
        raise Unreproducible("action %s" % uses)

    def exec_steps(self, steps, state, logf, label, inputs=None):
        for st in steps:
            if getattr(self.tl, "jid", None) in self.cancelled:
                state["failed_step"] = "cancelled: sibling shard failed (fail-fast)"
                return False
            ctx = self.ctx(state, inputs)
            name = st.get("name") or (
                ("uses " + st["uses"]) if "uses" in st else st.get("run", "").split("\n")[0][:60]
            )
            if not cond(st.get("if"), ctx):
                logf.write(("=== SKIP %s (if: false)\n" % name).encode())
                continue
            t0 = time.time()
            logf.write(("=== BEGIN %s %s\n" % (time.strftime("%H:%M:%S"), name)).encode())
            logf.flush()
            env = dict(state["env"])
            env.update({k: to_str(v) for k, v in interp(st.get("env") or {}, ctx).items()})
            env["PATH"] = ":".join(state["path"])
            rc = 0
            if "uses" in st:
                u = uses_name(st["uses"])
                w = {} if u in NOOP_ACTIONS else interp(st.get("with") or {}, ctx)
                if u.startswith("./"):
                    act = composite_action(state["ws"], u)
                    ins = {
                        k: to_str((v or {}).get("default", ""))
                        for k, v in (act.get("inputs") or {}).items()
                    }
                    ins.update({k: to_str(v) for k, v in w.items()})
                    ok = self.exec_steps(act["runs"]["steps"], state, logf, label, ins)
                    rc = 0 if ok else 1
                else:
                    rc = self.builtin(u, w, st, state, logf)
            else:
                script = to_str(interp(st["run"], ctx))
                kind = classify_run(script)
                if kind == "pg-pull":
                    state["env"]["TEST_POSTGRES_URL"] = self.need_pg()
                    logf.write(
                        (
                            "ci-local: `docker pull postgres:18` -> userspace PostgreSQL 18 on 127.0.0.1:%d "
                            "(TEST_POSTGRES_URL, testcontainers opt-in)\n" % self.pg.port
                        ).encode()
                    )
                else:
                    for f in ("GITHUB_ENV", "GITHUB_PATH", "GITHUB_OUTPUT"):
                        open(env[f], "w").close()
                    wd = st.get("working-directory") or state.get("defaults_wd")
                    cwd = os.path.join(state["ws"], to_str(interp(wd, ctx))) if wd else state["ws"]
                    lim = st.get("timeout-minutes")
                    timeout = min(
                        int(float(lim) * 60 * timeout_scale()) if lim else 10**9,
                        max(1, int(state["deadline"] - time.time())),
                    )
                    heal_turbo_dir(env)
                    gradle_mirror_install(getattr(self.tl, "jid", None), env)
                    gradle_ro_prime_hook(
                        getattr(self.tl, "jid", None), env, logf
                    )
                    _se = _apply_sccache_env(env, os.path.join(env["RUNNER_TEMP"], ".sccache-shim"))
                    if _se and re.search(r"\b(cargo|sccache)\b", script):
                        _sccache_warm(_se, env, logf)
                    rc = self.run_script(
                        script,
                        st.get("shell") or state.get("defaults_shell"),
                        cwd,
                        env,
                        timeout,
                        logf,
                    )
                    state["env"].update(parse_env_file(env["GITHUB_ENV"]))
                    for p in reversed([l.strip() for l in open(env["GITHUB_PATH"]) if l.strip()]):
                        state["path"].insert(0, p)
                    if st.get("id"):
                        state["steps"][st["id"]] = {
                            "outputs": parse_env_file(env["GITHUB_OUTPUT"]),
                            "outcome": "success" if rc == 0 else "failure",
                        }
            dt = time.time() - t0
            logf.write(("=== END rc=%d %ds %s\n" % (rc, dt, name)).encode())
            logf.flush()
            if rc != 0 and not truthy(st.get("continue-on-error")):
                state["_failed"] = True
                state.setdefault("failed_step", name + (" INFRA-HANG" if rc == STALL_RC else ""))
            if time.time() > state["deadline"]:
                state["_failed"] = True
                state.setdefault("failed_step", "job timeout-minutes exceeded")
                logf.write(b"##[error] job exceeded timeout-minutes\n")
                return False
        return not state.get("_failed")

    def ctx(self, state, inputs):
        c = Ctx(
            github=state["github"],
            matrix=state.get("matrix") or {},
            steps=state["steps"],
            env=state["env"],
            runner={
                "temp": state["env"]["RUNNER_TEMP"],
                "os": "Linux",
                "arch": "X64",
                "tool_cache": state["env"]["RUNNER_TOOL_CACHE"],
            },
            needs={},
            inputs=inputs or {},
            job={"status": "failure" if state.get("_failed") else "success"},
            strategy={},
            vars={},
        )
        c["_failed"] = state.get("_failed", False)
        return c

    def base_state(self, wfd, jid, job, ws, matrix, tag):
        temp = os.path.join(self.scratch, "rt", slug(tag))
        os.makedirs(temp, exist_ok=True)
        tool = tool_cache_path(self.a.cache)
        os.makedirs(tool, exist_ok=True)
        st = shutil.disk_usage(self.a.cache)
        ws_slot = os.path.join(tool, "shopapp-rust", hashlib.sha256(ws.encode()).hexdigest()[:16])
        tgt = os.path.join(ws_slot, "target")
        on_disk = None
        if (
            jid == "rust-backend"
            and self.host_label == "host-c"
            and os.path.realpath(self.a.cache).startswith(ROOT + "/")
        ):
            on_disk = shopapp_target(self.a.cache, os.path.basename(ws_slot), self.log)
        if (
            not on_disk and st.free < 15 * 2**30 and os.path.isdir(tgt)
        ):
            self.log("low disk (%d GiB free): dropping %s" % (st.free // 2**30, tgt))
            shutil.rmtree(tgt, ignore_errors=True)
        if jid == "rust-backend":
            seed_sqlx_tools(os.path.join(ws_slot, "tools"))
        ensure_turbo_link(self.a.cache, temp, jid)
        if jid == "rust-backend" and self.shm_dir:
            r_tmp = os.path.join(self.shm_dir, "rt-rust")
            os.makedirs(r_tmp, exist_ok=True)
        else:
            r_tmp = short_tmp(self.a.scratch, temp)
            os.makedirs(r_tmp, exist_ok=True)
        env = {
            "HOME": os.path.join(self.a.cache, "home"),
            "USER": "user",
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
            "CI": "true",
            "GITHUB_ACTIONS": "true",
            "GITHUB_WORKSPACE": ws,
            "GITHUB_SHA": self.a.sha,
            "GITHUB_REF": "refs/heads/develop",
            "GITHUB_REF_NAME": "develop",
            "GITHUB_EVENT_NAME": "push",
            "GITHUB_JOB": jid,
            "RUNNER_TEMP": temp,
            "RUNNER_TOOL_CACHE": tool,
            "RUNNER_OS": "Linux",
            "GITHUB_ENV": os.path.join(temp, "env"),
            "GITHUB_PATH": os.path.join(temp, "path"),
            "GITHUB_OUTPUT": os.path.join(temp, "output"),
            "CI_LOCAL": "1",
            "CI_LOCAL_BASE": self.a.base,
            "TMPDIR": r_tmp,
            "COMPARE_PG_BIN": os.path.join(self.a.cache, "pg18", "wrap"),
            "CARGO_BUILD_JOBS": str(self.a.cargo_jobs),
            "RUST_TEST_THREADS": str(self.a.cargo_jobs),
            "RUSTUP_INIT_SKIP_SUDO_CHECK": "yes",
            "PLAYWRIGHT_SKIP_BROWSER_GC": "1",
        }
        env.update(
            gradle_ro_env(jid)
        )
        github = {
            "sha": self.a.sha,
            "ref": "refs/heads/develop",
            "ref_name": "develop",
            "event_name": "push",
            "workspace": ws,
            "repository": "example-org/shopapp",
            "job": jid,
            "event": {"before": self.a.base},
        }
        ctx = Ctx(
            github=github,
            matrix=matrix or {},
            env={},
            runner={},
            steps={},
            needs={},
            inputs={},
            strategy={},
            vars={},
        )
        for k, v in (wfd.get("env") or {}).items():
            env[k] = to_str(interp(v, ctx))
        for k, v in (job.get("env") or {}).items():
            env[k] = to_str(interp(v, ctx))
        run_d = (
            (job.get("defaults") or {}).get("run") or (wfd.get("defaults") or {}).get("run") or {}
        )
        lim = float(job.get("timeout-minutes") or 360) * timeout_scale()
        return {
            "env": env,
            "path": ["/usr/local/bin", "/usr/bin", "/bin"],
            "github": github,
            "matrix": matrix,
            "steps": {},
            "ws": ws,
            "deadline": time.time() + lim * 60,
            "defaults_wd": run_d.get("working-directory"),
            "defaults_shell": run_d.get("shell"),
        }

    def record(self, label, status, secs, failed=None, log=None, gating=True, key=None):
        item = {
            "job": label,
            "status": status,
            "seconds": int(secs),
            "failed_step": failed,
            "log": log,
        }
        if key:
            item["key"] = key
        if not gating:
            item["gating"] = False
            failed = ("report-only; " + failed) if failed else "report-only"
        if self.host_label:
            item["host"] = self.host_label
        hint = ""
        if status != "pass" and log:
            hint = fail_hint(os.path.join(self.logs, log))
            if hint:
                item["hint"] = hint
        jid_ = getattr(self.tl, "jid", None)
        cut = bool(
            status == "fail"
            and gating
            and self.fail_fast
            and jid_
            and log
            and only_cut_off_log(os.path.join(self.logs, log), self.log)
        )
        with self.rlock:
            if (
                status == "fail"
                and jid_ in self.cancelled
                and label not in self.fail_origin
                and not str(failed).startswith("setup:")
            ):
                item["status"] = status = (
                    "cancelled"
                )
                item["failed_step"] = failed = "cancelled: sibling shard failed (fail-fast)"
            self.results.append(item)
            if (
                status == "fail"
                and gating
                and self.fail_fast
                and not cut
                and jid_
                and jid_ not in self.cancelled
            ):
                self.fail_origin.add(label)
                self.cancelled.add(jid_)
                for cpid, cj in list(self.child_job.items()):
                    if cj == jid_:
                        self.mark_killed(jid_)
                        try:
                            os.killpg(cpid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
            try:
                pp = os.path.join(self.logs, results_name(getattr(self, "part", ""), True))
                json.dump(
                    {"results": self.results, "host": self.host_label or socket.gethostname()},
                    open(pp + ".tmp", "w"),
                )
                os.replace(pp + ".tmp", pp)
            except OSError:
                pass
        tag = ("[%s] " % self.host_label) if self.host_label else ""
        self.log(
            "%-5s %s%s %ds%s"
            % (status.upper(), tag, label, secs, (" (%s)" % failed) if failed else "")
            + ((" [%s]" % hint) if hint else "")
        )

    def run_job(self, wf, wfd, jid, job, matrices, extra_steps):
        try:
            self._run_job(wf, wfd, jid, job, matrices, extra_steps)
        except Exception as e:
            self.log("ERROR %s: %r" % (jid, e))
            done = {x["job"] for x in self.results}
            for m in matrices:
                if instance_label(jid, m) not in done:
                    self.record(instance_label(jid, m), "fail", 0, "ci-local error: %r" % e)

    def _run_job(self, wf, wfd, jid, job, matrices, extra_steps):
        self.tl.jid = jid
        steps = list(job.get("steps") or []) + extra_steps
        n = 0
        while n < len(steps) and not step_refs_matrix(steps[n]):
            n += 1
        prefix, rest = steps[:n], steps[n:]
        t0 = time.time()
        with self.slots:
            if self.dead:
                return
            ws = self.workspace(jid)
            lp = os.path.join(
                self.logs,
                slug(jid) + ".setup.log"
                if len(matrices) > 1
                else slug(instance_label(jid, matrices[0])) + ".log",
            )
            state = self.base_state(
                wfd, jid, job, ws, matrices[0] if len(matrices) == 1 else {}, jid + "-setup"
            )
            with open(lp, "ab") as logf:
                try:
                    ok = self.exec_steps(prefix, state, logf, jid)
                except Unreproducible as e:
                    logf.write(("ci-local REFUSED: %s\n" % e).encode())
                    ok, state["failed_step"] = False, "refused: %s" % e
            if len(matrices) == 1:
                if ok:
                    with open(lp, "ab") as logf:
                        try:
                            ok = self.exec_steps(rest, state, logf, jid)
                        except Unreproducible as e:
                            ok, state["failed_step"] = False, "refused: %s" % e
                        gradle_ro_merge_hook(jid, ok, state["env"], logf)
                self.record(
                    instance_label(jid, matrices[0]),
                    "pass" if ok else "fail",
                    time.time() - t0,
                    state.get("failed_step"),
                    os.path.basename(lp),
                    not report_only(job, matrices[0]),
                )
                return
        if not ok:
            for m in matrices:
                self.record(
                    instance_label(jid, m),
                    "fail",
                    time.time() - t0,
                    "setup: %s" % state.get("failed_step"),
                    os.path.basename(lp),
                    not report_only(job, m),
                )
            return
        threads = []
        for m in matrices:
            th = threading.Thread(
                target=self.run_instance, args=(jid, job, wfd, m, state, rest, t0)
            )
            th.start()
            threads.append(th)
        for th in threads:
            th.join()

    def run_instance(self, jid, job, wfd, matrix, setup, rest, t0):
        try:
            self._run_instance(jid, job, wfd, matrix, setup, rest, t0)
        except Exception as e:
            self.record(instance_label(jid, matrix), "fail", 0, "ci-local error: %r" % e)

    def _run_instance(self, jid, job, wfd, matrix, setup, rest, t0):
        label = instance_label(jid, matrix)
        self.tl.jid = jid
        with self.slots:
            if self.dead:
                return
            if jid in self.cancelled:
                self.record(
                    label,
                    "fail",
                    0,
                    "cancelled: sibling shard failed (fail-fast)",
                    None,
                    not report_only(job, matrix),
                )
                return
            state = copy.deepcopy(setup)
            temp = os.path.join(self.scratch, "rt", slug(label))
            os.makedirs(temp, exist_ok=True)
            state["env"].update(
                {
                    "RUNNER_TEMP": temp,
                    "TMPDIR": temp,
                    "GITHUB_ENV": temp + "/env",
                    "GITHUB_PATH": temp + "/path",
                    "GITHUB_OUTPUT": temp + "/output",
                }
            )
            state["matrix"] = matrix
            ti = time.time()
            state["deadline"] = ti + float(job.get("timeout-minutes") or 360) * 60 * timeout_scale()
            lp = os.path.join(self.logs, slug(label) + ".log")
            with open(lp, "ab") as logf:
                try:
                    ok = self.exec_steps(rest, state, logf, label)
                except Unreproducible as e:
                    logf.write(("ci-local REFUSED: %s\n" % e).encode())
                    ok, state["failed_step"] = False, "refused: %s" % e
                gradle_ro_merge_hook(jid, ok, state["env"], logf)
            self.record(
                label,
                "pass" if ok else "fail",
                time.time() - ti,
                state.get("failed_step"),
                os.path.basename(lp),
                not report_only(job, matrix),
            )

    def stop_sccache(self):
        sc = os.path.join(self.a.cache, "sccache", SCCACHE[0], "sccache")
        if not os.path.exists(sc):
            return
        for ws in self.ws_used:
            sock = os.path.join(
                self.a.cache,
                TOOLCACHE_DIR,
                "shopapp-rust",
                hashlib.sha256(ws.encode()).hexdigest()[:16],
                "sccache.sock",
            )
            if os.path.exists(sock):
                subprocess.run(
                    [sc, "--stop-server"],
                    env={"SCCACHE_SERVER_UDS": sock, "PATH": "/usr/bin:/bin"},
                    capture_output=True,
                    timeout=15,
                )

    def shutdown(self):
        self.dead = True
        with self.rlock:
            pids = list(self.children)
            for pid in pids:
                self.mark_killed(self.child_job.get(pid))
        for pid in pids:
            try:
                os.killpg(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        try:
            self.stop_sccache()
        except Exception as e:
            self.log("sccache stop: %s" % e)
        try:
            if self.pg:
                self.pg.stop()
            stop_databases([self.scratch, self.shm_dir])
        except Exception as e:
            self.log("database stop: %r" % e)
        if self.shm_dir and os.path.isdir(self.shm_dir):
            _rm_run_dir(self.shm_dir)
        self.ws_release()


UI_DEFAULT_GLOBS = ["*.css", "*.scss", "*.tsx", "*.jsx", "*.vue", "*.svelte", "*.html"]


def _load_tool(name):
    import importlib.machinery, importlib.util

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), name)
    ld = importlib.machinery.SourceFileLoader("_" + name.replace("-", "_"), path)
    spec = importlib.util.spec_from_loader(ld.name, ld)
    mod = importlib.util.module_from_spec(spec)
    ld.exec_module(mod)
    return mod


def ui_changed(changed, repo=None, root=None):
    from pathlib import Path

    g = _load_tool("ui-gate")
    root = Path(root or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    inc, exc = g.patterns(root, repo or "")
    return [f for f in changed if g.match_any(inc, f) and not g.match_any(exc, f)]


SCREENS_TOOL = os.path.join(os.path.dirname(os.path.abspath(__file__)), "screens-bundle")
STG_LEASE_HOSTS = ("staging.example.com", "media.staging.example.com")


def _needs_stg_lease(row):
    if not row:
        return False
    flag = (row.get("stg_lease") or "").strip().lower()
    if flag in ("0", "false", "no"):
        return False
    if flag in ("1", "true", "yes"):
        return True
    url = (row.get("url") or "").strip()
    if not url:
        return False
    host = (urllib.parse.urlparse(url).hostname or "").lower()
    return host in STG_LEASE_HOSTS


def _stg_wake_tool():
    env = os.environ.get("SHOPAPP_STG_WAKE")
    if env is not None:
        return env if env and os.access(env, os.X_OK) else None
    found = shutil.which("shopapp-stg-wake")
    if found and os.access(found, os.X_OK):
        return found
    sib = os.path.join(os.path.dirname(os.path.abspath(__file__)), "shopapp-stg-wake")
    return sib if os.access(sib, os.X_OK) else None


def _stg_lease(cid, minutes=90):
    tool = _stg_wake_tool()
    if not tool:
        return None, ""
    tag = re.sub(r"[^a-z0-9]+", "-", cid.lower()).strip("-")[:32].strip("-")
    name = ("ci-" + tag) if tag else "ci"
    try:
        r = subprocess.run([tool, "lease", name, str(minutes)], capture_output=True, text=True)
    except OSError as e:
        return None, "develop lease refused (%s): %r\n" % (name, e)
    if r.returncode != 0:
        lines = (r.stderr or r.stdout or "").strip().splitlines()
        msg = lines[-1] if lines else "no output"
        return None, "develop lease refused (%s rc=%d): %s\n" % (name, r.returncode, msg[:200])
    return (tool, name), ""


def _stg_release(lease):
    if lease:
        try:
            subprocess.run([lease[0], "release", lease[1]], capture_output=True, text=True)
        except OSError:
            pass


SCREENS_STOP = threading.Event()


def screens_stopped(pause=None):
    if pause is None:
        pause = float(os.environ.get("CI_LOCAL_SCREENS_RETRY_PAUSE", "5"))
    return SCREENS_STOP.wait(pause) or _ENDING[0]


def screens_step(
    cid,
    changed,
    logs,
    mirror=None,
    sha=None,
    scratch=None,
    sliced=False,
    tool=None,
    base=None,
    remote=None,
):
    tool = tool or SCREENS_TOOL
    repo = None
    row = None
    try:
        row = _load_tool("screens-bundle").conf_for_changed(changed)
        repo = (row or {}).get("repo")
    except Exception:
        pass
    ui = ui_changed(changed, repo)
    if not ui:
        screens_step.skip_reason = (
            "SKIP screens: no UI file in the diff (ui-gate classification, UI-FILES.tsv incl. exclusions): %d files, e.g. %s"
            % (
                len(changed),
                ", ".join(changed[:3]),
            )
        )
        return None
    screens_step.skip_reason = ""
    t0 = time.time()
    if not os.path.exists(tool):
        return ("infra", 0, "screens tool absent on the driver (%s)" % tool)
    lst = os.path.join(logs, "screens-changed.txt")
    with open(lst, "w") as f:
        f.write("\n".join(changed) + "\n")
    if (
        remote and mirror and sha
    ):

        def attempt():
            start = time.time()
            lease, lease_note = _stg_lease(cid) if _needs_stg_lease(row) else (None, "")
            try:
                p = remote(cid, changed, mirror, sha, base)
            except Exception as e:
                p = subprocess.CompletedProcess([], 2, "", "screens on another machine: %r" % e)
            finally:
                _stg_release(lease)
            return _screens_verdict(p, start, logs, lease_note, ui)

        return _screens_twice(attempt, logs)
    co = os.path.join(scratch or logs, "screens-src")
    if mirror and sha:
        if not os.path.isdir(co):
            for c in (
                ["git", "clone", "-q", "--shared", "--no-checkout", mirror, co],
                ["git", "-C", co, "checkout", "-q", sha],
            ):
                g = subprocess.run(c, capture_output=True, text=True)
                if g.returncode:
                    open(os.path.join(logs, "screens.log"), "w").write(g.stdout + g.stderr)
                    return ("infra", time.time() - t0, "screens checkout of %s failed" % sha[:12])
    else:
        return ("infra", 0, "screens step needs the card mirror+sha to build its tip")
    lock = os.path.join(os.path.dirname(tool), "heavy-lock")
    mark = os.path.abspath(os.path.join(logs, "screens-lock.mark"))
    cmd = []
    if os.path.exists(lock):
        cmd = [lock, "--", "sh", "-c", 'date +%s.%N >"$0"; exec "$@"', mark]
    cmd += [tool, cid, "-", "--changed-file", lst, "--checkout", co]
    canon = re.sub(r"-\d{4}T\d{6}$", "", cid)
    if canon != cid:
        cmd += ["--canonical-id", canon]
    if base and mirror:
        bco = os.path.join(scratch or logs, "screens-base-src")
        tree = subprocess.run(
            ["git", "-C", mirror, "rev-parse", base + "^{tree}"], capture_output=True, text=True
        ).stdout.strip()
        if tree:
            if not os.path.isdir(bco):
                for c in (
                    ["git", "clone", "-q", "--shared", "--no-checkout", mirror, bco],
                    ["git", "-C", bco, "checkout", "-q", base],
                ):
                    g = subprocess.run(c, capture_output=True, text=True)
                    if g.returncode:
                        open(os.path.join(logs, "screens.log"), "w").write(g.stdout + g.stderr)
                        return (
                            "infra",
                            time.time() - t0,
                            "screens base checkout of %s failed" % base[:12],
                        )
            cmd += ["--base-checkout", bco, "--base-tree", tree]

    def attempt():
        start = time.time()
        if os.path.exists(mark):
            os.remove(mark)
        lease, lease_note = _stg_lease(cid) if _needs_stg_lease(row) else (None, "")
        try:
            p = run_disk_limited(cid[:36] + "-screens", cmd, co)
        except OSError as e:
            open(os.path.join(logs, "screens.log"), "w").write(
                lease_note + "screens tool did not start: %r\n" % e
            )
            return ("infra", time.time() - start, "screens tool did not start: %r" % e)
        finally:
            _stg_release(lease)
        if os.path.exists(lock):
            try:
                with open(mark) as f:
                    start = float(f.read())
            except (OSError, ValueError):
                start = time.time()
        return _screens_verdict(p, start, logs, lease_note, ui)

    return _screens_twice(attempt, logs)


def _screens_twice(attempt, logs):
    first = attempt()
    if not first or first[0] != "infra" or screens_stopped():
        return first
    print("  screens: tool error, tried once more: %s" % first[2], flush=True)
    second = attempt()
    with open(os.path.join(logs, "screens.log"), "a") as f:
        f.write("first try ended: %s\n" % first[2])
    if not second:
        return second
    return (second[0], first[1] + second[1], second[2])


def _screens_verdict(p, t0, logs, lease_note, ui):
    open(os.path.join(logs, "screens.log"), "w").write(lease_note + p.stdout + p.stderr)
    if p.returncode == 3:
        return None
    if p.returncode not in (0, 1) or "Traceback (most recent call last)" in p.stderr + p.stdout:
        last = (p.stderr.strip().splitlines() or p.stdout.strip().splitlines() or ["no output"])[-1]
        return (
            "infra",
            time.time() - t0,
            "screens tool error rc=%d: %s" % (p.returncode, last[:200]),
        )
    kn = re.search(r"^KNOWN (\d+)", p.stdout, re.M)
    return (
        "pass" if p.returncode == 0 else "fail",
        time.time() - t0,
        "screens-bundle rc=%d (%d UI files)%s"
        % (p.returncode, len(ui), " KNOWN %s" % kn.group(1) if kn else ""),
    )


SCREENS_LOG = "screens.log"


def screens_toolerr(item):
    if not item or item.get("status") != "infra":
        return ""
    why = re.sub(
        r"^screens: (INFRA )?| \(see %s\)$" % SCREENS_LOG, "", item.get("failed_step") or ""
    )
    why = re.sub(r"^screens tool error ", "", why)
    why = re.sub(r"(rc=-\d+): WAIT heavy-lock.*", r"\1 ended waiting for the browser lock", why)
    return "TOOLERR:" + (re.sub(r"[^A-Za-z0-9=:.,/-]+", "_", why).strip("_")[:80] or "unknown")


def screens_pictures(cid, root=None):
    root = (
        root
        or os.environ.get("SCREENS_OUT_ROOT")
        or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "state", "screens")
    )
    d = os.path.abspath(os.path.join(root, cid))
    found = []
    for base, _, files in os.walk(d):
        found += [os.path.join(base, f) for f in files if f.endswith(".png")]
    return sorted(found)


INBOX_TSV = "/opt/mdaai/hq/state/inbox/inbox.tsv"


def screens_alarm(cid, detail):
    inbox = os.environ.get("CI_LOCAL_INBOX", INBOX_TSV)
    try:
        with open(inbox, "a") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            f.write(
                "%s\thelper\tCI-SCREENS\tALARM\t-\tscreens step INFRA on %s (tool error, not a card RED): %s\t-\n"
                % (now_local(), cid, detail.replace("\n", " ")[:300])
            )
    except OSError:
        pass


def screens_driver(
    wt, sha, changed, out, cid, mode, jobs_filter, base=None, tool=None, remote=None
):
    if jobs_filter or mode not in ("smoke", "gate", "full"):
        return None
    try:
        sc = screens_step(
            cid, changed, out, mirror=wt, sha=sha, scratch=None, base=base, tool=tool, remote=remote
        )
    except Exception as e:
        sc = ("infra", 0, "screens step error: %r" % e)
    try:
        drop_screens_checkouts(out)
    except Exception as e:
        clean_log(os.path.dirname(os.path.abspath(out)), "FAILED screens checkouts: %r" % e)
    if not sc:
        if getattr(screens_step, "skip_reason", ""):
            print("  " + screens_step.skip_reason, flush=True)
        return None
    if sc[0] == "infra":
        if not os.path.exists(os.path.join(out, SCREENS_LOG)):
            _wlog(os.path.join(out, SCREENS_LOG), "w", "INFRA %s\n" % sc[2])
        screens_alarm(cid, sc[2])
    print("  screens: %s %s" % (sc[0], sc[2]), flush=True)
    word = "INFRA " if sc[0] == "infra" else ""
    return {
        "job": "screens",
        "status": sc[0],
        "seconds": int(sc[1]),
        "failed_step": None
        if sc[0] == "pass"
        else "screens: %s%s (see %s)" % (word, sc[2], SCREENS_LOG),
        "log": SCREENS_LOG,
    }


IOS_VECTOR_PATHS = ("spec/vectors/", "spec/lean/")
IOS_TEST_TARGET = os.environ.get("CI_LOCAL_IOS_TEST_TARGET") or "AppTests"
REPLAYS_JSON = "spec/vectors/replays.json"


def ios_vector_plan(changed, replays):
    hit = [f for f in changed if f.startswith(IOS_VECTOR_PATHS) and f != REPLAYS_JSON]
    if not hit and REPLAYS_JSON not in changed:
        return {
            "classes": None,
            "errors": [],
            "skip": "no spec/vectors or spec/lean change",
            "test_args": "",
        }
    vecs = (replays or {}).get("vectors", {})
    lean = any(f.startswith("spec/lean/") for f in hit) or REPLAYS_JSON in changed
    names = (
        sorted(vecs)
        if lean
        else sorted(
            {
                os.path.basename(f)
                for f in hit
                if f.endswith(".jsonl") and f.startswith("spec/vectors/")
            }
        )
    )
    errors, classes = [], []
    for n in names:
        ios = (vecs.get(n) or {}).get("ios")
        if not ios or not (ios.get("tests") or ios.get("gap")):
            errors.append(
                "%s: spec/vectors/replays.json has no ios replay or gap for this vector" % n
            )
            continue
        for t in ios.get("tests") or []:
            cls = os.path.splitext(os.path.basename(t))[0]
            if cls not in classes:
                classes.append(cls)
    return {
        "classes": classes,
        "errors": errors,
        "skip": "",
        "test_args": " ".join("-only-testing:%s/%s" % (IOS_TEST_TARGET, k) for k in classes),
    }


IOS_LOG = "ios-vector-replay.log"
MDAAI_OPS = "/opt/mdaai/hq/bin/main-ops"
IOS_EXTRA_REL = ("contracts", "spec/vectors")


def _wlog(path, mode, text):
    with open(path, mode) as f:
        f.write(text)


def ios_vector_replays_at(git_dir, sha):
    p = subprocess.run(
        ["git", "-C", git_dir, "show", "%s:%s" % (sha, REPLAYS_JSON)],
        capture_output=True,
        text=True,
    )
    if p.returncode != 0:
        return None, "cannot read %s at %s" % (REPLAYS_JSON, sha[:12])
    try:
        return json.loads(p.stdout), ""
    except ValueError as e:
        return None, "%s at %s is not valid JSON: %s" % (REPLAYS_JSON, sha[:12], e)


def _ios_mac_runner(cid, test_args, logs, co, ops=MDAAI_OPS):
    bg, mib = os.path.join(ops, "bg"), os.path.join(ops, "mac-ios-build.sh")
    for t in (bg, mib):
        if not os.access(t, os.R_OK):
            raise FileNotFoundError("ios vector replay tool missing: %s" % t)
    jid = "%s-iosvec" % cid
    extra = " ".join(x for x in IOS_EXTRA_REL if os.path.isdir(os.path.join(co, x)))
    cmd = [bg, jid, "--", "env", "TEST_ARGS=" + test_args, "PAR_WORKERS=2", "EXTRA_REL=" + extra]
    cmd += ["bash", mib, co, jid]
    out = []
    with _NOTES_LOCK:
        if _ENDING[0]:
            return 143
        note = note_part("mac", cid, unit="mdaai-bg-" + jid, co=co)
        p = subprocess.run(cmd, capture_output=True, text=True)
    out.append(p.stdout + p.stderr)
    try:
        while (
            p.returncode == 0 or p.returncode == 124
        ):
            p = subprocess.run([bg, "wait", jid], capture_output=True, text=True)
            out.append(p.stdout + p.stderr)
            if p.returncode != 124:
                break
    finally:
        if p.returncode != 124:
            _await_unit(note["unit"], 10)
        end_part(note)
    with open(os.path.join(logs, IOS_LOG), "a") as f:
        f.write("".join(out))
    return p.returncode


def ios_vector_replay_step(changed, logs, replays, runner=None, cid="ci", co=""):
    t0 = time.time()
    plan_ = ios_vector_plan(changed, replays)
    logp = os.path.join(logs, IOS_LOG)
    if plan_["classes"] is None:
        _wlog(logp, "w", "skipped: %s\n" % plan_["skip"])
        return None
    if plan_["errors"]:
        _wlog(logp, "w", "\n".join(plan_["errors"]) + "\n")
        return ("fail", time.time() - t0, "; ".join(plan_["errors"]))
    if not plan_["classes"]:
        _wlog(logp, "w", "all vectors are recorded ios gaps: no iOS class to run\n")
        return ("pass", time.time() - t0, "all vectors are recorded ios gaps: no iOS class to run")
    _wlog(
        logp, "w", "classes: %s\nTEST_ARGS=%s\n" % (",".join(plan_["classes"]), plan_["test_args"])
    )
    try:
        rc = (runner or _ios_mac_runner)(cid, plan_["test_args"], logs, co)
    except OSError as e:
        _wlog(logp, "a", "could not start: %s\n" % e)
        return ("fail", time.time() - t0, "ios vector replay could not start: %s" % e)
    return (
        "pass" if rc == 0 else "fail",
        time.time() - t0,
        "ios vector replay rc=%d (%s)" % (rc, ",".join(plan_["classes"])),
    )


def _extract_snapshot(git_dir, sha, dest):
    p1 = subprocess.Popen(
        ["git", "-C", git_dir, "archive", sha], stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    p2 = subprocess.Popen(
        ["tar", "-x", "-C", dest], stdin=p1.stdout, stdout=subprocess.PIPE, stderr=subprocess.PIPE
    )
    p1.stdout.close()
    _, e2 = p2.communicate()
    e1 = p1.stderr.read()
    if p1.wait() != 0:
        return "git archive %s failed rc=%d: %s" % (
            sha[:12],
            p1.returncode,
            e1.decode(errors="replace").strip()[:200],
        )
    if p2.returncode != 0:
        return "tar -x failed rc=%d: %s" % (
            p2.returncode,
            e2.decode(errors="replace").strip()[:200],
        )
    return ""


def ios_vector_driver(wt, sha, changed, out, cid, mode, jobs_filter, runner=None):
    logp = os.path.join(out, IOS_LOG)

    def skip(reason):
        _wlog(logp, "w", "skipped: %s\n" % reason)
        print("  ios-vector-replay: skipped (%s)" % reason, flush=True)

    if jobs_filter:
        return skip("--jobs filter %s" % ",".join(jobs_filter))
    if mode not in ("smoke", "gate", "full"):
        return skip("mode %s" % mode)
    pre = ios_vector_plan(changed, {})
    if pre["classes"] is None:
        return skip(pre["skip"])
    t0 = time.time()
    rj, why = ios_vector_replays_at(wt, sha)
    co = ""
    try:
        if rj is None:
            _wlog(logp, "w", why + "\n")
            iv = ("fail", 0, "ios vector replay: " + why)
        else:
            if ios_vector_plan(changed, rj)["classes"]:
                co = tempfile.mkdtemp(prefix="ci-local-iosvec-")
                why = _extract_snapshot(wt, sha, co)
                if why:
                    _wlog(logp, "w", why + "\n")
                    iv = ("fail", time.time() - t0, "ios vector replay: " + why)
                    rj = None
            if rj is not None:
                iv = ios_vector_replay_step(changed, out, rj, runner=runner, cid=cid, co=co)
                if co and os.path.isdir(os.path.join(co, ".private", "ios-build")):
                    shutil.copytree(
                        os.path.join(co, ".private", "ios-build"),
                        os.path.join(out, "ios-build"),
                        dirs_exist_ok=True,
                    )
    finally:
        if co:
            shutil.rmtree(co, ignore_errors=True)
    if iv is None:
        return skip("no spec/vectors or spec/lean change")
    print("  ios-vector-replay: %s %s" % (iv[0], iv[2]), flush=True)
    item = {
        "job": "ios-vector-replay",
        "status": iv[0],
        "seconds": int(iv[1]),
        "failed_step": None
        if iv[0] == "pass"
        else "ios-vector-replay: %s (see %s)" % (iv[2], IOS_LOG),
        "log": IOS_LOG,
    }
    return item


def cmd_remote_run(a):
    if not valid_scratch(a.scratch):
        print("refusing scratch outside %s/<ID>-<ts>: %s" % (ROOTS, a.scratch))
        return 2
    os.umask(0o022)
    part = getattr(a, "part", "")
    if part and not re.match(r"^[\w-]+$", part):
        print("refusing part name %r" % part)
        return 2
    alive_path, alive = os.path.join(a.scratch, "parts.lock"), None
    if part:
        alive = open(alive_path, "a")
        fcntl.flock(alive, fcntl.LOCK_SH)
    src = os.path.join(a.scratch, "plan-src" + ("-" + part if part else ""))
    plan_checkout(a.mirror, a.sha, src)
    changed = [
        f
        for f in subprocess.run(
            ["git", "-C", a.mirror, "diff", "--name-only", a.base, a.sha],
            check=True,
            capture_output=True,
            text=True,
        ).stdout.splitlines()
        if f
    ]
    jobs_filter = [j for j in (a.jobs or "").split(",") if j]
    a.mode = core_mode(a.mode)
    RUST_GATE[0] = not getattr(a, "no_cache", False)
    cached_n = [0]
    r = Runner(a)
    if os.path.realpath(a.cache).startswith((ROOT + "/", HOST_B_DISK + "/")):
        admit_disk(a.cache, r.log, free_fn=lambda: tmpfs_free_gb(a.cache))
    try:
        p = plan(src, a.mode, changed, jobs_filter)
    except Unreproducible as e:
        r.log("REFUSED %s" % e)
        json.dump(
            {"refused": str(e), "results": []},
            open(os.path.join(r.logs, results_name(part)), "w"),
        )
        return 3
    selected_runs = p["run"]
    if getattr(a, "slice_json", ""):
        sl = json.loads(a.slice_json)
        sliced = []
        for wf, wfd, jid, job, mats in selected_runs:
            if jid not in sl:
                continue
            ixs = sl[jid]
            sub = list(mats) if ixs is None else [mats[i] for i in ixs if 0 <= i < len(mats)]
            if sub:
                sliced.append((wf, wfd, jid, job, sub))
        selected_runs = sliced
    r.log(
        "mode=%s sha=%s base=%s changed=%d files; jobs: %s"
        % (
            a.mode,
            a.sha[:12],
            a.base[:12],
            len(changed),
            ", ".join("%s x%d" % (j[2], len(j[4])) for j in selected_runs),
        )
    )
    for label, why in p["skip"]:
        r.log("SKIP  %s: %s" % (label, why))
    try:
        r.tools.postgres()
    except Exception as e:
        r.log("ERROR postgres 18 userspace install: %r" % e)
        return 2
    use_cache = not getattr(a, "no_cache", False) and (
        a.mode != "full" or FULL_CACHE[0]
    )
    keys = {}
    label_keys = {}
    part_keys = {}
    if getattr(a, "part_reuse", ""):
        use_cache = False
        snap = part_load(a.part_reuse)
        try:
            pk = PartKeys(a.mirror, a.sha, a.base, snap["repo"], snap["rows"]) if snap else None
            for _, _, jid, job, mats in selected_runs if pk else []:
                scan = jid == "check" and a.mode in ("smoke", "gate") and not jobs_filter
                crates = p["targets"] if jid == "rust-backend" else []
                for m in mats:
                    label = instance_label(jid, m)
                    part_keys[label] = pk.key(label, jid, [job, m, crates, scan])
        except Exception as e:
            part_keys = {}
            r.log("part reuse: no keys: %r" % e)
        if not part_keys:
            r.log("part reuse: nothing usable, every part runs")
        kept = []
        for wf, wfd, jid, job, mats in selected_runs:
            left = []
            for m in mats:
                label = instance_label(jid, m)
                key = part_keys.get(label)
                hit = snap["green"].get(key) if key and snap.get("read") is True else None
                if part_green(hit, key, label):
                    r.record(label, "kept", 0, log=hit["log"], key=key)
                    r.log("reused (inputs unchanged): %s from %s" % (label, hit["log"]))
                    cached_n[0] += 1
                else:
                    left.append(m)
            if left:
                kept.append((wf, wfd, jid, job, left))
        selected_runs = kept
    if use_cache:
        entries = tree_entries(a.mirror, a.sha)
        kept = []
        for run in selected_runs:
            wf, wfd, jid, job, mats = run
            full_job = len(mats) == len(next(j[4] for j in p["run"] if j[2] == jid))
            key = cache_key(
                jid,
                entries,
                flavor="%s|%s" % (a.mode, a.base if jid in BASE_READERS else "")
                + (
                    "|%s:%s" % (TARGETED_VERSION, ",".join(p["targets"]))
                    if jid == "rust-backend" and p.get("targets")
                    else ""
                ),
            )
            hit = cache_get(a.cache, key) if full_job or part else None
            if part and not hit:
                own = ["%s-%s" % (key, slug(instance_label(jid, m))) for m in mats]
                hit = all(cache_get(a.cache, k) for k in own)
            if hit:
                for m in mats:
                    r.record(
                        instance_label(jid, m), "kept", 0, log="cached green %s" % key, key=key
                    )
                r.log("kept (same-input pass reused, no rerun): %s %s" % (jid, key))
                cached_n[0] += len(mats)
            else:
                kept.append(run)
                if full_job:
                    keys[jid] = key
                elif part:
                    for m in mats:
                        lab = instance_label(jid, m)
                        label_keys[lab] = "%s-%s" % (key, slug(lab))
        selected_runs = kept
    order = {"rust-backend": 0, "backend-tests": 1, "web-tests": 2}
    runs = sorted(selected_runs, key=lambda j: order.get(j[2], 9))
    t0 = time.time()

    def on_term(sig, frm):
        r.log("signal %d: stopping" % sig)
        r.shutdown()
        sys.exit(130)

    signal.signal(signal.SIGTERM, on_term)
    signal.signal(signal.SIGHUP, on_term)

    def watchdog():
        if not stdin_watch(0, a.driver_pid):
            r.log("stdin EOF but driver pid %d is alive: ignoring (no kill)" % a.driver_pid)
            return
        try:
            r.log("driver gone (stdin EOF): stopping and cleaning %s" % a.scratch)
            r.shutdown()
            sys.stdout = open(os.devnull, "w")
            if alive is None or last_part_out(alive, alive_path):
                cmd_cleanup(argparse.Namespace(scratch=a.scratch, mirror=a.mirror))
        finally:
            os._exit(130)

    if a.watch_stdin:
        threading.Thread(target=watchdog, daemon=True).start()
    threads = []
    try:
        for wf, wfd, jid, job, mats in runs:
            extra = []
            if jid == "check" and a.mode in ("smoke", "gate") and not jobs_filter:
                extra = [{"name": n, "run": s} for n, s in SMOKE_SCANNERS]
            th = threading.Thread(target=r.run_job, args=(wf, wfd, jid, job, mats, extra))
            th.start()
            threads.append(th)
        for th in threads:
            th.join()
    finally:
        peak_gb = r.peak_ram_gb()
        held_gb = round(r.held_peak / 2.0**30, 2)
        r.shutdown()
    expected = sum(len(j[4]) for j in runs) + cached_n[0]
    for jid, key in keys.items():
        mine = [x for x in r.results if x["job"] == jid or x["job"].startswith(jid + " (")]
        if mine and all(x["status"] == "pass" for x in mine):
            cache_put(a.cache, key, {"job": jid, "key": key, "sha": a.sha, "ts": int(time.time())})
    for x in r.results:
        if x["job"] in label_keys and x["status"] == "pass":
            k = label_keys[x["job"]]
            cache_put(a.cache, k, {"job": x["job"], "key": k, "sha": a.sha, "ts": int(time.time())})
    for x in r.results:
        if x["job"] in part_keys and x["status"] in ("pass", "fail"):
            x["part_key"] = part_keys[x["job"]]
    green = len(r.results) == expected and all(gating_pass(x) for x in r.results)
    json.dump(
        {
            "mode": a.mode,
            "sha": a.sha,
            "base": a.base,
            "changed": changed,
            "skipped": p["skip"],
            "seconds": int(time.time() - t0),
            "peak_ram_gb": peak_gb,
            "held_ram_gb": held_gb,
            "host": r.host_label or socket.gethostname(),
            "green": green,
            "results": r.results,
        },
        open(os.path.join(r.logs, results_name(part)), "w"),
        indent=1,
    )
    kept_n = sum(x["status"] == "kept" for x in r.results)
    r.log(
        "%s %d/%d in %ds (peak=%.2fG)%s"
        % (
            "GREEN" if green else "RED",
            sum(x["status"] == "pass" for x in r.results),
            len(r.results),
            time.time() - t0,
            peak_gb,
            (" kept %d" % kept_n) if kept_n else "",
        )
    )
    return 0 if green else 1


def live_open_paths(proc_root="/proc"):
    import glob

    out = []
    for p in glob.glob(os.path.join(proc_root, "[0-9]*")):
        for link in ("/cwd", "/root"):
            try:
                out.append(os.readlink(p + link))
            except OSError:
                pass
        try:
            for fd in os.listdir(p + "/fd"):
                try:
                    t = os.readlink(p + "/fd/" + fd)
                    if t.startswith("/"):
                        out.append(t)
                except OSError:
                    pass
        except OSError:
            pass
    return out


def dir_has_live_proc(path, open_paths=None, use_fuser=True):
    real = os.path.realpath(path)
    for t in open_paths if open_paths is not None else live_open_paths():
        if t == path or t.startswith(path + "/") or t == real or t.startswith(real + "/"):
            return True
    if use_fuser:
        fuser = shutil.which("fuser")
        if fuser and subprocess.run([fuser, "-s", path]).returncode == 0:
            return True
    return False


def _rm_run_dir(d):
    r = subprocess.run(["rm", "-rf", d], capture_output=True, text=True, errors="replace")
    if r.returncode != 0 and os.path.exists(d):
        subprocess.run(["chmod", "-R", "u+w", d], capture_output=True)
        shutil.rmtree(d, ignore_errors=True)
    return (r.stderr.strip()[-200:] or "still there") if os.path.lexists(d) else ""


TRASH = ".trash"
SHM = "/dev/shm"
SCREENS_CHECKOUTS = ("screens-src", "screens-base-src")


def clean_log(root, msg):
    try:
        with open(os.path.join(root, "cleanup.log"), "a") as f:
            f.write("%s %s\n" % (now_local(), msg))
    except OSError:
        pass


def trash_run_dir(d, root=None):
    d = os.path.abspath(d)
    t = os.path.join(root or os.path.dirname(d), TRASH)
    try:
        os.makedirs(t, exist_ok=True)
        if os.path.islink(t):
            return None
        dst = os.path.join(t, "%s.%d.%d" % (os.path.basename(d), os.getpid(), time.time_ns()))
        os.rename(d, dst)
        return dst
    except OSError:
        return None


def empty_trash(root):
    t = os.path.join(root, TRASH)
    failed = set()
    while os.path.isdir(t) and not os.path.islink(t):
        todo = sorted(set(os.listdir(t)) - failed)
        if not todo:
            return
        for n in todo:
            why = _rm_run_dir(os.path.join(t, n))
            if why:
                failed.add(n)
                clean_log(root, "FAILED to delete %s: %s" % (os.path.join(t, n), why))


def drop_screens_checkouts(out):
    dirs = [d for d in (os.path.join(out, n) for n in SCREENS_CHECKOUTS) if os.path.isdir(d)]
    if not dirs:
        return
    root = os.path.dirname(os.path.abspath(out))
    paths = live_open_paths()
    for d in dirs:
        if dir_has_live_proc(d, paths, use_fuser=False):
            clean_log(root, "kept %s: a process still uses it" % d)
        elif not trash_run_dir(d, root):
            clean_log(root, "FAILED to move %s to the trash" % d)


def ok_log_names(ok_dir):
    names = set()
    if ok_dir and os.path.isdir(ok_dir):
        for fn in os.listdir(ok_dir):
            if fn.endswith(".ok"):
                d = read_ok(os.path.join(ok_dir, fn)) or {}
                if d.get("log"):
                    names.add(os.path.basename(d["log"].rstrip("/")))
    return names


def clean_needed(root, keep_per_card):
    try:
        if os.path.isdir(os.path.join(root, TRASH)) and os.listdir(os.path.join(root, TRASH)):
            return True
        n = {}
        for name in os.listdir(root):
            m = RUN_ID_TS.match(name)
            if m:
                n[m.group(1)] = n.get(m.group(1), 0) + 1
    except OSError:
        return False
    return any(v > keep_per_card for v in n.values())


def _job_core():
    src = globals().get("__file__") or ""
    if not os.path.isfile(src):
        return None
    d = os.path.expanduser("~/.cache/ci-local-clean")
    try:
        with open(src, "rb") as f:
            body = f.read()
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, "core-%s.py" % hashlib.sha256(body).hexdigest()[:16])
        if os.path.exists(dst):
            os.utime(dst)
        else:
            tmp = "%s.%d.%d" % (dst, os.getpid(), threading.get_ident())
            with open(tmp, "wb") as f:
                f.write(body)
            os.replace(tmp, dst)
    except OSError:
        return None
    for n in os.listdir(d):
        p = os.path.join(d, n)
        try:
            if n.startswith("core-") and time.time() - os.path.getmtime(p) > 7 * 86400:
                os.unlink(p)
        except (
            OSError
        ):
            pass
    return dst


def _on_tmpfs(path):
    best = ("", "")
    try:
        with open("/proc/mounts") as f:
            for l in f:
                _, mp, fs = l.split()[:3]
                if (os.path.realpath(path) + "/").startswith(mp.rstrip("/") + "/"):
                    best = max(best, (mp, fs), key=lambda x: len(x[0]))
    except (OSError, ValueError):
        pass
    return best[1] == "tmpfs"


def keep_red(d, red_keep_s, now):
    p = os.path.join(d, "results.json")
    try:
        with open(p) as f:
            doc = json.load(f)
        if isinstance(doc, dict) and "refused" not in doc and doc.get("green") is True:
            return False
    except (OSError, ValueError, TypeError):
        pass
    for target in (p, d):
        try:
            return now - os.path.getmtime(target) < red_keep_s
        except OSError:
            pass
    return True


def start_clean(
    root,
    keep_per_card,
    max_age_s,
    mirror=None,
    protect=(),
    ok_dir=None,
    core=None,
    red_keep_s=0,
):
    root = os.path.abspath(root)
    argv = ["clean", "--root", root, "--keep-per-card", str(keep_per_card)]
    argv += ["--max-age", str(max_age_s)]
    argv += ["--red-keep", str(red_keep_s)] if red_keep_s > 0 else []
    for flag, val in (("--mirror", mirror), ("--ok-dir", ok_dir)):
        argv += [flag, os.path.abspath(val)] if val else []
    for p in protect:
        argv += ["--protect", p]
    core = core or _job_core()
    why = "no systemd-run" if core else "no copy of ci_local_core.py for the job"
    if core and shutil.which("systemd-run"):
        low = [] if _on_tmpfs(root) else ["IOSchedulingClass=idle", "CPUWeight=1", "Nice=19"]
        cmd = ["systemd-run", "--user", "--collect", "--no-block", "-q"]
        cmd += ["--unit=ci-local-clean-%d-%d" % (os.getpid(), time.time_ns())]
        cmd += [x for prop in low for x in ("-p", prop)]
        cmd += ["--setenv=PATH=" + os.environ.get("PATH", os.defpath)]
        env = dict(os.environ)
        env.setdefault("XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid())
        try:
            r = subprocess.run(
                cmd + [sys.executable, core] + argv,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                env=env,
                timeout=10,
            )
            if r.returncode == 0:
                return "job"
            why = r.stderr.decode(errors="replace").strip()[-200:]
        except (
            subprocess.TimeoutExpired
        ):
            clean_log(root, "clean-up job: no answer from systemd in 10 s, left to the next run")
            return "skipped"
        except OSError as e:
            why = repr(e)
    clean_log(root, "clean-up in the foreground: %s" % why)
    main(argv)
    return "foreground"


def cmd_clean(a):
    try:
        empty_trash(SHM)
    except OSError as e:
        clean_log(a.root, "FAILED to empty the trash in %s: %r" % (SHM, e))
    try:
        prune_run_dirs(
            a.root,
            keep_per_card=a.keep_per_card,
            max_age_s=a.max_age,
            protect=lambda: set(a.protect) | ok_log_names(a.ok_dir),
            mirror=a.mirror,
            red_keep_s=a.red_keep,
        )
    except Exception as e:
        clean_log(a.root, "FAILED clean-up: %r" % e)
    return 0


def prune_run_dirs(
    root,
    keep_per_card=1,
    max_age_s=7200,
    protect=(),
    now=None,
    is_live=None,
    mirror=None,
    red_keep_s=0,
):
    if not os.path.isdir(root):
        return []
    with open(os.path.join(root, ".clean.lock"), "a") as lk:
        fcntl.flock(lk, fcntl.LOCK_EX)
        removed = _prune_locked(
            root,
            keep_per_card,
            max_age_s,
            protect() if callable(protect) else protect,
            time.time() if now is None else now,
            is_live,
            mirror,
            red_keep_s,
        )
        empty_trash(root)
    return removed


def _prune_locked(root, keep_per_card, max_age_s, protect, now, is_live, mirror, red_keep_s):
    recheck = is_live is None
    if is_live is None:
        paths = live_open_paths()
        is_live = lambda d: dir_has_live_proc(d, paths, use_fuser=False)
    moved = {}
    prot = {os.path.basename(p.rstrip("/")) for p in protect} | {
        os.path.realpath(p) for p in protect if os.path.exists(p)
    }
    removed = []
    if os.path.isdir(root):
        by_card = {}
        for name in sorted(os.listdir(root)):
            m = RUN_ID_TS.match(name)
            if m:
                d = os.path.join(root, name)
                if os.path.isdir(d) and not os.path.islink(d):
                    by_card.setdefault(m.group(1), []).append((m.group(2), name, d))
        for _, items in by_card.items():
            items.sort()
            older = items[:-keep_per_card] if keep_per_card > 0 else items
            for _, name, d in older:
                if name in prot or os.path.realpath(d) in prot:
                    continue
                try:
                    age = now - os.path.getmtime(d)
                except OSError:
                    continue
                if age <= max_age_s or is_live(d):
                    continue
                if red_keep_s > 0 and keep_red(d, red_keep_s, now):
                    continue
                gone = trash_run_dir(d)
                if gone:
                    moved[name] = (d, gone)
                    continue
                why = _rm_run_dir(d)
                if why:
                    clean_log(root, "FAILED to delete %s: %s" % (d, why))
                else:
                    removed.append(name)
    if moved and recheck:
        paths = live_open_paths()
        for name, (d, gone) in list(moved.items()):
            if dir_has_live_proc(gone, paths, use_fuser=False):
                try:
                    os.rename(gone, d)
                    del moved[name]
                except OSError as e:
                    clean_log(root, "FAILED to put back %s: %s" % (gone, e))
    removed += list(moved)
    if mirror and os.path.isdir(mirror) and os.path.isdir(root):
        refs = subprocess.run(
            ["git", "-C", mirror, "for-each-ref", "--format=%(refname)", "refs/ci-local/run/"],
            capture_output=True,
            text=True,
        ).stdout.split()
        for ref in refs:
            tail = ref[len("refs/ci-local/run/") :]
            rname = tail[:-5] if tail.endswith("-base") else tail
            if (
                RUN_ID_TS.match(rname)
                and rname not in prot
                and not os.path.exists(os.path.join(root, rname))
            ):
                subprocess.run(["git", "-C", mirror, "update-ref", "-d", ref], capture_output=True)
    return removed


def stdin_watch(fd, driver_pid=0):
    try:
        while os.read(fd, 4096):
            pass
    except OSError:
        pass
    return not (driver_pid and os.path.exists("/proc/%d" % driver_pid))


def cmd_cleanup(a):
    if not valid_scratch(a.scratch):
        print("refusing to delete %s" % a.scratch)
        return 2
    s = os.path.realpath(a.scratch) if os.path.exists(a.scratch) else os.path.abspath(a.scratch)
    root_dir = os.path.dirname(os.path.abspath(a.scratch))
    name = os.path.basename(a.scratch)
    core = _job_core()
    shm = os.path.join(SHM, "cilocal-" + name)
    try:
        stop_databases([s, shm])
    except Exception as e:
        print("ci-local: WARN database stop: %r" % e)
    for d in (s, shm):
        if os.path.isdir(d) and not trash_run_dir(d):
            _rm_run_dir(d)
    if os.path.isdir(a.mirror):
        refs = subprocess.run(
            [
                "git",
                "-C",
                a.mirror,
                "for-each-ref",
                "--format=%(refname)",
                "refs/ci-local/run/" + name,
            ],
            capture_output=True,
            text=True,
        ).stdout.split()
        for ref in refs:
            subprocess.run(["git", "-C", a.mirror, "update-ref", "-d", ref], capture_output=True)
    start_clean(
        root_dir,
        keep_per_card=int(os.environ.get("CI_LOCAL_KEEP_RUNS", "1")),
        max_age_s=int(os.environ.get("CI_LOCAL_MAX_AGE_S", "7200")),
        mirror=a.mirror,
        core=core,
    )
    print("cleaned %s" % name if not os.path.exists(s) else "LEFTOVER %s" % s)
    return 0 if not os.path.exists(s) else 1


def cmd_prune(a):
    if a.detach:
        print("prune: " + start_clean(a.root, a.keep_per_card, a.max_age, mirror=a.mirror))
        return 0
    removed = prune_run_dirs(
        a.root, keep_per_card=a.keep_per_card, max_age_s=a.max_age, mirror=a.mirror
    )
    print("pruned %d" % len(removed) + ((" " + ",".join(removed[:10])) if removed else ""))
    return 0


def cmd_plan(a):
    changed = [f for f in (a.changed or "").split(",") if f]
    try:
        p = plan(a.src, core_mode(a.mode), changed, [j for j in (a.jobs or "").split(",") if j])
    except Unreproducible as e:
        print("REFUSED %s" % e)
        return 3
    for wf, wfd, jid, job, mats in p["run"]:
        for m in mats:
            print("RUN  %s [%s]" % (instance_label(jid, m), wf))
    for label, why in p["skip"]:
        print("SKIP %s: %s" % (label, why))
    return 0


def _mount_of(path):
    path = os.path.realpath(path)
    while not os.path.ismount(path):
        path = os.path.dirname(path)
    return path


def _trim_one_cache(cache, cap_gb, dry_run):
    free = tmpfs_free_gb(cache) or 0
    if dry_run:
        base = os.path.join(cache, "home", ".cache", "shopapp-android", "checkouts")
        gone = trim_checkouts(cache, free, rm=lambda p, ignore_errors=True: None)
        freed = sum(_dir_gb(os.path.join(base, d)) for d in gone)
        for d in gone:
            print("ci-local: WOULD TRIM checkout %s" % d)
        _, before, after = trim_cache_total(
            cache, cap_gb=cap_gb, du=_disk_gb, dry_run=True, credit_gb=freed
        )
        print("DRYRUN _cache before=%.1fG after=%.1fG" % (before + freed, after))
        return before + freed, after
    trim_checkouts(cache, free)
    return trim_cache_total(cache, cap_gb=cap_gb, du=_disk_gb)[1:]


def _trim_folder(folder, tight, dry_run):
    rule = cache_row(folder).get("rule")
    if rule == "slots":
        return trim_cards_disk(folder, dry_run=dry_run)
    if rule != "ci-cache":
        raise ValueError("no rule in the table says what may go")
    short = shutil.disk_usage(folder).free / 2.0**30 < cache_limit(folder, "free", 0)
    return _trim_one_cache(folder, cache_cap(folder, tight or short), dry_run)


def cmd_trim_cache(a):
    if not a.every_root and not a.folder:
        _trim_one_cache(a.cache, cache_cap(a.cache) if a.cap_gb is None else a.cap_gb, a.dry_run)
        return 0
    rc, mounts = 0, []
    for cache in a.folder or [os.path.join(r, "_cache") for r in ROOTS]:
        if not os.path.isdir(cache):
            continue
        print("ci-local: trim %s" % cache)
        try:
            if a.folder:
                print(
                    "TRIMMED-FOLDER %s %.1f %.1f"
                    % ((cache,) + _trim_folder(cache, a.tight, a.dry_run))
                )
            else:
                cap = cache_cap(cache, a.tight) if a.cap_gb is None else a.cap_gb
                _trim_one_cache(cache, cap, a.dry_run)
        except Exception as e:
            print("ci-local: trim of %s failed: %r" % (cache, e))
            rc = 1
        if _mount_of(cache) not in mounts:
            mounts.append(_mount_of(cache))
    for m in mounts:
        print("TRIMMED-MOUNT %s" % m)
    return rc


def main(argv=None):
    ap = argparse.ArgumentParser(prog="ci_local_core")
    sp = ap.add_subparsers(dest="cmd", required=True)
    g = sp.add_parser("gate")
    g.add_argument("--repo", required=True)
    g.add_argument("--id", required=True)
    g.add_argument("--tip", required=True)
    g.add_argument("--base", required=True)
    g.add_argument(
        "--state",
        default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "state"),
    )
    r = sp.add_parser("remote-run")
    for k in ("scratch", "mirror", "sha", "base"):
        r.add_argument("--" + k, required=True)
    r.add_argument("--cache", default=CACHE)
    r.add_argument("--mode", choices=MODES, default="smoke")
    r.add_argument(
        "--no-cache", action="store_true", help="ignore + do not read the green-result cache"
    )
    r.add_argument(
        "--no-fail-fast", action="store_true", help="let sibling shards finish after a failure"
    )
    r.add_argument("--jobs", default="")
    r.add_argument(
        "--slice-json", default="", help="JSON {job_id: [matrix_idx, ...]} subset for split runs"
    )
    r.add_argument(
        "--host-label", default="", help="host tag recorded in logs/results (host-main|host-b)"
    )
    r.add_argument(
        "--part-reuse",
        default="",
        help="snapshot of the green parts store; replaces the job cache",
    )
    r.add_argument(
        "--part",
        default="",
        help="name of this process when a run is several (host-c, one memory group each)",
    )
    r.add_argument("--parallel", type=int, default=6)
    r.add_argument("--cargo-jobs", type=int, default=12)
    r.add_argument(
        "--driver-pid",
        type=int,
        default=0,
        help="with --watch-stdin: stdin EOF only stops the run if this pid is gone",
    )
    r.add_argument(
        "--watch-stdin", action="store_true", help="stop + clean when stdin hits EOF (driver gone)"
    )
    c = sp.add_parser("cleanup")
    c.add_argument("--scratch", required=True)
    c.add_argument("--mirror", default=CACHE + "/mirror.git")
    pr = sp.add_parser("prune")
    pr.add_argument("--root", default=ROOT)
    pr.add_argument("--mirror", default=CACHE + "/mirror.git")
    pr.add_argument(
        "--keep-per-card", type=int, default=int(os.environ.get("CI_LOCAL_KEEP_RUNS", "1"))
    )
    pr.add_argument(
        "--max-age", type=int, default=int(os.environ.get("CI_LOCAL_MAX_AGE_S", "7200"))
    )
    pr.add_argument("--detach", action="store_true", help="as its own systemd user job")
    cl = sp.add_parser("clean")
    cl.add_argument("--root", required=True)
    cl.add_argument("--keep-per-card", type=int, required=True)
    cl.add_argument("--max-age", type=int, required=True)
    cl.add_argument("--mirror", default=None)
    cl.add_argument("--ok-dir", default=None)
    cl.add_argument("--red-keep", type=float, default=0)
    cl.add_argument("--protect", action="append", default=[])
    tt = sp.add_parser("trim-cache")
    tt.add_argument("--cache", default=CACHE)
    tt.add_argument("--cap-gb", type=float, help="default: the table in MACHINES.md")
    tt.add_argument("--folder", action="append", help="a folder of the table, by its own rule")
    tt.add_argument("--tight", action="store_true", help="the disk is over its mark: limit `full`")
    tt.add_argument("--dry-run", action="store_true")
    tt.add_argument(
        "--every-root",
        action="store_true",
        help="every ci-local _cache on this machine, not --cache",
    )
    p = sp.add_parser("plan")
    p.add_argument("--src", required=True)
    p.add_argument("--mode", choices=MODES, default="smoke")
    p.add_argument("--changed", default="")
    p.add_argument("--jobs", default="")
    a = ap.parse_args(argv)
    return {
        "gate": cmd_gate,
        "remote-run": cmd_remote_run,
        "cleanup": cmd_cleanup,
        "prune": cmd_prune,
        "clean": cmd_clean,
        "plan": cmd_plan,
        "trim-cache": cmd_trim_cache,
    }[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())


def _git_ok(wt, *args):
    r = subprocess.run(["git", "-C", wt] + list(args), capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def green_path(state, repo):
    return os.path.join(state, "ci-local", "green", repo)


def read_green(state, repo, wt):
    try:
        s = open(green_path(state, repo)).read().split()[0]
    except (OSError, IndexError):
        return None
    if not re.fullmatch(r"[0-9a-f]{40}", s):
        return None
    rc, out = _git_ok(wt, "rev-parse", "--verify", "-q", s + "^{commit}")
    return out if rc == 0 and out else None


def write_green(state, repo, sha):
    p = green_path(state, repo)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p + ".tmp", "w") as f:
        f.write(sha + "\n")
    os.replace(p + ".tmp", p)


def _is_anc(wt, a, b):
    return _git_ok(wt, "merge-base", "--is-ancestor", a, b)[0] == 0


def choose_base(wt, snap, base, state, repo, origin_ref="refs/remotes/origin/develop"):
    rc, rb = _git_ok(wt, "merge-base", snap, origin_ref)
    if rc != 0 or not rb:
        return base, None
    w = read_green(state, repo, wt)
    label, target = "origin", rb
    if w and w != rb and _is_anc(wt, w, snap) and _is_anc(wt, rb, w):
        rc2, wb = _git_ok(wt, "merge-base", snap, w)
        if rc2 == 0 and wb:
            label, target = "watermark", wb
    if target != base and _is_anc(wt, target, base):
        return target, label
    return base, (label if label == "watermark" else None)


def green_commit_to_write(wt, tested_tree, main_repo, commit, mode, rc, jobs):
    run = dict(LAST_RUN)
    LAST_RUN.clear()
    if rc == 1 and not jobs and mode in ("full", "final") and run:
        try:
            for row in note_late_red(wt, os.path.basename(main_repo), run):
                print("ci-local: lost minutes: " + row.replace("\t", " | "))
        except Exception as e:
            print("ci-local: lost minutes not written (%r)" % e)
    if rc != 0 or jobs or mode not in ("full", "final"):
        return None
    c, h = _git_ok(
        wt,
        "rev-parse",
        "--verify",
        "-q",
        ((commit or "") or _git_ok(main_repo, "rev-parse", "HEAD")[1]) + "^{commit}",
    )
    if c != 0 or not h:
        return None
    return h if _git_ok(wt, "rev-parse", h + "^{tree}")[1] == tested_tree else None
