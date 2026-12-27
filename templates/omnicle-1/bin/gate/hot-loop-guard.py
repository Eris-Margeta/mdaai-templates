#!/usr/bin/env python3
# hot-loop-guard.py: refuses a full iOS app build or screen test run where a quick hot reload would do.
# Runs as a hook of a worker session before shell commands, on app code cards.
# Without it, a worker waits through a long rebuild after every small screen edit.
import hashlib, json, os, re, subprocess, sys

try:
    sys.path.insert(
        0,
        os.path.join(
            os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))),
            "bin",
            "main-ops",
        ),
    )
    from hotbuild_class import is_test_mode_build
except Exception as e:
    print(f"HOT-LOOP REFUSED: bin/main-ops/hotbuild_class.py cannot be loaded ({type(e).__name__}: {e}); restore it", file=sys.stderr)
    sys.exit(2)

MSG = (
    "HOT-LOOP: Swift app-code card: run bin/main-ops/mac-ios-hot.sh <worktree> up, then reload per edit; a full build only for "
    "proof or a non-injectable change: prefix HOT_NA=<reason> and put hot=n/a:<reason> in the result (APP-DEV-STANDARD s1)"
)
ROOT = os.environ.get("HOTGUARD_ROOT", "/opt/mdaai/hq")
CTX = (
    "HOT-UNUSED: APP-DEV-STANDARD s1: iterate this edit with bin/main-ops/mac-ios-hot.sh <worktree> up + reload; "
    "full builds only for the final TEST/crawl"
)
UIMSG = (
    "UITEST-LOOP: no screen tests in the iOS edit loop: mac-ios-hot.sh reload and LOOK; rerun only the tests that failed (after a "
    "reload), or prefix UITEST_BATCH=<reason> for the one batch run (APP-DEV-STANDARD s1 FAST LOOP)"
)
TESTDIR = re.compile(r"(^|/)[A-Za-z0-9_.-]*Tests/")


def git(wt, *a):
    r = subprocess.run(["git", "-C", wt, *a], capture_output=True, text=True, timeout=4)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip())
    return r.stdout


def swift_changes(wt):
    base = None
    try:
        base = git(wt, "rev-parse", "--abbrev-ref", "@{u}").strip() or None
    except Exception:
        pass
    for b in ([base] if base else []) + ["develop", "main", "origin/develop", "origin/main"]:
        try:
            git(wt, "rev-parse", "--verify", "-q", b + "^{commit}")
            base = b
            break
        except Exception:
            continue
    if not base:
        raise RuntimeError("no base branch")
    mb = git(wt, "merge-base", "HEAD", base).strip()
    names = set(git(wt, "diff", "--name-only", mb).split("\n"))
    for ln in git(wt, "status", "--porcelain", "-uall").split("\n"):
        if len(ln) > 3:
            names.add(ln[3:].split(" -> ")[-1].strip('"'))
    fl = sorted(n for n in names if n.endswith(".swift") and not TESTDIR.search(n))
    sig = []
    for n in fl:
        try:
            sig.append(f"{n}:{os.stat(os.path.join(wt, n)).st_mtime_ns}")
        except OSError:
            sig.append(f"{n}:gone")
    return fl, hashlib.sha1("\n".join(sig).encode()).hexdigest()


def norm_args(v):
    return re.sub(r"\s+", " ", (v or "").replace('"', "").replace("'", "")).strip()


def test_args_of(text):
    m = re.search(r"(?:^|[\s;&|])TEST_ARGS=(?:\"([^\"]*)\"|'([^']*)'|(\S*))", text)
    return norm_args(next((g for g in m.groups() if g is not None), "")) if m else None


def only_ids(ta):
    return re.findall(r"-only-testing[: ]([^\s]+)", ta)


def class_hint(ta):
    n = {}
    for i in only_ids(ta):
        p = i.split("/")
        if len(p) == 3:
            n[p[0] + "/" + p[1]] = n.get(p[0] + "/" + p[1], 0) + 1
    many = sorted(k for k, v in n.items() if v > 3)
    if not many:
        return ""
    return (
        "FAST LOOP: list the whole class, not single methods (each listed method restarts the runner): "
        + " ".join("-only-testing:" + k for k in many)
    )


def build_dir(cmd, wt):
    m = re.search(r"mac-ios-build\.sh[\"']?\s+(?:\"([^\"]+)\"|'([^']+)'|([^\s;&|<>\"']+))", cmd)
    p = next((g for g in m.groups() if g), "") if m else ""
    return p if os.path.isdir(p) else wt


def only_failed(ta, d):
    ids = only_ids(ta)
    try:
        txt = open(os.path.join(d, ".private/ios-build/test-summary.txt"), errors="replace").read()
    except OSError:
        return False
    failed = set()
    for ln in txt.split("\n"):
        m = re.search(r"-\[(?:[A-Za-z0-9_]+\.)?([A-Za-z0-9_]+) ([A-Za-z0-9_]+)\]", ln)
        if m and (": error:" in ln or re.search(r"\]' failed", ln)):
            failed.add(m.groups())
        m = re.search(r"Test [Cc]ase '([A-Za-z0-9_]+)\.([A-Za-z0-9_]+)\(\)' failed", ln)
        if m:
            failed.add(m.groups())
    parts = [i.split("/") for i in ids]
    return bool(parts) and all(
        len(p) == 3 and (p[1], p[2].replace("()", "")) in failed for p in parts
    )


