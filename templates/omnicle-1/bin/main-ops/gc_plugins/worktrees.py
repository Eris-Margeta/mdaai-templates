# worktrees.py: finds worktrees of finished cards that are safe to remove, and removes them.
# Loaded by gc, the cleanup program; by default it only reports.
# Without these checks, a cleanup could delete a worktree that still holds unsaved work.
import os
import subprocess

from gc_plugins import Candidate
from gc_plugins import keep as K

NAME = "worktrees"
ALLOWED_STATES = {"ABANDONED", "DONE", "LANDED"}
PROTECTED_BRANCHES = {"main", "master", "develop"}
BASE_REFS = (
    "origin/develop",
    "origin/main",
    "origin/master",
    "refs/heads/develop",
    "refs/heads/main",
    "refs/heads/master",
)
DEFAULTS = {
    "mode": "dry",
    "min_age_h": 2,
    "cap_g": 30,
    "max_g": 200,
    "norow_h": 72,
    "roots": {
        "host-main": ["/opt/mdaai/work/worktrees"],
    },
}


def _git(repo, *args):
    return subprocess.run(
        ["git", "-C", repo, *args],
        check=False,
        capture_output=True,
        text=True,
        timeout=30,
    )


def _worktree_info(path):
    dotgit = os.path.join(path, ".git")
    if not os.path.isfile(dotgit):
        return None, None, "not a linked git worktree"
    r = _git(path, "rev-parse", "--git-common-dir")
    if r.returncode != 0 or not r.stdout.strip():
        return None, None, "git rev-parse --git-common-dir failed"
    common = r.stdout.strip()
    if not os.path.isabs(common):
        common = os.path.join(path, common)
    common = os.path.realpath(common)
    if not os.path.isdir(common):
        return None, None, "git common dir missing"
    if os.path.basename(common) == ".git" and os.path.isdir(os.path.dirname(common)):
        main_repo = os.path.dirname(common)
    else:
        main_repo = common
    rb = _git(path, "symbolic-ref", "--quiet", "--short", "HEAD")
    branch = rb.stdout.strip() if rb.returncode == 0 and rb.stdout.strip() else None
    return main_repo, branch, None


def _base_refs(main_repo):
    refs = []
    for ref in BASE_REFS:
        if _git(main_repo, "rev-parse", "-q", "--verify", ref).returncode == 0:
            refs.append(ref)
    return refs


def _is_clean(path):
    r = _git(path, "status", "--porcelain")
    if r.returncode != 0:
        return False, "git status failed"
    if r.stdout.strip():
        return False, "uncommitted changes"
    return True, ""


def _merged_into(main_repo, head_sha, base_refs):
    for ref in base_refs:
        r = _git(main_repo, "merge-base", "--is-ancestor", head_sha, ref)
        if r.returncode == 0:
            return ref
    return None


def _card_id(name, branch):
    if branch and branch.startswith("card/"):
        return branch[5:]
    return name


def plan(ctx):
    cands = []
    for root in ctx.roots:
        for name in sorted(os.listdir(root)):
            if name.startswith((".", "_")):
                continue
            p = os.path.join(root, name)
            if os.path.islink(p):
                ctx.keep("SYMLINK", p)
                continue
            if not os.path.isdir(p):
                continue
            main_repo, branch, err = _worktree_info(p)
            if err:
                ctx.keep("NOTWT", p, err)
                continue
            if branch in PROTECTED_BRANCHES:
                ctx.keep("BRANCH", p, f"protected branch {branch}")
                continue
            cid = _card_id(name, branch)
            cands.append(
                Candidate(
                    p,
                    bytes=0,
                    reason="stale card worktree",
                    virtual=True,
                    main_repo=main_repo,
                    branch=branch,
                    card_id=cid,
                    card_ids=sorted({cid, name}),
                )
            )
    return cands


def _check_never(keeper, cand, cfg):
    return keeper.c_never(cand, cfg)


