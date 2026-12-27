#!/usr/bin/env python3
# testfiles_gate.py: refuses a brief that changes code but leaves a test of that code off its file list.
# The worker launcher and the card gate call it before work starts.
# Without it, a worker breaks a test that it is not allowed to update.
import fnmatch
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
GENERIC = {"index", "main", "mod", "root", "lib", "utils", "util", "types", "app", "config", "test"}
TEST_DIRS = {"test", "tests", "__tests__", "spec", "e2e", "androidTest"}
TEST_NAMES = [
    "*Test.kt",
    "*Tests.swift",
    "*_test.*",
    "test_*.py",
    "*.test.*",
    "*.spec.*",
    "test-*.sh",
]
DOC_EXT = (".md", ".txt", ".tsv", ".json", ".cfg", ".tla", ".yml", ".yaml", ".csv")
ROOTS = {
    "build.zig",
    "src/root.zig",
}
REGISTRY = "scripts/verify-policy.json"
JS_EXT = (".js", ".mjs", ".cjs", ".ts", ".tsx", ".jsx", ".mts")
TEST_PATHSPECS = [
    ":(glob)**/test/**",
    ":(glob)**/tests/**",
    ":(glob)**/__tests__/**",
    ":(glob)**/spec/**",
    ":(glob)**/e2e/**",
    ":(glob)**/androidTest/**",
    ":(glob)**/*Test.kt",
    ":(glob)**/*Tests.swift",
    ":(glob)**/*_test.*",
    ":(glob)**/test_*.py",
    ":(glob)**/*.test.*",
    ":(glob)**/*.spec.*",
    ":(glob)**/test-*.sh",
]
MAX_NAMED = 8
MAX_HITS_REF = 6
MAX_IMPORTERS = 2


def sh(args, cwd, check=False):
    p = subprocess.run(args, cwd=cwd, capture_output=True, text=True, errors="replace")
    if check and p.returncode not in (0, 1):
        raise RuntimeError(f"{' '.join(args[:3])}: {p.stderr.strip()[:200]}")
    return p


def is_test(path, strict=False):
    parts = path.split("/")
    dirs = TEST_DIRS - {"e2e"} if strict else TEST_DIRS
    if any(d in dirs for d in parts[:-1]):
        return True
    return any(fnmatch.fnmatch(parts[-1], g) for g in TEST_NAMES)


def line_val(text, key):
    m = re.search(r"(?m)^[ \t]*(?:[-*][ \t]+)?`?" + key + r"[ \t]*:?[ \t]+(\S.*)$", text)
    return m.group(1).strip() if m else None


def toks(text, key):
    out = []
    for m in re.finditer(r"(?m)^[ \t]*" + key + r":(.*)$", text):
        for t in re.split(r"[\s;,()`'\"]+", m.group(1)):
            t = t.strip(".:")
            if t and not t.startswith("http") and ("/" in t or "." in t):
                out.append(t)
    return out


def task_block(text):
    m = re.search(r"(?m)^TASK:(.*)$", text)
    if not m:
        return ""
    rest = text[m.end() :]
    end = re.search(r"(?m)^[A-Z][A-Z0-9_-]{2,}:", rest)
    return m.group(1) + "\n" + (rest[: end.start()] if end else rest)


def literals(task):
    out = []
    for m in re.finditer(r'"([^"\n]{8,})"', task):
        s = m.group(1)
        if s not in out:
            out.append(s)
    return out


def resolve_repo(text, repo_dir, ref):
    repos = {}
    try:
        sys.path.insert(0, HERE)
        import cutgate

        repos = cutgate.REPOS
    except Exception:
        repos = {}
    if repo_dir:
        return repo_dir, ref or "HEAD"
    m = re.search(r"(?m)^REPO:?[ \t]+(\S+)", text)
    val = m.group(1) if m else None
    if not val:
        m = re.search(r"(?m)^[ \t]*(?:[-*][ \t]+)?`?WORKTREE:[ \t]*card-worktree[ \t]+(\S+)", text)
        val = m.group(1) if m else None
    if not val:
        return None, None
    val = val.rstrip("/")
    if val.startswith("/"):
        for r in repos.values():
            if r.get("path") == val:
                return val, ref or r.get("ref") or "HEAD"
        return val, ref or "HEAD"
    for k, r in repos.items():
        if val == k or val in r.get("match", []):
            return r["path"], ref or r.get("ref") or "HEAD"
    return None, None


def ere(s):
    return "".join("\\" + c if c in ".[]()*+?{}|^$\\" else c for c in s)


def norm(name):
    return re.sub(r"[-_.]", "", name).lower()


def sibling(stem, tb):
    ns = norm(stem)
    if re.search(r"\.(test|spec)\.", tb):
        return norm(re.split(r"\.(?:test|spec)\.", tb)[0]) == ns
    t = tb.rsplit(".", 1)[0]
    if norm(t) in (ns + "test", ns + "tests", "test" + ns, ns + "spec"):
        return True
    m = re.fullmatch(r"([A-Z][a-z0-9]+(?:[A-Z][a-z0-9]+)+)Tests?", t)
    return bool(m) and len(m.group(1)) >= 8 and stem.startswith(m.group(1))


