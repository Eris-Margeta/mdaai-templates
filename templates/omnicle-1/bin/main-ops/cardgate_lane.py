#!/usr/bin/env python3
# cardgate_lane.py: runs the card gates around a worker: claims its files first, checks its result after.
# Called by the worker launcher before a worker starts and when it ends.
# Without it, two workers can edit the same file, or unchecked work can be reported as done.
"""cardgate_lane.py -- thin adapter for worktree lanes (any CLI agent).

  pre  <lane> <ID> <BRIEF> <CWD>     before launch: product repo -> lane conformance stamp required (rc 4),
                                     claim brief "FILES: a, b" (+ optional "ITEM: <id>", "TARGET: sym@file") (rc 3/5)
  post <lane> <ID> <CWD> <RESULT>    after the run: DID + commits in a product repo -> claim the diff files,
                                     owncheck + stalebase; failure rewrites RESULT to DIDNT WHY:CLAIM|OWNCHECK|STALEBASE.
                                     DIDNT -> release DIDNT; DID -> did-unlanded (release LANDED when merged).
                                     Brief/result "EXPECT-FAIL: <paths|globs>" = tests that must FAIL (defect proofs).
                                     Brief "ROLE: ... judge" = read-only, no claim/gate (verdict kept). Empty diff = NOCHANGE.
                                     Brief "ROLE: ... fix round ... for card <C>" = claim/gate as C, never release C.
                                     Artefact check: ACCEPT/DO ask for shots/sbs/RED.txt not in OUT ->
                                     RESULT rewritten to DIDNT WHY:ARTEFACT, rc 10 (fail-open on own errors; see artefactgate.py).
                                     a screen change without state/screens/<ID>/ bundle (WHY:SCREENS) or a result
                                     line without the brief's `key=` fields (WHY:FIELDS) is refused, rc 10; held cards are not touched.
Not a product repo (MDAAI-HQ itself, no git) = no-op rc 0.
"""

import os, re, shutil, subprocess, sys, tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
CG = [sys.executable, "-I", str(HERE / "cardgate.py")]
TERM_ENV = os.environ.copy()


def cg(*a):
    r = subprocess.run(CG + list(a), capture_output=True, text=True, env=TERM_ENV)
    return r.returncode, (r.stdout + r.stderr).strip()


def git(cwd, *a):
    r = subprocess.run(["git", "-C", cwd, *a], capture_output=True, text=True)
    return r.returncode, r.stdout.strip()


def product(cwd):
    sys.path.insert(0, str(HERE))
    import cardgate

    return cardgate.is_product(cwd), cardgate


def xfail_entries(*texts):
    out = []
    for t in texts:
        for l in t.splitlines():
            if not l.startswith("EXPECT-FAIL:"):
                continue
            v = l.split(":", 1)[1].strip()
            out += [v] if "::" in v else [x for x in v.replace(",", " ").split() if x]
    return out


def xfail_gate_cmd(brief, entries, out_json, test=None):
    import json, shlex

    if not entries or (not brief and not test):
        return None
    if test is None:
        sys.path.insert(0, str(HERE))
        import cardgate

        test = cardgate.brief_test_cmd(brief)
    if not test:
        return None
    Path(out_json).parent.mkdir(parents=True, exist_ok=True)
    Path(out_json).write_text(json.dumps(entries))
    return "python3 -I %s --expect-file %s -- %s" % (
        shlex.quote(str(HERE / "cardgate_xfail.py")),
        shlex.quote(str(out_json)),
        shlex.quote(test),
    )


def brief_line(brief, key):
    for l in Path(brief).read_text(errors="replace").splitlines():
        if l.startswith(key + ":"):
            return l.split(":", 1)[1].strip()
    return ""


FIX_ROUND = re.compile(r"(?mi)^ROLE:.*\bfix round\b.*\bfor card (\S+?)[.,;:)]?(?:\s|$)")
WORKTREE_BRANCH = re.compile(r"(?m)^WORKTREE:.*\bbranch card/([A-Za-z0-9._-]+)")


