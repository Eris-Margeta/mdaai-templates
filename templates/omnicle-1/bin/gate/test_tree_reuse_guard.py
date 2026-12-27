#!/usr/bin/env python3
# test_tree_reuse_guard.py: tests tree-reuse-guard.py in throwaway git repositories.
# Run it by hand after changing the guard.
# It catches a guard that allows needless reruns on unchanged code, or blocks needed ones.
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GUARD = HERE / "tree-reuse-guard.py"
TC = HERE.parent / "main-ops/treecache"
BG = HERE.parent / "main-ops/bg"
P = F = 0


def chk(got, want, what):
    global P, F
    if got == want:
        P += 1
        print("ok  ", what)
    else:
        F += 1
        print("FAIL", what, "(got %r want %r)" % (got, want))


T = Path(tempfile.mkdtemp(prefix="trg.", dir=os.environ.get("TMPDIR") or None))
ENV = {
    **os.environ,
    "MDAAI_GATE_ROOT": str(T / "root"),
    "TREECACHE_ROOT": str(T / "tc"),
    "HTIM_DIR": str(T / "htim"),
    "GIT_AUTHOR_NAME": "t",
    "GIT_AUTHOR_EMAIL": "t@t",
    "GIT_COMMITTER_NAME": "t",
    "GIT_COMMITTER_EMAIL": "t@t",
}
for k in ("HTIM_RERUN", "HTIM_RERUN_REASON"):
    ENV.pop(k, None)


def sh(*a, cwd=None, env=None, inp=None):
    return subprocess.run(
        list(a), cwd=cwd, env=env or ENV, input=inp, capture_output=True, text=True
    )


def hook(cmd, cwd, env=None):
    r = sh(
        sys.executable,
        "-I",
        str(GUARD),
        env=env,
        inp=json.dumps({"tool_name": "Bash", "tool_input": {"command": cmd}, "cwd": str(cwd)}),
    )
    return r.returncode, r.stderr


