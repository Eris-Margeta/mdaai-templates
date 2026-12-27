#!/usr/bin/env python3
# ci_local_parity.py: compares the checks a remote service runs on push with the local check plan.
# Runs as the parity command of ci-local.
# Without it, work can pass every local check and still fail after it is pushed.
import argparse, glob, os, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
MDAAI = os.path.realpath(os.path.join(HERE, "..", ".."))
import ci_local_core as core


def read_tsv(path):
    rows = []
    try:
        with open(path, encoding="utf-8") as f:
            for ln in f:
                if ln.strip() and not ln.startswith("#"):
                    rows.append(ln.rstrip("\n").split("\t"))
    except OSError:
        pass
    return rows


def repo_row(name):
    p = os.environ.get("CI_LOCAL_SHIP_REPOS") or os.path.join(MDAAI, "ops/bundle/ship-repos.tsv")
    for r in read_tsv(p):
        if r[0] == name and len(r) >= 3:
            return r[1], r[2]
    return None


def on_push_branches(wf):
    on = wf.get(True, wf.get("on"))
    if isinstance(on, str):
        on = [on]
    if isinstance(on, list):
        return [] if "push" in on else None
    if isinstance(on, dict) and "push" in on:
        br = (on["push"] or {}).get("branches")
        return [] if not br else ([br] if isinstance(br, str) else list(br))
    return None


def job_if_false_on_push(job, branch):
    if job.get("if") is None:
        return False
    try:
        ctx = core.Ctx(
            github={"event_name": "push", "ref": "refs/heads/" + branch, "ref_name": branch},
            needs={},
            vars={},
        )
        return not core.cond(job["if"], ctx)
    except Exception:
        return False


def main(argv):
    ap = argparse.ArgumentParser(prog="ci-local parity")
    ap.add_argument("repo")
    ap.add_argument("--sha")
    a = ap.parse_args(argv)
    row = repo_row(a.repo)
    if not row or not os.path.isdir(row[0]):
        print("PARITY ERROR unknown repo %s" % a.repo)
        return 2
    path, rev = row
    r = subprocess.run(
        ["git", "-C", path, "rev-parse", "--verify", "-q", (a.sha or rev) + "^{commit}"],
        text=True,
        capture_output=True,
    )
    sha = r.stdout.strip()
    if r.returncode or not sha:
        print("PARITY ERROR unreadable rev %s in %s" % (a.sha or rev, path))
        return 2
    tmp = tempfile.mkdtemp(prefix="parity-", dir=os.environ.get("TMPDIR") or None)
    try:
        ar = subprocess.run(
            "git -C %s archive %s -- .github | tar -x -C %s" % (path, sha, tmp),
            shell=True,
            capture_output=True,
            text=True,
        )
        if ar.returncode or not os.path.isdir(os.path.join(tmp, ".github")):
            print("PARITY ERROR no .github in %s" % sha[:9])
            return 2
        return judge(a.repo, rev, sha, tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def judge(repo, rev, sha, tmp):
    exc = {}
    for r in read_tsv(
        os.environ.get("CI_LOCAL_PARITY_EXCEPTIONS")
        or os.path.join(MDAAI, "ops/bundle/ci-local-parity-exceptions.tsv")
    ):
        if len(r) >= 3 and r[0] == repo:
            exc[(r[1], r[2])] = r[3].strip() if len(r) > 3 else ""
    try:
        local = {x[2] for x in core.plan(tmp, "full", [])["run"]}
    except core.Unreproducible as e:
        print("PARITY RED %s %s missing=plan-unreproducible:%s" % (repo, sha[:9], e))
        return 1
    missing, n = [], 0
    for p in sorted(glob.glob(tmp + "/.github/workflows/*.y*ml")):
        wfn = os.path.basename(p)
        wf = core.load_yaml(p)
        br = on_push_branches(wf)
        if br is None or (br and rev not in br):
            print("NOT-GATING %s (no push trigger for %s)" % (wfn, rev))
            continue
        for jid, job in (wf.get("jobs") or {}).items():
            key = "%s:%s" % (wfn, jid)
            if job_if_false_on_push(job, rev):
                print("NOT-GATING %s (job if: false on a %s push)" % (key, rev))
                continue
            n += 1
            if jid in local:
                print("OK %s local=%s" % (key, jid))
            elif jid in core.GITHUB_ONLY_JOBS:
                print("EXCEPT %s GitHub-only job (ci_local_core.GITHUB_ONLY_JOBS)" % key)
            elif exc.get((wfn, jid)):
                print("EXCEPT %s %s" % (key, exc[(wfn, jid)]))
            else:
                print(
                    "MISSING %s%s"
                    % (key, " (exception row has no reason)" if (wfn, jid) in exc else "")
                )
                missing.append(key)
    if missing:
        print("PARITY RED %s %s missing=%s" % (repo, sha[:9], ",".join(missing)))
        return 1
    print("PARITY GREEN %s %s jobs=%d" % (repo, sha[:9], n))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