def module_prefix(path):
    parts = path.split("/")
    for d in ("src", "test", "tests", "__tests__"):
        if d in parts[:-1]:
            return "/".join(parts[: parts.index(d)])
    return "/".join(parts[:-1])


QUOTED = re.compile(r"""["']([^"'\s]+)["']""")
IMPORT_LINE = r"(@import|import|require|from |#include|source |\$[A-Za-z_({][^/ ]*/)"


def specs(line):
    out = [q for q in QUOTED.findall(line)]
    out += re.findall(r"\$[A-Za-z_({][^/\s\"']*/([^\s\"';)]+)", line)
    m = re.match(r"\s*(?:from\s+([\w.]+)\s+import|import\s+([\w.]+))", line)
    if m:
        mod = m.group(1) or m.group(2)
        if not mod.startswith("."):
            out.append(mod.replace(".", "/") + ".py")
    return out


def refers(test, spec, impl):
    base = impl.rsplit(".", 1)[0]
    cands = []
    if spec.startswith("."):
        cands.append(os.path.normpath(os.path.join(os.path.dirname(test), spec)))
    elif "$" not in spec:
        cands.append(os.path.normpath(os.path.join(os.path.dirname(test), spec)))
        if "/" in spec:
            cands.append(spec.lstrip("/"))
    for c in cands:
        if c in (impl, base) or c + "/index" == base:
            return True
    return "/" in spec and not spec.startswith(".") and (impl.endswith("/" + spec) or impl == spec)


def unclassified_new(repo, ref, new_zig):
    try:
        pol = json.loads(open_text(repo, ref, REGISTRY))
    except ValueError:
        return []
    inv = [str(x).rstrip("/") for x in pol.get("inventory", [])]
    owned = {f for g in pol.get("groups", {}).values() for f in g.get("files", [])}
    return [
        f for f in new_zig if f not in owned and any(f == i or f.startswith(i + "/") for i in inv)
    ]


GENERIC_DIRS = GENERIC | {
    "src",
    "lib",
    "libs",
    "scripts",
    "components",
    "apps",
    "bin",
    "tools",
    "include",
    "java",
    "kotlin",
    "com",
    "test",
    "tests",
    "__tests__",
    "spec",
    "pkg",
    "internal",
    "source",
    "sources",
    "core",
    "common",
}


def same_subject(test, impl):
    stem = norm(os.path.basename(impl).rsplit(".", 1)[0])
    parent = os.path.basename(os.path.dirname(impl))
    tn = norm(test).replace(
        norm(os.path.dirname(impl)), "", 1
    )
    if len(stem) >= 4 and stem not in GENERIC and stem in tn:
        return True
    return bool(parent) and parent.lower() not in GENERIC_DIRS and norm(parent) in tn


def zig_bindings(repo, ref, tracked):
    out = []
    if "build.zig" not in tracked:
        return out
    for ln in open_text(repo, ref, "build.zig").splitlines():
        r = re.search(r'\.root\s*=\s*"([^"]+)"', ln)
        f = re.search(r'\.file\s*=\s*"([^"]+)"', ln)
        if r and f:
            out.append((r.group(1), f.group(1)))
    return out