try:
    R = T / "site"
    R.mkdir()
    sh("git", "init", "-q", "-b", "main", str(R))
    (R / "a").write_text("1\n")
    sh("git", "-C", str(R), "add", "-A")
    sh("git", "-C", str(R), "commit", "-qm", "c1")
    c1 = sh("git", "-C", str(R), "rev-parse", "HEAD").stdout.strip()
    tree = sh("git", "-C", str(R), "rev-parse", "HEAD^{tree}").stdout.strip()
    chk(hook("bun run verify", R)[0], 0, "no PASS yet: bun run verify allowed")
    sh(
        sys.executable,
        "-I",
        str(TC),
        "put",
        str(R),
        c1,
        "bun run verify",
        "--result",
        "PASS",
        "--wall",
        "100",
    )
    sh("git", "-C", str(R), "commit", "-q", "--allow-empty", "-m", "merge-like")
    rc, err = hook("htim wait-active --limit 60m --summary -- bun run verify", R)
    chk(rc, 2, "identical tree, other commit: refused")
    chk(
        "WHY:TREE-REUSE %s PASS from %s at " % (tree, c1) in err,
        True,
        "message: WHY:TREE-REUSE <tree> PASS from <commit> at <time>",
    )
    chk(
        hook("cd %s && bun run verify 2>&1 | tail -3" % R, T)[0],
        2,
        "cd <repo> && ... | tail: refused",
    )
    chk(hook("bash -c 'bun run verify'", R)[0], 2, "bash -c 'bun run verify': refused")
    chk(hook("bun run verify --from qc", R)[0], 0, "different step command: allowed")
    chk(hook("git status && ls", R)[0], 0, "light command: allowed")
    chk(
        hook("bin/main-ops/bg X -- bun run verify", R)[0],
        0,
        "hook leaves bg launches to bg's own check",
    )
    rc, err = hook("HTIM_RERUN=1 bun run verify", R)
    chk(rc, 2, "HTIM_RERUN=1 without a reason: still refused")
    rc, err = hook("HTIM_RERUN=1 HTIM_RERUN_REASON='flaky test' bun run verify", R)
    chk(rc, 0, "HTIM_RERUN=1 + reason: allowed")
    log = (T / "htim/steps.tsv").read_text() if (T / "htim/steps.tsv").exists() else ""
    chk(
        "RERUN bun run verify tree=%s" % tree[:12] in log and "reason=flaky test" in log,
        True,
        "override logged to .htim/steps.tsv with reason",
    )
    rc, _ = hook(
        "bun run verify", R, env={**ENV, "HTIM_RERUN": "1", "HTIM_RERUN_REASON": "env reason"}
    )
    chk(rc, 0, "override from the environment")
    (R / "a").write_text("2\n")
    chk(hook("bun run verify", R)[0], 0, "dirty checkout: allowed")
    sh("git", "-C", str(R), "commit", "-qam", "c2")
    chk(hook("bun run verify", R)[0], 0, "changed tree: allowed")
    c2 = sh("git", "-C", str(R), "rev-parse", "HEAD").stdout.strip()
    sh(sys.executable, "-I", str(TC), "put", str(R), c2, "cargo test", "--result", "PASS")
    chk(hook("cargo test", R)[0], 2, "cargo test on a PASS tree: refused")
    sh(
        sys.executable,
        "-I",
        str(TC),
        "put",
        str(R),
        c2,
        "./gradlew test",
        "--result",
        "PASS",
    )
    chk(hook("./gradlew test", R)[0], 2, "gradle test task on a PASS tree: refused")
    sh(sys.executable, "-I", str(TC), "put", str(R), c2, "ci-local --full", "--result", "PASS")
    chk(
        hook("bin/main-ops/ci-local %s --full --where host-main --id X1" % R, T)[0],
        2,
        "ci-local <wt> --full (placement flags ignored): refused",
    )
    chk(hook("bin/main-ops/ci-local %s --smoke" % R, T)[0], 0, "ci-local other mode: allowed")
    sh(sys.executable, "-I", str(TC), "put", str(R), c2, "make test", "--result", "FAIL")
    chk(hook("make test", R)[0], 0, "unknown step kind: allowed")

    fake = T / "fake-systemd-run"
    fake.write_text("#!/bin/bash\necho STARTED >>%s/started\n" % T)
    fake.chmod(0o755)
    benv = {**ENV, "BG_SYSTEMD_RUN": str(fake)}
    r = sh(str(BG), "tr1", "--", "cargo", "test", cwd=str(R), env=benv)
    chk(r.returncode, 2, "bg: heavy rerun on a PASS tree refused")
    chk(
        "WHY:TREE-REUSE" in r.stderr and not (T / "started").exists(),
        True,
        "bg: WHY:TREE-REUSE, no unit started",
    )
    r = sh(
        str(BG),
        "tr2",
        "--",
        "env",
        "HTIM_RERUN=1",
        "HTIM_RERUN_REASON=bisect",
        "cargo",
        "test",
        cwd=str(R),
        env=benv,
    )
    chk(r.returncode, 0, "bg: override launches")
    r = sh(str(BG), "tr3", "--", "true", cwd=str(R), env=benv)
    chk(r.returncode, 0, "bg: light command launches")
    bin_ = T / "bin"
    bin_.mkdir()
    (bin_ / "cargo").write_text('#!/bin/bash\necho cargo-ran "$@"\nexit ${CARGO_RC:-0}\n')
    (bin_ / "cargo").chmod(0o755)
    renv = {
        **benv,
        "PATH": "%s:%s" % (bin_, os.environ["PATH"]),
        "BG_SYSTEMD_RUN": "1",
    }
    sh("git", "-C", str(R), "commit", "-q", "--allow-empty", "-m", "c3-same-tree")
    (R / "a").write_text("3\n")
    sh("git", "-C", str(R), "commit", "-qam", "c4")
    chk(hook("cargo test", R)[0], 0, "new tree: cargo allowed")
    r = sh(
        str(BG),
        "--run",
        "Krec1",
        "--",
        "cargo",
        "test",
        cwd=str(R),
        env={**renv, "CARGO_RC": "1"},
    )
    chk(r.returncode, 1, "bg --run: failing step rc passes through")
    chk(hook("cargo test", R)[0], 0, "a FAIL recorded by bg is never reused")
    r = sh(str(BG), "--run", "Krec2", "--", "cargo", "test", cwd=str(R), env=renv)
    chk(r.returncode, 0, "bg --run: passing step")
    rc, err = hook("cargo test", R)
    chk(rc, 2, "bg recorded the PASS: the next rerun on that tree is refused")
    chk(
        "state/out/bg-Krec2.log" in err or "wall=" in err or "PASS from" in err,
        True,
        "refusal names the recorded PASS",
    )
finally:
    shutil.rmtree(T, ignore_errors=True)

print("test_tree_reuse_guard: %d/%d pass" % (P, P + F))
sys.exit(1 if F else 0)
