# autoland_blame.py: reads test logs and points to the card that most likely broke them.
# Used by autoland when checks fail on several cards joined together.
# Without it, one bad card can hold back good ones while someone searches the logs.
import json
import posixpath
import re
import tomllib
from pathlib import Path, PurePosixPath

MANIFESTS = ("Cargo.toml", "package.json", "Package.swift")
_ANSI = re.compile(r"\x1b\[[0-9;]*m")
_FOREIGN = re.compile(
    r"(^|/)(node_modules|\.cargo|\.rustup|rustc|\.build|SourcePackages|DerivedData)/|^<"
)
_JS = r"[^\s:()]+\.[cm]?[jt]sx?"
_VITEST = re.compile(r"^ {0,3}FAIL\s+(?:\|[^|]+\|\s+)?(%s)(?=\s|$)" % _JS)
_GHERR = re.compile(r"^::error file=([^,\s]+\.[cm]?[jt]sx?),")
_PW_HEAD = re.compile(r"^\s+\d+\) (?:\[[^\]]+\] › )?(%s):\d+:\d+ › " % _JS)
_PW_ITEM = re.compile(r"^    (?:\[[^\]]+\] › )?(%s):\d+:\d+ › " % _JS)
_PW_COUNT = re.compile(r"^  \d+ (failed|flaky|interrupted|skipped|did not run|passed)\b")
_BUN_FILE = re.compile(r"^(%s):$" % _JS)
_BUN_FAIL = re.compile(r"^\(fail\) ")
_TSC = re.compile(r"^(%s)(?:\(\d+,\d+\): error TS\d+|:\d+:\d+ - error TS\d+)" % _JS)
_RS_ERR = re.compile(r"^error(\[E\d+\])?: ")
_RS_AT = re.compile(r"^\s*--> (\S+?):\d+:\d+")
_RS_FAILED = re.compile(r"\btest (\S+)(?: - should panic)? \.\.\. FAILED")
_RS_BLOCK = re.compile(r"^---- (\S+) stdout ----")
_RS_PANIC = re.compile(
    r"^thread '([^']*)'(?: \(\d+\))? panicked at (?:'.*', )?([^\s:']+\.rs):\d+:\d+"
)
_RS_TARGET = re.compile(r"`-p ([\w-]+) --(lib|bin|test)(?: ([\w-]+))?`")
_SWIFT = re.compile(r"^(\S[^:]*\.swift):\d+(?::\d+)?: error: ")
_SWIFT_TESTING = re.compile(r"\brecorded an issue (?:.* )?at ([^\s:/]+\.swift):\d+:\d+")


def _cargo(lines):
    out, failed, in_error = [], {}, False
    for ln in lines:
        for name in _RS_FAILED.findall(ln):
            failed.setdefault(name, ln)
    block = None
    for ln in lines:
        if _RS_ERR.match(ln):
            in_error = ln
        elif not ln.strip() or re.match(r"(warning|note|help)\b", ln):
            in_error = False
        elif in_error and _RS_AT.match(ln):
            out.append((_RS_AT.match(ln).group(1), in_error + " " + ln.strip()))
            in_error = False
        m = _RS_BLOCK.match(ln)
        if m:
            block = m.group(1)
        elif ln.startswith(("failures:", "test result:")):
            block = None
        m = _RS_PANIC.match(ln)
        if m and (block in failed or m.group(1) in failed):
            out.append((m.group(2), ln))
    targets = {}
    if failed:
        for ln in lines:
            for t in _RS_TARGET.findall(ln):
                targets.setdefault(t, ln)
    for (crate, kind, name), ln in targets.items():
        if kind == "test" and name:
            out.append(("%s/tests/%s.rs" % (crate, name), ln))
        elif kind != "test" and len(targets) == 1:
            for test, tln in failed.items():
                mod = test.split("::")[:-1]
                if mod and mod[-1] in ("tests", "test"):
                    mod = mod[:-1]
                if mod:
                    out.append(("%s/src/%s.rs" % (crate, "/".join(mod)), tln))
    return out


def _playwright(lines):
    heads, items, seen, kind = [], [], False, None
    for ln in lines:
        c = _PW_COUNT.match(ln)
        if c:
            kind = c.group(1)
            seen = seen or kind in ("failed", "flaky")
            continue
        m = _PW_ITEM.match(ln)
        if m and kind == "failed":
            items.append((m.group(1), ln))
            continue
        if not m:
            kind = None
        m = _PW_HEAD.match(ln)
        if m:
            heads.append((m.group(1), ln))
    return items if seen else heads