def check(brief, repo_dir=None, ref=None, cid=None):
    text = open(brief, errors="replace").read()
    bid = os.path.basename(brief).split(".")[0]
    mid = re.search(r"(?m)^(?:ID|CARD)[ \t:]+(\S+)", text)
    if mid and not os.path.basename(brief).startswith(("W", "w")):
        bid = mid.group(1)
    bid = cid or bid
    why = line_val(text, "TESTFILES")
    if why is not None and len(why) >= 10:
        print(f"OK testfiles waived: {why}")
        return 0
    repo, rref = resolve_repo(text, repo_dir, ref)
    if not repo or not os.path.isdir(repo):
        print(f"OK testfiles skipped (no repo resolved for {bid})")
        return 0
    if sh(["git", "rev-parse", "--verify", "-q", rref + "^{commit}"], repo).returncode != 0:
        rref = "HEAD"
    tracked = set(sh(["git", "ls-tree", "-r", "--name-only", rref], repo, True).stdout.splitlines())
    tests = {t for t in tracked if is_test(t) and not t.endswith(DOC_EXT)}
    made = set(toks(text, "NEW") + toks(text, "MADE-BY"))
    files = toks(text, "FILES")
    fset = set(files)
    missing = {}
    if REGISTRY in tracked and REGISTRY not in fset:
        for f in sorted(
            unclassified_new(repo, rref, [f for f in made if f in fset and f.endswith(".zig")])
        ):
            missing.setdefault(f, set()).add(
                REGISTRY + " (a NEW .zig under its inventory must be classified there)"
            )
    impls = [
        f
        for f in files
        if not (
            f.endswith(DOC_EXT)
            or "*" in f
            or f.startswith("state/out/")
            or f in made
            or f in ROOTS
            or is_test(f, True)
            or f not in tracked
        )
    ]
    if not impls and not missing:
        print(f"OK testfiles {bid}: no implementation file to check")
        return 0
    notes = []

    def add(f, ts, why, limit):
        ts = {t for t in ts if t not in fset and os.path.basename(t) not in text}
        if not ts:
            return
        if len(ts) > limit:
            notes.append(f"{f}: {why} in {len(ts)} tests (> {limit}): shared, not refused")
            return
        missing.setdefault(f, set()).update(ts)

    for f in impls:
        stem = os.path.basename(f).rsplit(".", 1)[0]
        if stem.lower() in GENERIC:
            continue
        pre = module_prefix(f)
        add(
            f,
            {t for t in tests if sibling(stem, os.path.basename(t)) and module_prefix(t) == pre},
            "same-name test",
            MAX_NAMED,
        )
    refs = {}
    if impls and tests:
        args = ["git", "grep", "-I", "-n", "-E", "--no-color", "(", "-e", IMPORT_LINE, "--and", "("]
        seen = set()
        for f in impls:
            b = os.path.basename(f)
            for n in (
                b,
                b.rsplit(".", 1)[0] if b.endswith(JS_EXT) else None,
                f.rsplit(".", 1)[0].replace("/", "."),
            ):
                if n and n not in seen and len(n) >= 3:
                    seen.add(n)
                    args += ["-e", ere(n)]
        args += [")", ")", "--or"]
        for f in impls:
            args += ["-e", ere(f)]
        args += [rref, "--"] + TEST_PATHSPECS
        for ln in sh(args, repo, True).stdout.splitlines():
            if ln.startswith(rref + ":"):
                ln = ln[len(rref) + 1 :]
            m = re.match(r"([^:]+):\d+:(.*)$", ln)
            if not m or m.group(1) not in tests:
                continue
            t = m.group(1)
            for f in impls:
                if re.search(r"(^|[\"'/ ])" + re.escape(f) + r"($|[\"' ])", m.group(2)) or any(
                    refers(t, sp, f) for sp in specs(m.group(2))
                ):
                    refs.setdefault(f, set()).add(t)
    for t, f in zig_bindings(repo, rref, tracked):
        if f in impls and t in tracked:
            refs.setdefault(f, set()).add(t)
    for f, ts in refs.items():
        subj = {t for t in ts if same_subject(t, f)}
        if ts - subj:
            notes.append(
                f"{f}: imported by {len(ts - subj)} test(s) about other subjects, not refused"
            )
        add(f, subj, "imported", MAX_IMPORTERS)
    lits = literals(task_block(text))
    if lits and impls and tests:
        args = ["git", "grep", "-I", "-l", "-F", "--no-color"]
        for n in lits:
            args += ["-e", n]
        args += [rref, "--"] + TEST_PATHSPECS
        lhits = {}
        out = sh(args, repo, True).stdout.splitlines()
        hit_tests = {ln[len(rref) + 1 :] if ln.startswith(rref + ":") else ln for ln in out} & tests
        for t in hit_tests:
            body = open_text(repo, rref, t)
            for n in lits:
                if n in body:
                    lhits.setdefault(n, set()).add(t)
        for n, ts in lhits.items():
            owners = [f for f in impls if n in open_text(repo, rref, f)]
            if owners:
                add(owners[0], ts, f"literal '{n}'", MAX_HITS_REF)
    if os.environ.get("TFG_DEBUG"):
        print(
            f"DEBUG impls={impls} refs={ {k: sorted(v) for k, v in refs.items()} }", file=sys.stderr
        )
    for n in notes:
        print("NOTE " + n)
    if not missing:
        print(
            f"OK testfiles {bid}: {len(impls)} implementation file(s), no unlisted test asserts them"
        )
        return 0
    lines = []
    for f in sorted(missing):
        ts = sorted(missing[f])
        more = f" (+{len(ts) - MAX_NAMED} more)" if len(ts) > MAX_NAMED else ""
        lines.append(f"{f} is asserted by {', '.join(ts[:MAX_NAMED])}{more}")
    print(
        f"REFUSED {bid} WHY:TESTFILES "
        + "; ".join(lines)
        + " (not in FILES); add them to FILES or a line TESTFILES: <why not>"
    )
    return 9


def open_text(repo, ref, path):
    return sh(["git", "show", f"{ref}:{path}"], repo).stdout


def main(argv):
    if len(argv) < 3 or argv[1] != "check":
        print(
            "usage: testfiles_gate.py check <brief.md> [--repo-dir DIR] [--ref REF]",
            file=sys.stderr,
        )
        return 2
    repo = ref = cid = None
    a = argv[3:]
    while a:
        if a[0] == "--repo-dir" and len(a) > 1:
            repo, a = a[1], a[2:]
        elif a[0] == "--id" and len(a) > 1:
            cid, a = a[1], a[2:]
        elif a[0] == "--ref" and len(a) > 1:
            ref, a = a[1], a[2:]
        else:
            print(f"bad arg {a[0]}", file=sys.stderr)
            return 2
    try:
        return check(argv[2], repo, ref, cid)
    except Exception as e:
        print(f"ERROR testfiles gate: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