def owner_of(btxt, cid):
    m = FIX_ROUND.search(btxt)
    if m:
        return m.group(1)
    m = WORKTREE_BRANCH.search(btxt)
    if m and m.group(1) != cid and cid.startswith(m.group(1) + "-"):
        return m.group(1)
    return cid


def shared_mod():
    import importlib.machinery
    import importlib.util

    sys.dont_write_bytecode = True
    ld = importlib.machinery.SourceFileLoader("shared_commit", str(HERE / "shared-commit"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("shared_commit", ld))
    ld.exec_module(m)
    return m


def shared_card(cid, cwd):
    m = shared_mod()
    tree, _ = m.tree_of(cwd)
    reg = m.load(tree) if tree else None
    if m.is_open(reg) and reg["cards"].get(cid, {}).get("mode") == "write":
        return m, reg
    return None, None


def pre(lane, cid, brief, cwd):
    rc = pre_claim(lane, cid, brief, cwd)
    if rc:
        return rc
    rc = shared_mod().cmd_join(cid, brief, cwd, os.environ.get("SHARED_WT_LANE", lane))
    if rc and owner_of(Path(brief).read_text(errors="replace"), cid) == cid:
        cg("release", cid, "DIDNT")
    return rc


def pre_claim(lane, cid, brief, cwd):
    ok, _ = product(cwd)
    if not ok:
        return 0
    rc, out = cg("launchok", lane)
    if rc:
        print(out)
        return 4
    files = brief_line(brief, "FILES")
    if not files:
        print("CARDGATE %s: no FILES: line; claims come from the diff at DID" % cid)
        return 0
    owner = owner_of(Path(brief).read_text(errors="replace"), cid)
    a = ["claim", owner, "--lane", lane, "--repo", cwd, "--files", files, "--status", "running"]
    it = brief_line(brief, "ITEM")
    if it:
        a += ["--item", it]
    for t in brief_line(brief, "TARGET").split():
        a += ["--target", t]
    rc, out = cg(*a)
    print(out)
    return rc


REMOTE_LOCAL = [
    *[("refs/remotes/%s/%s" % (r, b), "refs/heads/" + b) for r in ("upstream", "origin") for b in ("develop", "main")],
]


def local_base(cwd, tip, base):
    for remote, local in REMOTE_LOCAL:
        rc, sha = git(cwd, "rev-parse", "-q", "--verify", remote + "^{commit}")
        if rc or sha != tip:
            continue
        rc, lsha = git(cwd, "rev-parse", "-q", "--verify", local + "^{commit}")
        if rc or lsha == tip:
            return ""
        if (
            subprocess.run(["git", "-C", cwd, "merge-base", "--is-ancestor", base, lsha]).returncode
            == 0
        ):
            return lsha
        return ""
    return ""


def held(*cids):
    root = Path(os.environ.get("MDAAI_ROOT") or HERE.parents[1])
    try:
        listed = [
            ln.split()[:1]
            for ln in (root / "state/main/AUTOLAND-HOLD-CARDS").read_text().splitlines()
        ]
    except OSError:
        listed = []
    return any((root / "state/autoland" / (c + ".hold")).exists() or [c] in listed for c in cids)


def fields_missing(btxt, result):
    m = re.search(r"(?m)^RESULT:[^`\n]*`(DID [^`]*)`", btxt)
    keys = re.findall(r"\b([\w-]+)=<", re.sub(r"\[[^\]]*\]", "", m.group(1))) if m else []
    return [k + "=" for k in keys if not re.search(r"(?<![\w-])%s=\S" % re.escape(k), result)]


DARK_RE = r"prefers-color-scheme *: *dark|color-scheme *: *[a-z ]*dark|data-theme|data-bs-theme|(^|[\"' ])dark:[a-z]|\.dark([ .:,{]|$)"
WEB_GLOBS = ["*." + e for e in "css scss html astro vue svelte js jsx ts tsx".split()]


def screens_missing(cid, cwd, files, base):
    import contextlib
    import io
    from importlib.machinery import SourceFileLoader
    from importlib.util import module_from_spec, spec_from_loader

    loader = SourceFileLoader("ui_gate", str(HERE / "ui-gate"))
    ug = module_from_spec(spec_from_loader("ui_gate", loader))
    loader.exec_module(ug)
    root = Path(os.environ.get("MDAAI_ROOT") or HERE.parents[1])
    repo = Path(git(cwd, "rev-parse", "--path-format=absolute", "--git-common-dir")[1]).parent.name
    inc, exc = ug.patterns(root, repo)
    ui = [f for f in files if ug.match_any(inc, f) and not ug.match_any(exc, f)]
    if not ui:
        return None
    native = any(f.endswith((".swift", ".kt")) for f in ui)
    if not native and git(cwd, "grep", "-qE", DARK_RE, "HEAD", "--", *WEB_GLOBS)[0] == 1:
        ug.THEMES = ["light"]
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        _, rc = ug.check_bundle(cid, root / "state/screens" / cid)
    if not rc:
        return None
    try:
        rows = [
            ln.split("\t")
            for ln in (root / "state/rules/SCREENS-REPOS.tsv").read_text().splitlines()
        ]
        start = any(r[0] == repo and dict(zip(rows[0], r)).get("start") for r in rows[1:])
    except (OSError, IndexError):
        start = False
    cmd = "%s/screens-bundle %s " % (HERE, cid)
    if start:
        cmd += "- --from-diff %s %s --repo %s --checkout %s" % (cwd, base[:9], repo, cwd)
    else:
        cmd += "<url-of-your-build> <routes-file>"
    why = out.getvalue().strip().split("WHY:SCREENS ", 1)[-1]
    return "make it: %s (%s)" % (cmd, why)


def rewrite(res, cid, why, msg, old):
    Path(res).write_text("DIDNT %s WHY:%s %s (was: %s)\n" % (cid, why, msg[:300], old[:200]))


def cutcheck(cid, res):
    old = Path(res).read_text(errors="replace").strip() if Path(res).exists() else ""
    if not old.startswith("DID "):
        return
    btxt = ""
    bp = Path(re.sub(r"\.result$", ".brief.md", str(res)))
    if bp.exists():
        btxt = bp.read_text(errors="replace")
    sys.path.insert(0, str(HERE))
    import cutgate

    if not cutgate.is_cutter(cid, btxt):
        return
    m = cutgate.CUTTER_CARDS_RE.search(old)
    ids = cutgate.expand_cutter_cards(m.group(1)) if m else []
    if not ids:
        v = m.group(1) if m else ""
        if v == "none" or v.startswith("transferred:"):
            return
        rewrite(res, cid, "CUTCHECK", "DID without %s" % cutgate.CUTTER_CARDS_FORM, old)
        print("CARDGATE %s: CUTCHECK DID without cards=" % cid)
        return
    repo = os.environ.get("CUTGATE_REPO", "/opt/mdaai/hq")
    wts = Path(os.environ.get("CUTGATE_WORKTREES", "/opt/mdaai/work/worktrees"))
    wd = Path(os.environ.get("CUTGATE_WORKERS", "/opt/mdaai/hq/state/workers"))
    briefs, missing, tmpd = [], "", None
    try:
        for i in ids:
            fname = "%s.brief.md" % i
            data = None
            try:
                gr = subprocess.run(
                    ["git", "-C", repo, "show", "card/%s:state/workers/%s" % (cid, fname)],
                    capture_output=True,
                )
                if gr.returncode == 0:
                    data = gr.stdout
            except OSError:
                data = None
            if data is not None:
                if tmpd is None:
                    tmpd = tempfile.mkdtemp(prefix="cutcheck-")
                tb = Path(tmpd) / fname
                tb.write_bytes(data)
                briefs.append(str(tb))
                continue
            wb = wts / cid / "state" / "workers" / fname
            if wb.exists():
                briefs.append(str(wb))
                continue
            b = wd / fname
            if b.exists():
                briefs.append(str(b))
            elif not missing:
                missing = i
        if missing:
            rewrite(res, cid, "CUTCHECK", "no brief %s" % missing, old)
            print("CARDGATE %s: CUTCHECK no brief %s" % (cid, missing))
            return
        r = subprocess.run(
            [
                sys.executable,
                "-I",
                str(HERE / "cutgate.py"),
                "briefcheck",
                *briefs,
                "--round",
                ",".join(ids),
            ],
            capture_output=True,
            text=True,
        )
        if r.returncode == 9:
            first = next((l for l in r.stdout.splitlines() if l.startswith("REFUSED")), "REFUSED ?")
            rewrite(res, cid, "CUTCHECK", first, old)
            print("CARDGATE %s: CUTCHECK %s" % (cid, first[:200]))
        elif r.returncode != 0:
            print(
                "WARN %s briefcheck error rc %d: %s"
                % (cid, r.returncode, (r.stderr or r.stdout)[:200])
            )
    finally:
        if tmpd is not None:
            shutil.rmtree(tmpd, ignore_errors=True)


def post(lane, cid, cwd, res):
    m, reg = shared_card(cid, cwd)
    if m:
        with m.locked(reg["tree"]):
            print("SHARED-WT %s %s" % (cid, m.salvage(m.load(reg["tree"]), cid, "before the gate")))
    try:
        return post_gate(lane, cid, cwd, res)
    finally:
        txt = Path(res).read_text(errors="replace") if Path(res).exists() else ""
        shared_mod().cmd_finish(cid, "DID" if txt.startswith("DID ") else "DIDNT")


def post_gate(lane, cid, cwd, res):
    try:
        cutcheck(cid, res)
    except Exception as e:
        print("WARN %s cutcheck error: %s" % (cid, str(e)[:200]))
    ok, cardgate = product(cwd)
    old = Path(res).read_text(errors="replace").strip() if Path(res).exists() else ""
    brief = re.sub(r"\.result$", ".brief.md", str(res))
    btxt = Path(brief).read_text(errors="replace") if Path(brief).exists() else ""
    judge = re.search(r"(?mi)^ROLE:.*\bjudge\b", btxt)
    form = old.startswith("DID ") and not judge and not held(cid, owner_of(btxt, cid))
    miss = fields_missing(btxt, old) if form else []
    if miss:
        msg = "result line has no %s (template: the RESULT line of the brief)" % " ".join(miss)
        rewrite(res, cid, "FIELDS", msg, old)
        if ok and owner_of(btxt, cid) == cid:
            cg("release", cid, "DIDNT")
        print("CARDGATE %s: FIELDS %s" % (cid, msg))
        return 10
    if not ok:
        return 0
    if not old.startswith("DID "):
        cg("release", cid, "DIDNT")
        return 0
    if judge:
        print("CARDGATE %s: judge, no claim" % cid)
        return 0
    owner = owner_of(btxt, cid)
    sm, sreg = shared_card(cid, cwd)
    if sm:
        owner = cid
    own_files = sm.card_changed(sreg, cid) if sm else None
    mine = lambda fs: fs if own_files is None else [f for f in fs if f in own_files]
    obrief = re.sub(r"[^/]+\.brief\.md$", owner + ".brief.md", brief)
    gbrief = obrief if Path(obrief).exists() else (brief if Path(brief).exists() else "")
    rel = (lambda st: cg("release", owner, st)) if owner == cid else (lambda st: None)
    tip = cardgate.tip_of(cwd)
    rc, base = git(cwd, "merge-base", "HEAD", tip)
    _, head = git(cwd, "rev-parse", "HEAD")
    if rc or base == head:
        rel("NOCHANGE")
        return 0
    _, names = git(cwd, "diff", "--name-only", "--no-renames", base, "HEAD")
    files = mine(names.split())
    lb = local_base(cwd, tip, base)
    dbase = base
    if lb:
        rcm, mb = git(cwd, "merge-base", lb, "HEAD")
        if not rcm and mb:
            dbase = mb
            _, own = git(cwd, "diff", "--name-only", "--no-renames", dbase, "HEAD")
            files = mine(own.split())
        else:
            print(
                "CARDGATE %s: no merge-base of local %s and HEAD, file list vs its tip"
                % (cid, lb[:9])
            )
            _, own = git(cwd, "diff", "--name-only", "--no-renames", lb, "HEAD")
            ownset = set(own.split())
            files = [f for f in files if f in ownset]
    if not files:
        rel("NOCHANGE")
        return 0
    if form:
        try:
            _miss = screens_missing(owner, cwd, files, dbase)
        except Exception as e:
            _miss = None
            print("WARN %s screens check error: %s" % (cid, str(e)[:200]))
        if _miss:
            rewrite(res, cid, "SCREENS", _miss, old)
            rel("DIDNT")
            print("CARDGATE %s: SCREENS %s" % (cid, _miss))
            return 10
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import artefactgate as _ag

        _bt = (Path(gbrief).read_text(errors="replace") if gbrief else "") + "\n" + btxt
        _out = _ag.out_dir(_bt, owner)
        _miss = _ag.missing(_bt, _out)
        if _miss:
            _msg = "%s not in %s" % (", ".join(_miss), _out)
            rewrite(res, cid, "ARTEFACT", _msg, old)
            rel("DIDNT")
            print("CARDGATE %s: ARTEFACT %s" % (cid, _msg))
            return 10
    except Exception as e:
        print("WARN %s artefactgate error: %s" % (cid, str(e)[:200]))
    if sm:
        tr = [
            s[:9]
            for s in sm.card_shas(sreg["tree"], cid)
            if cardgate.TRAILER_RE.search(git(cwd, "log", "-1", "--format=%B", s)[1])
        ]
        rct, oct_ = (8, "WHY:TRAILER " + " ".join(tr)) if tr else (0, "")
    else:
        rct, oct_ = cg("trailers", owner, "--lane", lane, "--repo", cwd, "--base", base)
    if rct:
        rewrite(res, cid, "TRAILER", oct_, old)
        rel("DIDNT")
        print(oct_)
        return 8
    tmp = os.environ.get("TMPDIR") or tempfile.gettempdir()
    Path(tmp).mkdir(parents=True, exist_ok=True)
    fd, dpath = tempfile.mkstemp(prefix="cardgate-%s-" % cid, suffix=".diff", dir=tmp)
    diff = Path(dpath)
    try:
        with os.fdopen(fd, "w") as f:
            subprocess.run(
                ["git", "-C", cwd, "diff", "--binary", "--no-renames", dbase, "HEAD", "--", *files],
                stdout=f,
            )
        if lb:
            print("CARDGATE %s: gate base=local %s (origin %s behind)" % (cid, lb[:9], tip[:9]))
        gbase = lb or base
        if lb and dbase != lb:
            ix = dpath + ".idx"
            env = dict(os.environ, GIT_INDEX_FILE=ix)
            okr = (
                subprocess.run(
                    ["git", "-C", cwd, "read-tree", lb], env=env, capture_output=True
                ).returncode
                == 0
            )
            okc = (
                okr
                and subprocess.run(
                    ["git", "-C", cwd, "apply", "--cached", "--check", dpath],
                    env=env,
                    capture_output=True,
                ).returncode
                == 0
            )
            Path(ix).unlink(missing_ok=True)
            if not okc:
                gbase = dbase
        cfiles = files
        stk = ""
        for t in (
            btxt,
            Path(gbrief).read_text(errors="replace") if gbrief and gbrief != brief else "",
        ):
            m = re.search(r"(?m)^STACK-BASE:\s*(card/\S+)", t)
            if m:
                stk = m.group(1)
                break
        if stk:
            rcs, _ = git(cwd, "rev-parse", "--verify", stk + "^{commit}")
            if rcs:
                print(
                    "WARN CARDGATE %s: STACK-BASE %s not resolvable, claiming whole diff"
                    % (cid, stk)
                )
            else:
                rcf, fork = git(cwd, "merge-base", stk, "HEAD")
                _, sown = git(
                    cwd, "diff", "--name-only", "--no-renames", stk if rcf else fork.strip(), "HEAD"
                )
                sset = set(sown.split())
                cfiles = [f for f in files if f in sset]
                if len(cfiles) < len(files):
                    print(
                        "CARDGATE %s: stack-base %s excludes %d base-card files from claim"
                        % (cid, stk, len(files) - len(cfiles))
                    )
        names = "\n".join(cfiles)
        extra = xfail_entries(old, *([btxt] if gbrief != brief else []))
        xf = [e for e in extra if "::" not in e]
        xcmd = None
        if extra and gbrief:
            gbtxt = Path(gbrief).read_text(errors="replace")
            merged = list(dict.fromkeys(xfail_entries(gbtxt) + extra))
            xcmd = xfail_gate_cmd(
                gbrief,
                merged,
                str(
                    Path(os.environ.get("CARDGATE_ROOT", "/opt/mdaai/hq/state/cards"))
                    / "logs"
                    / (cid + ".xfail.json")
                ),
            )
        reg = cardgate.append_only_paths(cardgate.repo_key(cwd))
        excl = []
        if reg:
            dtxt = diff.read_text(errors="replace")
            for f in cfiles:
                if cardgate.norm_path(f) in reg:
                    rc_s, content = git(cwd, "show", "HEAD:" + f)
                    if rc_s != 0 or not cardgate.append_only(dtxt, f, content=content):
                        excl.append(f)
        rc, out = 0, ""
        if stk and not cfiles:
            print("CARDGATE %s: stacked on %s, no own files to claim" % (cid, stk))
        else:
            rc, out = cg(
                "claim",
                owner,
                "--lane",
                lane,
                "--repo",
                cwd,
                "--files",
                ",".join(names.split()),
                *(["--exclusive-files", ",".join(excl)] if excl else []),
                "--no-dedupe",
                "--status",
                "running",
            )
        if rc:
            rewrite(res, cid, "CLAIM", out, old)
            rel("DIDNT")
            print(out)
            return 5
        st = Path(os.environ.get("CARDGATE_ROOT", "/opt/mdaai/hq/state/cards")) / "logs"
        st.mkdir(parents=True, exist_ok=True)
        ownf = st / (cid + ".own")
        ownf.unlink(missing_ok=True)
        if stk and len(cfiles) < len(files):
            ownf.write_text("\n".join(cfiles) + "\n")
        rc, out = cg(
            "gate",
            owner,
            "--lane",
            lane,
            "--repo",
            cwd,
            "--base",
            gbase,
            *(["--tip", lb] if lb else []),
            "--diff",
            str(diff),
            "--deps",
            git(cwd, "rev-parse", "--show-toplevel")[1],
            "--log",
            str(st / (cid + ".log")),
            *(["--own-files", str(ownf)] if ownf.exists() else []),
            *(["--brief", gbrief] if gbrief else []),
            *(["--cmd", xcmd] if xcmd else []),
            *(["--expect-fail", ",".join(xf)] if xf else []),
        )
        last = out.splitlines()[-1] if out else ""
        if rc:
            m = re.search(r"WHY:(OWNCHECK(?:-SETUP)?|STALEBASE) (.*)", out)
            rewrite(res, cid, m.group(1) if m else "OWNCHECK", m.group(2) if m else last, old)
            rel("DIDNT")
            print(out)
            return rc
        cg("status", owner, "did-unlanded")
        print(last)
        return 0
    finally:
        diff.unlink(missing_ok=True)


if __name__ == "__main__":
    a = sys.argv[1:]
    if len(a) == 5 and a[0] == "pre":
        sys.exit(pre(*a[1:]))
    if len(a) == 5 and a[0] == "post":
        sys.exit(post(*a[1:]))
    print(__doc__)
    sys.exit(2)