def failed_in_text(text):
    lines = []
    for ln in _ANSI.sub("", text).splitlines():
        lines.extend(ln.split("\\n") if ln.startswith("Compare run failed") else [ln])
    found = _cargo(lines) + _playwright(lines)
    bun = None
    for ln in lines:
        for rx in (_VITEST, _GHERR, _TSC, _SWIFT, _SWIFT_TESTING):
            m = rx.search(ln)
            if m:
                found.append((m.group(1), ln))
        m = _BUN_FILE.match(ln)
        if m:
            bun = m.group(1)
        elif bun and _BUN_FAIL.match(ln):
            found.append((bun, ln))
    out = {}
    for path, ln in found:
        if not _FOREIGN.search(path):
            out.setdefault(path, ln.strip()[:300])
    return out


def failed_tests(log_dir):
    d, out = Path(log_dir), {}
    try:
        results = json.loads((d / "results.json").read_text())["results"]
        logs = [
            j.get("log")
            for j in results
            if j.get("status") == "fail" and j.get("gating") is not False
        ]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return {}
    for log in logs:
        try:
            text = (d / log).read_text(errors="replace")
        except (OSError, TypeError):
            continue
        for path, ln in failed_in_text(text).items():
            out.setdefault(path, ln)
    return out


def _index(files_of, tree):
    by_name = {}
    for p in set(tree).union(*[f or () for f in files_of.values()]):
        by_name.setdefault(p.rsplit("/", 1)[-1], set()).add(p)
    return by_name


def _resolve(path, by_name):
    parts = [x for x in path.split("/") if x not in ("", ".")]
    if not parts or ".." in parts:
        return None
    known = by_name.get(parts[-1], set())
    if not path.startswith("/"):
        tail = "/".join(parts)
        hits = [p for p in known if p == tail or p.endswith("/" + tail)]
        return hits[0] if len(hits) == 1 else None
    for i in range(1, len(parts) - 1):
        if "/".join(parts[i:]) in known:
            return "/".join(parts[i:])
    return None


def _folder(path, packages):
    for d in PurePosixPath(path).parents:
        if str(d) in packages:
            return str(d)
    return str(PurePosixPath(path).parent)


def suspects(failed, files_of, tree=(), manifests=None, crates=()):
    by_name = _index(files_of, tree)
    known = _crates(manifests)
    folder_of = {c["name"]: d for d, c in known.items()}
    paths = set()
    for p in failed:
        head, _, tail = p.partition("/")
        hit = _resolve(p, by_name)
        if not hit and head in folder_of:
            hit = _resolve("/" + posixpath.join("_", folder_of[head], tail), by_name)
        paths.add(hit)
    paths -= {None}
    exact = [c for c, files in files_of.items() if paths & set(files or ())]
    start = {_crate_of(p, known) for p in paths if p.endswith(".rs")}
    start = (start | {folder_of.get(n) for n in crates}) - {None}
    near = _nearest(start, files_of, known) if start else {}
    ranked = sorted((c for c in near if c not in exact), key=near.get)
    if exact or not paths:
        return exact, ranked
    packages = {str(PurePosixPath(p).parent) for m in MANIFESTS for p in by_name.get(m, ())}
    folders = {_folder(p, packages) for p in paths}
    return [], ranked + [
        c
        for c, files in files_of.items()
        if c not in near and any(_folder(f, packages) in folders for f in files or ())
    ]


def lines_of(card, failed, files_of, tree=()):
    by_name = _index(files_of, tree)
    own = set(files_of.get(card) or ())
    return [ln for p, ln in failed.items() if _resolve(p, by_name) in own]


def _tables(manifest):
    every = [manifest, *manifest.get("target", {}).values()]
    pick = lambda *names: [x for t in every for n in names for x in t.get(n, {}).items()]
    return pick("dependencies", "build-dependencies"), pick("dev-dependencies")


def _is_member(folder, root, workspace):
    rel = PurePosixPath(posixpath.relpath(folder, root))
    if any(rel.is_relative_to(posixpath.normpath(x)) for x in workspace.get("exclude", ())):
        return False
    return str(rel) == "." or any(
        rel.full_match(posixpath.normpath(x)) for x in workspace.get("members", ())
    )


def _crates(manifests):
    try:
        read = {posixpath.dirname(p) or ".": tomllib.loads(t) for p, t in (manifests or {}).items()}
        out, inside = {}, []
        for d, m in read.items():
            if "package" not in m:
                continue
            up = [str(x) for x in (PurePosixPath(d), *PurePosixPath(d).parents)]
            root = next((x for x in up if "workspace" in read.get(x, {})), None)
            workspace = read[root]["workspace"] if root else {}

            def folders(deps):
                found = set()
                for name, spec in deps:
                    at = d
                    if isinstance(spec, dict) and spec.get("workspace"):
                        at, spec = root, workspace.get("dependencies", {}).get(name)
                    if isinstance(spec, dict) and "path" in spec:
                        found.add(posixpath.normpath(posixpath.join(at, spec["path"])))
                return {x for x in found if "package" in read.get(x, {})}

            uses, dev = map(folders, _tables(m))
            out[d] = {"name": m["package"]["name"], "uses": uses, "dev": dev}
            if not root or _is_member(d, root, workspace):
                inside.append(d)
        seen = set()
        while inside:
            d = inside.pop()
            if d not in seen:
                seen.add(d)
                inside += out[d]["uses"] | out[d]["dev"]
        return {d: c for d, c in out.items() if d in seen}
    except (ValueError, TypeError, AttributeError, KeyError):
        return {}