def _check_pin(keeper, cand, cfg):
    return keeper.c_pin(cand, cfg)


def _check_young(keeper, cand, cfg):
    return keeper.c_young(cand, cfg)


def _check_card(keeper, cand, cfg):
    ids = cand.meta.get("card_ids") or [cand.meta["card_id"]]
    rows = [keeper.led[i] for i in ids if i in keeper.led]
    if not rows:
        return ("CARD", "unknown card")
    bad = [st for st, _age in rows if st not in ALLOWED_STATES]
    if bad:
        return ("CARD", "state {}".format(",".join(sorted(set(bad)))))
    cand.meta["card_state"] = (keeper.led.get(cand.meta["card_id"]) or rows[0])[0]
    return keeper.c_card(cand, cfg)


def _check_active(keeper, cand, cfg):
    return keeper.c_active(cand, cfg)


def _check_worktree_git(keeper, cand, cfg):
    p = cand.path
    main_repo = cand.meta["main_repo"]
    branch = cand.meta.get("branch")
    if branch in PROTECTED_BRANCHES:
        return ("BRANCH", f"protected branch {branch}")
    clean, detail = _is_clean(p)
    if not clean:
        return ("DIRTY", detail)
    nested = [r for r in K.find_git(p) if os.path.realpath(r) != os.path.realpath(p)]
    if nested:
        return ("GIT", "nested git repo")
    rh = _git(p, "rev-parse", "-q", "--verify", "HEAD")
    if rh.returncode != 0 or not rh.stdout.strip():
        return ("GIT", "cannot resolve HEAD")
    head_sha = rh.stdout.strip()
    if branch:
        rb = _git(main_repo, "rev-parse", "-q", "--verify", "refs/heads/" + branch)
        if rb.returncode != 0 or rb.stdout.strip() != head_sha:
            return ("GIT", "branch ref mismatch")
    refs = _base_refs(main_repo)
    if not refs:
        return ("GIT", "no main/develop base ref")
    base = _merged_into(main_repo, head_sha, refs)
    if not base:
        st = cand.meta.get("card_state", "")
        if st == "ABANDONED":
            return ("UNMERGED", "abandoned card has commits beyond base")
        return ("UNMERGED", "branch not merged into main/develop")
    st = cand.meta.get("card_state", "")
    if st == "ABANDONED":
        cand.reason = f"abandoned card, no commits beyond {base}"
    else:
        cand.reason = f"{st.lower()} card, merged into {base}"
    return None


def _check_size_mount(keeper, cand, cfg):
    try:
        size, mount = K.tree_size(cand.path)
    except PermissionError:
        return ("PERM", "permission")
    if mount:
        return ("MOUNT", "mount point inside")
    cand.bytes = size
    return None


EXTRA_CHECKS = [
    _check_never,
    _check_pin,
    _check_card,
    _check_active,
    _check_young,
    _check_worktree_git,
    _check_size_mount,
]


def act(ctx, cand):
    p = cand.path
    main_repo = cand.meta["main_repo"]
    branch = cand.meta.get("branch")
    clean, detail = _is_clean(p)
    if not clean:
        raise RuntimeError(f"refusing to remove dirty worktree: {detail}")
    r = _git(main_repo, "worktree", "remove", p)
    if r.returncode != 0:
        raise RuntimeError(f"git worktree remove rc={r.returncode}: {r.stderr.strip()[:200]}")
    if branch and branch not in PROTECTED_BRANCHES:
        chk = _git(main_repo, "show-ref", "--verify", "--quiet", "refs/heads/" + branch)
        if chk.returncode == 0:
            rb = _git(main_repo, "branch", "-D", branch)
            if rb.returncode != 0:
                raise RuntimeError(
                    f"git branch -D {branch} rc={rb.returncode}: {rb.stderr.strip()[:200]}"
                )
    return cand.bytes


def verify(ctx, cand):
    return not os.path.lexists(cand.path)
