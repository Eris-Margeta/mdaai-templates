#!/usr/bin/env python3
# state-snapshot.py: commits changed state files before a merge, and refuses if the card touches other edits.
# Called by land-card.sh right before it lands a card.
# Without it, uncommitted state files can block the merge or get mixed into it.
import fnmatch
import subprocess
import sys

ALLOW = [
    "state/main/CORE.md",
    "state/main/NOW",
    "state/main/QUEUE.md",
    "state/main/abandoned.txt",
    "state/packs/*",
    "state/cards/*.tsv",
    "state/programs/*",
    "state/fleet/drift*",
    "state/fleet/DRIFT*",
    "private/orders/INDEX.md",
    "handoff/DAY-H1-STATE.md",
    "state/fleet/WORKTREES.md",
    "state/fleet/WORKTREES.tsv",
    "state/fleet/worktrees-*.txt",
    "state/main/LOST-MINUTES.tsv",
    "state/main/inbox-digest.md",
    "state/owner/PROMISES-DONE.md",
    "state/owner/WAITING-DONE.md",
]

READ = [
    "state/cards/*.tsv",
    "state/packs/*",
    "state/programs/*",
]


def listed(path, pats):
    return any(fnmatch.fnmatchcase(path, pat) and path.count("/") == pat.count("/") for pat in pats)


def allowed(path):
    return listed(path, ALLOW)


def unread(path):
    return allowed(path) and not listed(path, READ)


def git(repo, *args):
    r = subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip() or f"git {args[0]} rc={r.returncode}")
    return r.stdout


def names(repo, *args):
    return [p for p in git(repo, "diff", "--name-only", "-z", *args).split("\0") if p]


def snapshot(repo, id_, previous, card_ref):
    dirty = names(repo, "HEAD")
    if not dirty:
        return 0, ""
    card = set(names(repo, f"{previous}...{card_ref}"))
    other = sorted(p for p in dirty if not allowed(p) and p in card)
    if other:
        return 2, "DIRTY-MAIN " + " ".join(other)
    snap = sorted(p for p in dirty if allowed(p))
    if not snap:
        return 0, ""
    git(repo, "commit", "-q", "-m", f"state snapshot (pre-land {id_})", "--", *snap)
    sha = git(repo, "rev-parse", "--short=12", "HEAD").strip()
    return 0, f"SNAPSHOT {len(snap)} files {sha}"


def main(argv):
    if len(argv) != 6 or argv[1] != "snapshot":
        print("ERROR usage: state-snapshot.py snapshot <repo> <ID> <previous-sha> <card-ref>")
        return 1
    try:
        rc, msg = snapshot(*argv[2:])
    except Exception as e:
        print("ERROR " + str(e).replace("\n", " "))
        return 1
    if msg:
        print(msg)
    return rc


if __name__ == "__main__":
    sys.exit(main(sys.argv))