def emit_ctx(txt):
    print(
        json.dumps(
            {"hookSpecificOutput": {"hookEventName": "PreToolUse", "additionalContext": txt}}
        )
    )


def main():
    d = json.load(sys.stdin)
    if d.get("tool_name") != "Bash":
        return 0
    cmd = (d.get("tool_input") or {}).get("command") or ""
    is_hot = re.search(r"mac-ios-hot\.sh\b", cmd)
    is_build = re.search(r"mac-ios-build\.sh\b", cmd)
    if not (is_hot or is_build):
        return 0
    wid = os.environ.get("MDAAI_WORKER_ID") or os.environ.get("EXAMPLETOOL_CALLER") or ""
    brief = os.environ.get("MDAAI_BRIEF") or (f"{ROOT}/state/workers/{wid}.brief.md" if wid else "")
    if not wid and brief:
        wid = os.path.basename(brief).split(".brief")[0]
    if not wid or not brief or not os.path.isfile(brief):
        return 0
    active = (
        subprocess.run(
            [f"{ROOT}/bin/main-ops/hotstd-block", brief, "--check"], capture_output=True, timeout=20
        ).returncode
        == 0
    )
    btxt = open(brief, errors="replace").read()
    sig = None
    wt = ""
    try:
        wt = os.environ.get("MDAAI_WORKER_CWD")
        if not wt:
            m = re.search(r"^\s*WORKTREE:\s*(\S+)", btxt, re.M)
            wt = m.group(1) if m else ""
        if wt and os.path.isdir(wt):
            fl, sig = swift_changes(wt)
            if fl:
                active = True
    except Exception:
        pass
    if not active:
        return 0
    sd = os.environ.get("HOTGUARD_TMP") or f"/opt/mdaai/work/tmp/{wid}"
    sf = os.path.join(sd, ".hotguard.json")
    try:
        st = json.load(open(sf))
    except (OSError, ValueError):
        st = {}
    block = ""
    ctx = False
    hint = ""
    if is_hot:
        if re.search(r"mac-ios-hot\.sh(\s+\S+)*?\s+up(\s|;|&|\||$)", cmd):
            st["hot_up"] = True
        h = re.search(r"mac-ios-hot\.sh[\"']?\s+[^\s;&|]+(?:[ \t]+([A-Za-z-]+)(?![\w>]))?", cmd)
        if h and h.group(1) not in ("up", "down", "release-check"):
            st["reloaded"] = True
    if is_build:
        test_mode = is_test_mode_build(cmd)
        na = re.search(r"(^|[\s;&|])HOT_NA=(?:\"([^\"]+)\"|'([^']+)'|([^\s\"';&|]+))", cmd)
        if test_mode:
            bt = re.search(r"^\s*TEST:\s*(.*)$", btxt, re.M)
            want = test_args_of(bt.group(1)) if bt else None
            ta = test_args_of(cmd)
            final = want is not None and ta == want
            if ta and any("UITests" in t and not t.startswith("-skip-testing") for t in ta.split()):
                hint = class_hint(ta)
                batch = re.search(r"(^|[\s;&|])UITEST_BATCH=(\"[^\"]+\"|'[^']+'|[^\s\"';&|]+)", cmd)
                if st.get("ui_runs") and not final and not batch:
                    d_ = build_dir(cmd, wt)
                    if d_ and not (st.get("reloaded") and only_failed(ta, d_)):
                        block = UIMSG
                if not block:
                    st["ui_runs"] = int(st.get("ui_runs", 0)) + 1
                    st["reloaded"] = False
            if final:
                prev = st.get("final_sig")
                ctx = prev is not None and sig is not None and prev != sig
                st["final_sig"] = sig or ""
            else:
                ctx = True
        else:
            n = int(st.get("builds", 0))
            if n >= 1 and not st.get("hot_up") and not na:
                block = MSG
            else:
                st["builds"] = n + 1
                ctx = True
        if ctx and st.get("hot_up"):
            ctx = False
    if not block:
        os.makedirs(sd, exist_ok=True)
        json.dump(st, open(sf, "w"))
        parts = []
        if ctx:
            parts.append(CTX)
            try:
                parts.append(
                    open(f"{ROOT}/state/workers/.tele/{wid}.hot-unused", errors="replace")
                    .read()
                    .strip()
                )
            except OSError:
                pass
        parts.append(hint)
        txt = " | ".join(p for p in parts if p)
        if txt:
            emit_ctx(txt)
        return 0
    sys.stderr.write(block + "\n")
    return 2


try:
    rc = main()
except Exception as e:
    sys.stderr.write(f"WARN hot-loop-guard: {e}\n")
    rc = 0
sys.exit(rc)