def _steps(start, crates):
    steps, ring = {d: 0 for d in start}, list(start)
    while ring:
        following = []
        for d in ring:
            for x in crates[d]["uses"] | (crates[d]["dev"] if d in start else set()):
                if x not in steps:
                    steps[x] = steps[d] + 1
                    following.append(x)
        ring = following
    return steps


def crates_used(manifests):
    crates = _crates(manifests)
    return {d: _steps({d}, crates) for d in crates}


def _crate_of(path, crates):
    return next((str(d) for d in PurePosixPath(path).parents if str(d) in crates), None)


def _nearest(start, files_of, crates):
    steps, near = _steps(start, crates), {}
    for card, files in files_of.items():
        hits = [steps[c] for c in {_crate_of(f, crates) for f in files or ()} if c in steps]
        if hits:
            near[card] = min(hits)
    return near


CONTROL = "-"
_RS_RERUN = re.compile(r"to rerun pass `([^`]+)`")
_RS_NEW = re.compile(r"^\s*(?:Running|Doc-tests) \S")
_RS_SUM = re.compile(r"^test result: FAILED\. \d+ passed; (\d+) failed;")
_RS_OK = re.compile(r"\btest (\S+)(?: - should panic)? \.\.\. ok\b")
_RS_BROKEN = re.compile(r"^error(\[E\d+\]: |: (could not compile|aborting due to)\b)")
_RS_ABSENT = re.compile(
    r"^error: (?:no (?:test|bin) target named|no library targets found|could not compile"
    r"|package ID specification .* did not match)",
    re.M,
)


def failed_rust(text):
    lines = _ANSI.sub("", text).splitlines()
    if any(_RS_BROKEN.match(ln) for ln in lines):
        return []
    targets, open_, count = {}, set(), 0
    for ln in lines:
        if _RS_NEW.match(ln):
            if open_:
                return []
            count = 0
        open_.update(_RS_FAILED.findall(ln))
        m = _RS_SUM.match(ln)
        if m:
            count = int(m.group(1))
        m = _RS_RERUN.search(ln)
        if not m:
            continue
        t = _RS_TARGET.fullmatch("`%s`" % m.group(1))
        if not t or not open_ or count != len(open_):
            return []
        targets.setdefault(t.groups(), set()).update(open_)
        open_, count = set(), 0
    if open_:
        return []
    return [
        {"crate": c, "kind": k, "name": n or "", "tests": sorted(names)}
        for (c, k, n), names in targets.items()
    ]


def proof_command(targets):
    cmd = ["cargo", "test", "--locked", "--no-fail-fast"]
    for crate in dict.fromkeys(t["crate"] for t in targets):
        cmd += ["-p", crate]
    for kind, name in dict.fromkeys((t["kind"], t["name"]) for t in targets):
        cmd += ["--" + kind] + ([name] if name else [])
    return [*cmd, "--", "--exact", *sorted({n for t in targets for n in t["tests"]})]


def proof_state(rc, text, targets):
    if rc is None or rc in (74, 75, 76) or not 0 <= rc < 124:
        return "none"
    text = _ANSI.sub("", text)
    want = [n for t in targets for n in t["tests"]]
    if rc == 0:
        passed = _RS_OK.findall(text)
        return "green" if all(passed.count(n) >= want.count(n) for n in want) else "absent"
    if set(want) & set(_RS_FAILED.findall(text)):
        return "red"
    return "absent" if _RS_ABSENT.search(text) and "(signal: " not in text else "none"


def proof_verdict(held, states):
    if "none" in states.values():
        return "nobody", None, "a run gave no result"
    if states.get(CONTROL) == "green":
        return "nobody", None, "the failed tests pass alone with every card in"
    green = [c for c in held if states.get(c) == "green"]
    if len(green) > 1:
        return "nobody", None, "the tests pass without %s, each time" % " or ".join(green)
    if any(states.get(c) is None for c in held):
        return None
    if not green:
        return "nobody", None, "the tests stay red whichever of them is left out"
    if "red" in states.values():
        return "guilty", green[0], "the failed tests pass only without it"
    if CONTROL not in states:
        return "control", None, "no run showed the fault yet"
    if states[CONTROL] is None:
        return None
    return "nobody", None, "the failed tests do not run alone"
