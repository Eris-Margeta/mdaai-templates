#!/usr/bin/env python3
# cardgate.py: keeps the shared rules for cards: duplicates, file claims, own checks and release.
# Called by the worker launcher and the landing scripts at fixed points of a card's life.
# Without it, two workers can edit the same files, or unchecked work can be reported as done.
import argparse, atexit, fcntl, signal, fnmatch, hashlib, json, os, re, shlex, shutil, subprocess, sys, tempfile, time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import sys as _sys, os as _os

_sys.path.insert(0, _os.path.dirname(_os.path.realpath(__file__)))
import files_spec

D = "/opt/mdaai/hq"
ROOT = Path(os.environ.get("CARDGATE_ROOT", D + "/state/cards"))
NL_REJ = Path(os.environ.get("CARDGATE_NL_REJECTED", D + "/state/nightlane/rejected.tsv"))
AUTOLAND_ST = Path(os.environ.get("CARDGATE_AUTOLAND_STATE", D + "/state/autoland"))
SELF = Path(os.environ.get("CARDGATE_SELF_MTIME_OF", str(Path(__file__).resolve())))
TERMINAL = {"LANDED", "ABANDONED", "DIDNT", "NOCHANGE"}
LIVE = {"open", "running", "did-unlanded"}
F_CLAIMS, F_CARDS, F_CONS, F_REJ = "CLAIMS.tsv", "CARDS.tsv", "CONSUMED.tsv", "REJECTED.tsv"
F_APPEND = "APPEND-ONLY.tsv"
F_CLAIMLOG = "CLAIMS-LOG.tsv"


def now():
    return time.strftime("%F %T")


def rows(name):
    p = ROOT / name
    if not p.exists():
        return []
    return [
        l.rstrip("\n").split("\t")
        for l in p.read_text().splitlines()
        if l.strip() and not l.startswith("#")
    ]


def write(name, rs):
    p = ROOT / name
    t = p.with_suffix(".tmp%d" % os.getpid())
    t.write_text("".join("\t".join(r) + "\n" for r in rs))
    t.replace(p)


def append(path, r):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write("\t".join(str(x).replace("\t", " ").replace("\n", " ") for x in r) + "\n")


class Lock:
    def __enter__(self):
        ROOT.mkdir(parents=True, exist_ok=True)
        self.f = open(ROOT / ".lock", "w")
        fcntl.flock(self.f, fcntl.LOCK_EX)

    def __exit__(self, *a):
        fcntl.flock(self.f, fcntl.LOCK_UN)
        self.f.close()


def git(repo, *a, check=False, **kw):
    r = subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True, **kw)
    if check and r.returncode:
        raise SystemExit("git %s failed: %s" % (" ".join(a), r.stderr.strip()[:300]))
    return r


def repo_key(repo):
    r = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    if r.returncode == 0 and r.stdout.strip():
        c = Path(r.stdout.strip())
        return (c.parent if c.name == ".git" else c).name.removesuffix(".git")
    return Path(str(repo)).name


def is_product(repo):
    r = git(repo, "rev-parse", "--show-toplevel")
    return r.returncode == 0 and repo_key(repo) != "MDAAI-HQ"


def split(v):
    return files_spec.parse(v)


def overlaps(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def tip_of(repo, tip=None):
    for ref in ([tip] if tip else []) + [
        "refs/remotes/upstream/develop",
        "refs/remotes/origin/develop",
        "refs/remotes/origin/main",
        "refs/heads/develop",
        "refs/heads/main",
        "HEAD",
    ]:
        r = git(repo, "rev-parse", "-q", "--verify", ref + "^{commit}")
        if r.returncode == 0:
            return r.stdout.strip()
    raise SystemExit("no tip ref in %s" % repo)


def reject(lane, card, reason, detail, item=""):
    r = [now(), lane, card, reason, (item + " " if item else "") + detail[:400]]
    append(ROOT / F_REJ, r)
    if lane == "nightlane":
        append(NL_REJ, r)


def dedupe(a, repo_k):
    cards = rows(F_CARDS)
    if a.item:
        for c in rows(F_CONS):
            if c[0] == a.item and c[1] != a.card:
                return "CONSUMED", "item %s already consumed by %s" % (a.item, c[1])
        for c in cards:
            if c[0] != a.card and c[2] == repo_k and c[3] == a.item and c[5] in LIVE | {"LANDED"}:
                return "DUP-ITEM", "item %s is card %s (%s)" % (a.item, c[0], c[5])
    for t in a.target or []:
        for c in cards:
            if (
                c[0] != a.card
                and c[2] == repo_k
                and c[5] in LIVE | {"LANDED"}
                and t in c[4].split(";")
            ):
                return "DUP-TARGET", "target %s is card %s (%s)" % (t, c[0], c[5])
    if a.test or a.covered:
        tip = tip_of(a.repo, a.tip)
        for name in a.test or []:
            if git(a.repo, "grep", "-q", "-F", "-w", "-e", name, tip).returncode == 0:
                return "ON-TIP", "test %s already exists on tip %s" % (name, tip[:9])
        for cv in a.covered or []:
            f, _, syms = cv.partition("=")
            r = git(a.repo, "show", "%s:%s" % (tip, f))
            if r.returncode or not syms:
                continue
            body = r.stdout
            if f.endswith(".rs"):
                body = body.split("#[cfg(test)]", 1)[1] if "#[cfg(test)]" in body else ""
            ss = [s for s in syms.split(",") if s]
            if body and all(re.search(r"\b%s\b" % re.escape(s), body) for s in ss):
                return "ON-TIP", "%s on tip %s already tests %s" % (f, tip[:9], ",".join(ss))
    return None


def _parent_chain(card):
    chain = {card}
    cur = card
    while True:
        nxt = re.sub(r"-(?:A?F|R)\d+$", "", cur)
        if nxt == cur:
            return chain
        chain.add(nxt)
        cur = nxt


def norm_path(p):
    p = p.strip()
    while p.startswith("./"):
        p = p[2:]
    return p.rstrip("/")


def append_only_paths(repo_k):
    return {
        norm_path(r[1]) for r in rows(F_APPEND) if len(r) >= 2 and r[0] == repo_k and r[1].strip()
    }


def generated_mod():
    try:
        import generated_files
    except ImportError:
        return None
    return generated_files


def generated_free(path, repo):
    m = generated_mod()
    return m.free(path, repo) if m and repo else (False, None)


def claim_mode(row):
    if len(row) >= 7 and row[6] in ("append", "union"):
        return row[6]
    return "exclusive"


def _parse_check_attr_z(out):
    parts = out.split("\0")
    res = {}
    for i in range(0, len(parts) - 2, 3):
        p, attr, val = parts[i], parts[i + 1], parts[i + 2]
        if attr == "merge":
            res[norm_path(p)] = val
    return res


def _parse_check_attr_lines(out):
    res = {}
    for line in out.splitlines():
        parts = line.rsplit(": ", 2)
        if len(parts) == 3 and parts[1] == "merge":
            res[norm_path(parts[0])] = parts[2]
    return res


def check_merge_attr(repo, paths):
    uniq = list(dict.fromkeys(norm_path(p) for p in paths if norm_path(p)))
    if not uniq:
        return {}
    override = os.environ.get("CARDGATE_CHECK_ATTR_CMD")
    if override:
        r = subprocess.run([override, str(repo or ""), *uniq], capture_output=True, text=True)
        if r.returncode != 0:
            return {}
        return (
            _parse_check_attr_z(r.stdout) if "\0" in r.stdout else _parse_check_attr_lines(r.stdout)
        )
    if not repo:
        return {}
    bare = git(repo, "rev-parse", "--is-bare-repository")
    if bare.returncode != 0:
        return {}
    args = ["check-attr", "-z"]
    if bare.stdout.strip() == "true":
        args.append("--source=HEAD")
    args += ["merge", "--", *uniq]
    r = git(repo, *args)
    if r.returncode != 0:
        return {}
    return _parse_check_attr_z(r.stdout)


def union_paths(repo, paths, check_attr=None):
    uniq = list(dict.fromkeys(norm_path(p) for p in paths if norm_path(p)))
    if not uniq:
        return set()
    fn = check_attr or check_merge_attr
    if check_attr is None and not repo and not os.environ.get("CARDGATE_CHECK_ATTR_CMD"):
        return set()
    attrs = fn(repo, uniq) or {}
    return {norm_path(p) for p, v in attrs.items() if v == "union"}


def _diff_section(diff_text, path):
    want = norm_path(path)
    lines = diff_text.splitlines()
    sections = []
    cur = None
    for line in lines:
        if line.startswith("diff --git "):
            if cur is not None:
                sections.append(cur)
            m = re.match(r'^diff --git (?:"?a/([^"\t]+)"?) (?:"?b/([^"\t]+)"?)$', line)
            p = norm_path(m.group(2)) if m else ""
            cur = [p, [line]]
        else:
            if cur is None:
                cur = ["", [line]]
            else:
                cur[1].append(line)
    if cur is not None:
        sections.append(cur)
    for p, slines in sections:
        if p == want:
            return slines
        for l in slines:
            if l.startswith("+++ ") and not l.startswith("+++ /dev/null"):
                cand = l[4:].split("\t", 1)[0].strip().strip('"')
                if cand.startswith("b/"):
                    cand = cand[2:]
                if norm_path(cand) == want:
                    return slines
    return None


def append_only(diff_text, path, content=None):
    slines = _diff_section(diff_text or "", path)
    if not slines:
        return False
    removed = []
    added = []
    in_hunk = False
    for line in slines:
        if line.startswith("deleted file mode") or line.startswith("+++ /dev/null"):
            return False
        if line.startswith("Binary files ") or line == "GIT binary patch":
            return False
        if line.startswith("@@ "):
            in_hunk = True
            continue
        if not in_hunk:
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("-"):
            removed.append(line[1:])
        elif line.startswith("+"):
            added.append(line[1:])
    if not added:
        return False
    avail = Counter(added)
    for r in removed:
        if avail[r] > 0:
            avail[r] -= 1
        elif avail[r + ","] > 0:
            avail[r + ","] -= 1
        else:
            return False
    if norm_path(path).lower().endswith(".json") and content is not None:
        try:
            json.loads(content)
        except (ValueError, TypeError):
            return False
    return True


def _fix_parents(card):
    out, cur = {card}, card
    while True:
        nxt = re.sub(r"-(?:ACI|AC|AF|MF|F|R)\d+$", "", cur)
        if nxt == cur:
            return out
        out.add(nxt)
        cur = nxt


def redirects_to(c, targets):
    try:
        path = json.loads((AUTOLAND_ST / (c + ".json")).read_text()).get("path") or []
    except (OSError, ValueError, AttributeError):
        return False
    return any("redirect>" + t in path for t in targets)


SHARED_WT = Path(os.environ.get("SHARED_WT_DIR", D + "/state/shared-wt"))


def shared_members(cards):
    out = set()
    for c in cards:
        try:
            reg = json.loads((SHARED_WT / (c + ".json")).read_text())
        except (OSError, ValueError):
            continue
        if reg.get("state") == "landing":
            out |= set(reg.get("cards") or ())
    return out


def live_overlap(card, repo_k, files, exclusive_files=None, repo=None, check_attr=None):
    exempt = _parent_chain(card)
    exempt |= shared_members(exempt | _fix_parents(card))
    reg = append_only_paths(repo_k)
    excl = {norm_path(x) for x in (exclusive_files or ())}
    live_rows = [
        c
        for c in rows(F_CLAIMS)
        if c[0] not in exempt
        and c[1] == repo_k
        and c[4] in LIVE
        and not redirects_to(c[0], exempt | _fix_parents(card))
    ]
    if not live_rows:
        return None
    hits = []
    for c in live_rows:
        for f in files:
            if overlaps(f, c[2]):
                hits.append((c, f))
    if not hits:
        return None
    cand_paths = []
    for c, f in hits:
        cand_paths.append(norm_path(f))
        cand_paths.append(norm_path(c[2]))
    unions = union_paths(repo, cand_paths, check_attr=check_attr)
    made = {}
    for c, f in hits:
        cmode = claim_mode(c)
        cnorm = norm_path(c[2])
        fnorm = norm_path(f)
        if fnorm == cnorm:
            if fnorm in unions:
                continue
            if fnorm not in made:
                made[fnorm] = generated_free(fnorm, repo)[0]
            if made[fnorm]:
                continue
        else:
            specific = fnorm if (cnorm and fnorm.startswith(cnorm + "/")) else cnorm
            if specific in unions:
                continue
        f_append = fnorm in reg and fnorm not in excl
        if fnorm == cnorm and f_append and cmode == "append":
            continue
        return f, c[0], c[4]
    return None


ROUND_TAIL = r"(?:-(?:ACI|AC|AF|MF|F|R)\d+)+"


def finished_shas(card):
    w = Path(os.environ.get("CARDGATE_WORKERS", D + "/state/workers"))
    pat = re.compile(re.escape(card) + ROUND_TAIL + r"\.brief\.md")
    rounds = [n[: -len(".brief.md")] for n in os.listdir(w) if pat.fullmatch(n)]
    shas = []
    for c in [card] + rounds:
        res, start = w / (c + ".result"), w / (c + ".run.sh")
        txt = res.read_text(errors="replace").strip() if res.exists() else ""
        if not txt or (start.exists() and start.stat().st_mtime > res.stat().st_mtime):
            return None
        if txt.startswith("DID "):
            shas += re.findall(r"\bsha=([0-9a-f]{7,40})\b", txt)
        elif c == card:
            return None
    return shas


def landing_base(card, repo):
    have = [
        b
        for b in ("develop", "main")
        if git(repo, "rev-parse", "-q", "--verify", "refs/heads/%s^{commit}" % b).returncode == 0
    ]
    b = Path(os.environ.get("CARDGATE_WORKERS", D + "/state/workers")) / (card + ".brief.md")
    m = b.exists() and re.search(
        r"(?m)^WORKTREE:.*\bbase (develop|main)\b", b.read_text(errors="replace")
    )
    if m:
        return m[1] if m[1] in have else None
    return have[0] if len(have) == 1 else None


def branch_files(card, repo, shas):

    def out(*a):
        return git(repo, *a, check=True, timeout=20).stdout

    base = landing_base(card, repo)
    if not base:
        return None
    tip = out("rev-parse", "--verify", "refs/heads/card/%s^{commit}" % card).strip()
    for s in shas:
        out("merge-base", "--is-ancestor", s, tip)
    mb = out("merge-base", "--all", "refs/heads/" + base, tip).split()
    if len(mb) != 1:
        return None
    names = out("diff-tree", "-r", "-z", "--name-only", "--no-renames", mb[0], tip)
    return [f for f in names.split("\0") if f], "%s@%s" % (base, mb[0]), tip


def shrink_locked(card, repo_k, repo):
    cl = rows(F_CLAIMS)
    mine = [c for c in cl if c[0] == card and c[1] == repo_k and c[4] in LIVE]
    if not repo or not mine or any(c[4] != "did-unlanded" for c in mine):
        return False
    try:
        shas = finished_shas(card)
        got = None if shas is None else branch_files(card, repo, shas)
        if not got or not got[0]:
            return False
        files, base, tip = got

        def changed(p):
            if "*" in p:
                return any(f.startswith(p.split("*")[0]) for f in files)
            return any(overlaps(f, p) for f in files)

        gone = [c for c in mine if not changed(norm_path(c[2]))]
        if not gone or len(gone) == len(mine):
            return False
        n = len(mine)
        old = json.dumps(gone, ensure_ascii=False)
        append(ROOT / F_CLAIMLOG, [now(), card, repo_k, n, n - len(gone), base, tip, old])
        write(F_CLAIMS, [c for c in cl if c not in gone])
    except (OSError, ValueError, subprocess.SubprocessError, SystemExit):
        return False
    return True


def overlap_now(card, repo_k, files, excl, repo):
    seen = set()
    while True:
        o = live_overlap(card, repo_k, files, excl, repo=repo)
        if not o or o[1] in seen or not shrink_locked(o[1], repo_k, repo):
            return o
        seen.add(o[1])


def set_status(card, st):
    cl = rows(F_CLAIMS)
    for c in cl:
        if c[0] == card and (c[4] in LIVE or st in TERMINAL):
            c[4] = st
    write(F_CLAIMS, cl)
    cs = rows(F_CARDS)
    for c in cs:
        if c[0] == card:
            c[5], c[6] = st, now()
    write(F_CARDS, cs)


def cmd_dedupe(a):
    k = repo_key(a.repo)
    with Lock():
        d = dedupe(a, k)
        if d:
            reject(a.lane, a.card, d[0], d[1], a.item or "")
            print("REJECT %s %s" % d)
            return 3
    print("OK dedupe")
    return 0


def cmd_overlap(a):
    q = (a.card, repo_key(a.repo), split(a.files), split(a.exclusive_files), a.repo)
    o = live_overlap(*q)
    if o:
        with Lock():
            o = overlap_now(*q)
    if o:
        print("WAIT overlap %s held by %s (%s)" % o)
        return 5
    print("OK no overlap")
    return 0


bare_prose = files_spec.bare_prose


def repo_dirs(key):
    return [p for p in (Path("/opt/mdaai/work") / key, Path("/opt/mdaai/data") / key) if p.exists()]


def cmd_claim(a):
    k = repo_key(a.repo)
    files = split(a.files)
    if not files:
        print("REFUSED claim needs --files")
        return 2
    b = files_spec.broad_tokens(a.files)
    if b:
        print(
            "REFUSED claim WHY:BROADCLAIM FILES %s is a whole top-level shared dir: name a subdir or file (docs/<area>/**, docs/<n>-x.md)"
            % b
        )
        return 2
    _, bad = files_spec.validate(a.files, a.repo, a.card)
    if bad:
        print(
            "REFUSED claim FILES has prose tokens %s: write repo paths or globs (src/**, apps/x/*.kt), one per comma/space, no sentences; "
            "report-only card: FILES: state/out/<ID>/**" % bad
        )
        return 2
    with Lock():
        reap_locked()
        if not a.no_dedupe:
            d = dedupe(a, k)
            if d:
                reject(a.lane, a.card, d[0], d[1], a.item or "")
                print("REJECT %s %s" % d)
                return 3
        excl = split(a.exclusive_files)
        o = overlap_now(a.card, k, files, excl, a.repo)
        if o:
            reject(a.lane, a.card, "OVERLAP", "%s held by %s (%s)" % o, a.item or "")
            print("WAIT overlap %s held by %s (%s)" % o)
            old = generated_free(norm_path(o[0]), a.repo)[1]
            if old:
                try:
                    generated_mod().report_wait(a.repo, norm_path(o[0]), old)
                except (OSError, ValueError) as e:
                    print("generated files: %s" % e, file=sys.stderr)
            return 5
        st = a.status or "open"
        reg = append_only_paths(k)
        unions = union_paths(a.repo, files)
        excl_set = {norm_path(x) for x in excl}
        cl = [c for c in rows(F_CLAIMS) if not (c[0] == a.card and c[4] in LIVE)]
        t = now()
        for f in files:
            fnorm = norm_path(f)
            if fnorm in unions:
                cl.append([a.card, k, f, t, st, a.lane, "union"])
            elif fnorm in reg and fnorm not in excl_set:
                cl.append([a.card, k, f, t, st, a.lane, "append"])
            else:
                cl.append([a.card, k, f, t, st, a.lane])
        write(F_CLAIMS, cl)
        cs = [c for c in rows(F_CARDS) if c[0] != a.card]
        cs.append([a.card, a.lane, k, a.item or "-", ";".join(a.target or []) or "-", st, now()])
        write(F_CARDS, cs)
        if a.item and not any(c[0] == a.item for c in rows(F_CONS)):
            append(ROOT / F_CONS, [a.item, a.card, now()])
    print("CLAIMED %s %s %d file(s)" % (a.card, k, len(files)))
    return 0


def cmd_status(a):
    with Lock():
        set_status(a.card, a.status)
    print("STATUS %s %s" % (a.card, a.status))
    return 0


def cmd_release(a):
    st = a.status.upper()
    if st not in TERMINAL:
        print("REFUSED release status must be one of %s" % sorted(TERMINAL))
        return 2
    with Lock():
        for c in {a.card} | (shared_members({a.card}) if st == "LANDED" else set()):
            set_status(c, st)
    print("RELEASED %s %s" % (a.card, st))
    if (
        st == "LANDED"
    ):
        tc = treecache_mod()
        if tc:
            try:
                r = tc.budget(a.card)
                if r and r[3]:
                    print("ALARM WHY:GATE-BUDGET %s %d min" % (a.card, round(r[0] / 60)))
            except Exception as e:
                print("treecache budget: %s" % e, file=sys.stderr)
        gen = generated_mod()
        for k in {c[2] for c in rows(F_CARDS) if c[0] == a.card} if gen else ():
            try:
                gen.after_landing(k)
            except Exception as e:
                print("generated files: %s" % e, file=sys.stderr)
    return 0


def parse_age(s):
    m = re.fullmatch(r"(\d+)d(\d+)h", s or "")
    if m:
        return int(m[1]) * 86400 + int(m[2]) * 3600, 3600
    m = re.fullmatch(r"(\d+)h(\d+)m", s or "")
    if m:
        return int(m[1]) * 3600 + int(m[2]) * 60, 60
    m = re.fullmatch(r"(\d+)m", s or "")
    if m:
        return int(m[1]) * 60, 60
    return None


def sweep_locked():
    cl = rows(F_CLAIMS)
    dropped, keep = [], []
    for c in cl:
        if len(c) >= 6 and c[4] in LIVE and bare_prose(c[2], next(iter(repo_dirs(c[1])), None)):
            dropped.append(c)
        else:
            keep.append(c)
    if dropped:
        write(F_CLAIMS, keep)
        for c in dropped:
            print("DROPPED prose claim %s %s %r" % (c[0], c[1], c[2]))
    term = {
        "LANDED": "LANDED",
        "DONE": "LANDED",
        "ABANDONED": "ABANDONED",
        "SUPERSEDED": "ABANDONED",
    }
    led, tterm = {}, {}
    lp = ROOT / "LEDGER.tsv"
    lm = lp.stat().st_mtime if lp.exists() else None
    for r in rows("LEDGER.tsv"):
        if len(r) > 1 and r[1] in term:
            led[r[0]] = term[r[1]]
            pa = parse_age(r[2]) if len(r) > 2 and lm is not None else None
            tterm[r[0]] = (
                lm - pa[0] if pa else None
            )
    live = {c[0] for c in rows(F_CLAIMS) if c[4] in LIVE}
    n = 0
    for card in sorted(live):
        if card in led:
            newer = None
            for c in rows(F_CLAIMS):
                if c[0] != card or c[4] not in LIVE:
                    continue
                try:
                    ct = time.mktime(time.strptime(c[3], "%Y-%m-%d %H:%M:%S"))
                except (ValueError, IndexError):
                    ct = None
                if tterm[card] is None or ct is None or ct > tterm[card]:
                    newer = c
                    break
            if newer:
                print(
                    "KEPT reopened %s claim=%s terminal~%s"
                    % (
                        card,
                        newer[3] if len(newer) > 3 else "?",
                        time.strftime("%F %T", time.localtime(tterm[card])) if tterm[card] else "?",
                    )
                )
                continue
            set_status(card, led[card])
            print("SWEPT %s %s" % (card, led[card]))
            n += 1
    return n, len(dropped)


def cmd_sweep(a):
    seeds_tidy()
    with Lock():
        n, d = sweep_locked()
    print("OK sweep released=%d dropped_prose=%d" % (n, d))
    return 0


def reap_locked():
    w = Path(os.environ.get("CARDGATE_WORKERS", D + "/state/workers"))
    cl = rows(F_CLAIMS)
    gone = {
        c[0]
        for c in cl
        if c[4] in ("open", "running")
        and c[5] != "nightlane"
        and (w / (c[0] + ".result")).exists()
        and (w / (c[0] + ".result")).read_text(errors="replace").startswith("DIDNT")
    }
    for g in gone:
        set_status(g, "DIDNT")


def cmd_reap(a):
    with Lock():
        reap_locked()
    print("OK reap")
    return 0


def cmd_note(a):
    reject(a.lane, a.card, a.reason, a.detail, a.item or "")
    print("NOTED %s %s" % (a.card, a.reason))
    return 0


def cmd_list(a):
    for c in rows(F_CLAIMS):
        if not a.live or c[4] in LIVE:
            print("\t".join(c))
    return 0


def sh(cmd, cwd, log, env=None, timeout=1200):
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.realpath(__file__)), "lib"))
    import wait_active

    e = dict(os.environ, **(env or {}))
    for d in _MEM_LIVE:
        if (str(cwd) + "/").startswith(d + "/wt/") and "TMPDIR" not in (env or {}):
            e["TMPDIR"] = d + "/tmp"
    for d, store in _PNPM_STORE.items():
        if (str(cwd) + "/").startswith(d + "/"):
            e["pnpm_config_store_dir"] = store
    t0 = time.monotonic()
    rc, out = wait_active.run(
        ["bash", "-c", "umask 022; " + cmd],
        timeout,
        cwd=str(cwd),
        env=e,
        name="cardgate",
        text_out=True,
    )
    if rc == 124:
        out += "\nTIMEOUT %ss (idle or hard cap, see wait-active)" % timeout
    with open(log, "a") as f:
        f.write("$ (%s) %s\nrc=%s\n" % (cwd, cmd, rc))
        f.write("took=%.1fs\n%s\n" % (time.monotonic() - t0, out))
    return rc, out


def main_checkout(repo):
    r = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    c = Path(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip() else None
    cands = [c.parent] if c and c.name == ".git" else []
    cands.append(Path("/opt/mdaai/work") / repo_key(repo))
    for d in cands:
        if (d / "node_modules").is_dir() or (d / "apps/admin/api/node_modules").is_dir():
            return d
    return None


def has_deps(d):
    return (d / "node_modules").is_dir() or (d / "apps/admin/api/node_modules").is_dir()


LOCKS = ("pnpm-lock.yaml", "package-lock.json", "bun.lock", "bun.lockb")


def same_lock(src, wt):
    for n in LOCKS:
        a, b = src / n, wt / n
        if a.exists() != b.exists():
            return False
        if a.exists() and a.read_bytes() != b.read_bytes():
            return False
    return True


def missing_ws_deps(wt, src=None):
    miss = []
    for pj in (
        sorted(wt.glob("package.json"))
        + sorted(wt.glob("*/package.json"))
        + sorted(wt.glob("*/*/package.json"))
        + sorted(wt.glob("*/*/*/package.json"))
    ):
        d = pj.parent
        if "node_modules" in d.parts or (d / "node_modules").exists():
            continue
        if src and (src / d.relative_to(wt) / "package.json").exists():
            continue
        try:
            j = json.loads(pj.read_text())
        except Exception:
            continue
        if j.get("dependencies") or j.get("devDependencies"):
            miss.append(str(d.relative_to(wt)))
    return miss


REQUIRED_NM = ("packages/backend/native-pin/node_modules",)


def required_nm(wt):
    if not (wt / "apps/server").is_dir():
        return []
    out = []
    for rel in REQUIRED_NM:
        pj = wt / Path(rel).parent / "package.json"
        try:
            j = json.loads(pj.read_text())
        except Exception:
            continue
        if j.get("dependencies") or j.get("devDependencies"):
            out.append(rel)
    return out


def lock_importers(wt):
    return {
        m.strip("'\"")
        for section in re.findall(
            r"^importers:\n(.*?)(?=^\S|\Z)", (wt / "pnpm-lock.yaml").read_text(), re.M | re.S
        )
        for m in re.findall(r"^  (\S[^\n]*?):(?: \{\})?$", section, re.M)
    }


def link_node_modules(src, wt, links, skip=()):
    root, new = wt.resolve(), []
    for nm in sorted(
        set(src.glob("node_modules"))
        | set(src.glob("*/node_modules"))
        | set(src.glob("*/*/node_modules"))
        | set(src.glob("*/*/*/node_modules"))
    ):
        rel = nm.relative_to(src)
        link = wt / rel
        if (
            nm.is_dir()
            and str(rel.parent) not in skip
            and "node_modules" not in rel.parent.parts
            and "apps/admin/api" not in str(rel)
            and link.parent.is_dir()
            and link.parent.resolve().is_relative_to(
                root
            )
            and not link.exists()
            and not link.is_symlink()
        ):
            link.symlink_to(nm)
            links.append(link)
            new.append(str(rel))
    return new


def uninstalled_card_packages(wt):
    lock = wt / "pnpm-lock.yaml"
    if not lock.is_file():
        return []
    importers = lock_importers(wt)
    out = []
    changed = git(wt, "diff", "--cached", "--name-only", "--diff-filter=AMR", "-z").stdout
    for f in changed.split("\0"):
        p = Path(f)
        if (
            p.name != "package.json"
            or str(p.parent) not in importers
            or (wt / p.parent / "node_modules").is_dir()
        ):
            continue
        try:
            j = json.loads((wt / p).read_text())
        except Exception:
            continue
        if j.get("dependencies") or j.get("devDependencies"):
            out.append(str(p.parent))
    return out


_PNPM_STORE = {}


def pnpm_own_modules(wt, src, links, log):
    state = src / "node_modules/.modules.yaml"
    if not ((wt / "pnpm-lock.yaml").is_file() and state.is_file() and shutil.which("pnpm")):
        return False
    m = re.search(r'"?storeDir"?:\s*"?([^"\n,]+)', state.read_text())
    stores = [None] + ([m[1].strip()] if m and os.path.isdir(m[1].strip()) else [])
    for l in links:
        if l.is_symlink():
            l.unlink()

    def modules():
        return {d for g in ("", "*/", "*/*/", "*/*/*/") for d in wt.glob(g + "node_modules")}

    had = modules()
    for store in stores:
        cmd = "pnpm install --frozen-lockfile --offline"
        if store:
            cmd += " --store-dir " + shlex.quote(store)
        rc, _ = sh("set -o pipefail; %s 2>&1 | tail -15" % cmd, wt, log)
        if not rc:
            if store:
                _PNPM_STORE[str(wt)] = store
            with open(log, "a") as f:
                f.write("owncheck deps: own node_modules in the gate worktree (%s)\n" % cmd)
            return True
        for d in modules() - had:
            if not d.is_symlink():
                shutil.rmtree(d, ignore_errors=True)
    return False


def fix_deps(wt, src, links, log):

    def note(m):
        with open(log, "a") as f:
            f.write("owncheck deps: %s\n" % m)

    has_bun = (wt / "bun.lock").exists() or (wt / "bun.lockb").exists()
    differs = bool(src and src.is_dir() and not same_lock(src, wt))
    miss = missing_ws_deps(wt, src) if has_bun else []
    req = required_nm(wt)
    stale = (
        [r for r in req if not (src and (src / r).is_dir()) and not (wt / r).exists()]
        if has_bun
        else []
    )
    if has_bun and (differs or miss or stale or not links):
        for l in (
            links
        ):
            if l.is_symlink():
                l.unlink()
        note(
            "bun install --frozen-lockfile in gate worktree (lock differs=%s, ws without node_modules=%s)"
            % (differs, miss[:5])
            + (" (deps source stale: %s)" % ", ".join(stale) if stale else "")
        )
        rc, out = sh(
            "set -o pipefail; bun install --frozen-lockfile 2>&1 | tail -40",
            wt,
            log,
            timeout=900,  # hard-cap: sh() runs via lib/wait_active (soft limit, killed only when idle)
        )
        if rc:
            return "WHY:DEPS bun install --frozen-lockfile failed rc=%s: %s" % (
                rc,
                (out.strip().splitlines() or ["?"])[-1][:200],
            )
        for r in req:
            if not (wt / r).is_dir():
                return "WHY:DEPS %s missing after install" % r
        return None
    if not has_bun and src and src.is_dir() and pnpm_own_modules(wt, src, links, log):
        new = link_node_modules(src, wt, links, skip={"."} | lock_importers(wt))
        if new:
            note("linked, not part of the root's install: %s" % ", ".join(new[:10]))
        return not_installed(wt)
    if not has_bun and differs:
        for l in links:
            if l.is_symlink():
                l.unlink()
        if (wt / "pnpm-lock.yaml").exists():
            cmd, tool = "pnpm install --frozen-lockfile", "pnpm"
        elif (wt / "package-lock.json").exists():
            cmd, tool = "npm ci", "npm"
        else:
            return "WHY:DEPS lockfile differs from the deps source and there is no pnpm-lock.yaml/package-lock.json to install from"
        note("%s in gate worktree (lock differs)" % cmd)
        if not shutil.which(tool):
            return "WHY:DEPS %s not on PATH, cannot reinstall (lock differs)" % tool
        rc, out = sh("set -o pipefail; %s 2>&1 | tail -40" % cmd, wt, log)
        if rc:
            return "WHY:DEPS %s failed rc=%s: %s" % (
                cmd,
                rc,
                (out.strip().splitlines() or ["?"])[-1][:200],
            )
        return not_installed(wt)
    if not has_bun and src and src.is_dir():
        new = link_node_modules(src, wt, links)
        if new:
            note("linked for folders of the card: %s" % ", ".join(new[:10]))
    if src and src.is_dir() and (wt / "apps/server").is_dir():
        for rel in ("packages/backend/native-pin/node_modules", "apps/admin/api/node_modules"):
            nm, link = src / rel, wt / rel
            if nm.is_dir() and link.parent.is_dir() and not link.exists():
                link.symlink_to(nm)
                note("linked %s" % rel)
    for r in req:
        if not (wt / r).is_dir():
            return "WHY:DEPS %s missing after install" % r
    return None if has_bun else not_installed(wt)


def not_installed(wt):
    miss = uninstalled_card_packages(wt)
    if miss:
        return SetupMissing(
            "no node_modules in %s although its package.json names dependencies (install in the card's folder)"
            % (", ".join(miss[:5]))
        )
    return None


def scratch_root():
    for d in (os.environ.get("TMPDIR"), "/opt/mdaai/work/tmp"):
        if d and os.path.isdir(d):
            return d
    return None


def mem_dir(ident, need_gb):
    d = _mem_dir(ident, need_gb)
    if not d and mem_short(need_gb) and seeds_drop():
        d = _mem_dir(ident, need_gb)
    return d


def _mem_dir(ident, need_gb):
    tool = Path(__file__).resolve().parent / "scratch-dir"
    try:
        r = subprocess.run(
            [str(tool), ident, "%.1f" % need_gb, "--mem-only", "--pid", str(os.getpid())],
            capture_output=True,
            text=True,
        )
    except OSError:
        return None
    d = r.stdout.strip()
    if r.returncode or not os.path.isdir(d):
        return None
    _MEM_LIVE.append(d)
    return d


def mem_drop(d):
    subprocess.run(
        [str(Path(__file__).resolve().parent / "scratch-dir"), "--rm", str(d)], capture_output=True
    )
    if str(d) in _MEM_LIVE:
        _MEM_LIVE.remove(str(d))


_MEM_LIVE = []
MEM_MIN_TREE = 100 * 10**6


def mem_tree(repo, ref):
    if re.match(r"(exampledb|examplelib)", repo_key(repo)):
        return None
    r = git(repo, "ls-tree", "-r", "-l", ref)
    size = 0
    for ln in r.stdout.splitlines() if r.returncode == 0 else ():
        meta, _, name = ln.partition("\t")
        if name == "build.zig" or name.startswith("apps/server/"):
            return None
        n = meta.split()[-1]
        size += int(n) if n.isdigit() else 0
    need = 1.3 * size / 2**30 + 3
    if target_in_tree(repo):
        return mem_dir("cardgate", need + (0 if far_repo(repo) else 4))
    return mem_dir("cardgate", need) if size >= MEM_MIN_TREE else None


def target_in_tree(repo):
    return repo_key(repo).startswith("sample-runtime")


_TARGETS = {}


def gate_target(wt, builds_here):
    tmp = str(wt.parent)
    if not builds_here:
        return tmp + "/target"
    if tmp not in _TARGETS:
        if tmp in _MEM_LIVE and target_in_tree(wt):
            _TARGETS[tmp] = str(wt) + "/target"
            return _TARGETS[tmp]
        d = mem_dir(
            "cardgate-target", 5 if repo_key(wt).startswith("examplelib") else 12
        )
        if not d and tmp in _MEM_LIVE:
            d = tempfile.mkdtemp(prefix="cardgate-target-", dir=scratch_root())
            atexit.register(shutil.rmtree, d, ignore_errors=True)
        _TARGETS[tmp] = d + "/target" if d else tmp + "/target"
    return _TARGETS[tmp]


SEED_ROOT = Path(os.environ.get("CARDGATE_SEED_ROOT") or "/dev/shm/mdaai-cardgate-seed")
SEED_MAX = int(os.environ.get("CARDGATE_SEED_MAX_MB") or 3000) * 10**6
_SEED_OF = {}


def seeds_on():
    if os.environ.get("CARDGATE_SEED", "1") == "0":
        return False
    return bool(os.environ.get("CARDGATE_SEED_ROOT") or not os.environ.get("CARDGATE_ROOT"))


def mem_short(need_gb=0.0):
    try:
        t = Path(os.environ.get("SCRATCH_DIR_MEMINFO") or "/proc/meminfo").read_text()
        kb = int(re.search(r"^MemAvailable:\s+(\d+)", t, re.M)[1])
    except (OSError, TypeError):
        return True
    return kb / 2**20 - need_gb < float(os.environ.get("SCRATCH_DIR_MIN_FREE_GB") or 25)


def seed_lock(key, mode):
    try:
        SEED_ROOT.mkdir(mode=0o700, exist_ok=True)
        st = os.lstat(SEED_ROOT)
        if SEED_ROOT.is_symlink() or st.st_uid != os.getuid() or st.st_mode & 0o022:
            return None
        f = open(SEED_ROOT / (key + ".lock"), "w")
    except OSError:
        return None
    try:
        fcntl.flock(f, mode)
        return f
    except OSError:
        f.close()
        return None


def seeds_drop():
    n = 0
    if not seeds_on() or not SEED_ROOT.is_dir():
        return 0
    for d in [p.parent for p in SEED_ROOT.glob("*/seed.json")]:
        lk = seed_lock(d.name, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if lk:
            with lk:
                shutil.rmtree(d, ignore_errors=True)
            n += 1
    return n


def seeds_tidy():
    if not seeds_on() or not SEED_ROOT.is_dir():
        return
    for d in SEED_ROOT.glob(".new-*"):
        if not os.path.isdir("/proc/" + d.name.rsplit("-", 1)[1]):
            shutil.rmtree(d, ignore_errors=True)
    if mem_short():
        seeds_drop()


def toolchain_id(wt, cargo):
    h = hashlib.sha256()
    rustc = os.path.join(os.path.dirname(cargo), "rustc")
    for cmd in ([rustc, "-vV"], ["cc", "--version"]):
        try:
            p = subprocess.run(cmd, cwd=str(wt), capture_output=True, text=True)
        except OSError:
            return None
        if p.returncode:
            return None
        h.update(p.stdout.encode() + b"\0")
    for c in (Path.home() / ".cargo/config.toml", wt / ".cargo/config.toml", wt / ".cargo/config"):
        t = c.read_bytes() if c.is_file() else b""
        if (
            b"replace-with" in t
        ):
            return None
        h.update(t + b"\0")
    for k in sorted(os.environ):
        if re.match(
            r"(RUST(C|FLAGS|DOCFLAGS)|CARGO_(BUILD|PROFILE|ENCODED|TARGET_)|CC$|CXX$|CFLAGS|CXXFLAGS)",
            k,
        ):
            h.update(("%s=%s\0" % (k, os.environ[k])).encode())
    return h.hexdigest()


def _seed_file(job):
    src, dst = job
    b = Path(src).read_bytes()
    if dst:
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        with open(dst, "wb") as f:
            f.write(b)
        shutil.copystat(src, dst)
    return hashlib.sha256(b).hexdigest()


def seed_take(wt, key, target, cargo, log):

    def note(text):
        with open(log, "a") as f:
            f.write("BUILD FOLDER %s\n" % text)

    if not seeds_on() or target in _SEED_OF or os.path.exists(target):
        return
    if os.stat(Path(target).parent).st_dev != os.stat(SEED_ROOT.parent).st_dev:
        return note("on the disk, full build")
    tid = toolchain_id(wt, cargo)
    if not tid:
        return note("full build: toolchain not known")
    _SEED_OF[target] = (key, tid)
    seeds_tidy()
    lk = seed_lock(key, fcntl.LOCK_SH)
    if not lk:
        return note("full build: no lock")
    d, why, t0 = SEED_ROOT / key, "no folder of a green run", time.monotonic()
    with lk:
        try:
            m = json.loads((d / "seed.json").read_text())
            if m["toolchain"] != tid:
                why = "the folder is of another toolchain"
            else:
                names = sorted(m["files"])
                jobs = [(str(d / "target" / n), os.path.join(target, n)) for n in names]
                with ThreadPoolExecutor(8) as ex:
                    if list(ex.map(_seed_file, jobs)) == [m["files"][n] for n in names]:
                        secs = time.monotonic() - t0
                        return note(
                            "from green run %s, %d files, %.1fs" % (m["run"], len(names), secs)
                        )
                why = "the folder is damaged"
        except FileNotFoundError:
            if (d / "seed.json").exists():
                why = "the folder is damaged"
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            why = "the folder is damaged"
    shutil.rmtree(target, ignore_errors=True)
    if d.exists():
        lk = seed_lock(key, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if lk:
            with lk:
                shutil.rmtree(d, ignore_errors=True)
    note("full build: " + why)


def tree_packages(wt, crates, cargo):
    names = set()
    for c in crates:
        p = subprocess.run(
            [
                cargo,
                "metadata",
                "--offline",
                "--format-version",
                "1",
                "--manifest-path",
                str(c / "Cargo.toml"),
            ],
            cwd=str(wt),
            capture_output=True,
            text=True,
        )
        if p.returncode:
            raise ValueError("cargo metadata rc=%s" % p.returncode)
        names |= {k["name"] for k in json.loads(p.stdout)["packages"] if k["source"] is None}
    for f in git(wt, "ls-files", "-z", "Cargo.toml", "*/Cargo.toml", check=True).stdout.split("\0"):
        if f:
            names |= set(
                re.findall(r"""^name\s*=\s*["']([^"']+)["']""", (wt / f).read_text(), re.M)
            )
    return names


def seed_store(wt, target, crates, cargo, log):
    key, tid = _SEED_OF.get(target, (None, None))
    root, new = Path(target), SEED_ROOT / (".new-%s-%d" % (key, os.getpid()))
    if not key or not crates or not root.is_dir() or mem_short():
        return
    try:
        names = tree_packages(wt, crates, cargo)
        flat = {n.replace("-", "_") for n in names}

        def of_tree(entry):
            n = re.sub(r"-[0-9a-f]{16}$", "", entry.split(".")[0]).replace("-", "_")
            return n in flat or n.removeprefix("lib") in flat

        keep = [d.parent for g in ("*/.cargo-*lock", "*/*/.cargo-*lock") for d in root.glob(g)]
        files = [f for f in (root / ".rustc_info.json", root / "CACHEDIR.TAG") if f.is_file()]
        for prof in set(keep):
            files += [f for f in prof.glob(".cargo-*lock")]
            for sub in ("deps", "build", ".fingerprint"):
                for e in (prof / sub).glob("*"):
                    if of_tree(e.name):
                        continue
                    if e.is_dir():
                        files += [f for f in e.rglob("*") if f.is_symlink() or not f.is_dir()]
                    elif e.suffix in (".rlib", ".rmeta", ".so", ".d"):
                        files.append(e)
        for f in files:
            if f.is_symlink() or not f.is_file():
                raise ValueError("not a plain file: %s" % f.relative_to(root))
        size = sum(f.stat().st_size for f in files)
        if size > SEED_MAX:
            raise ValueError("%d MB, limit %d MB" % (size // 10**6, SEED_MAX // 10**6))
        rel = [str(f.relative_to(root)) for f in files]
        lk = seed_lock(key, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if not lk:
            raise ValueError("another gate is using the kept one")
        with lk:
            shutil.rmtree(new, ignore_errors=True)
            for n in rel:
                (new / "target" / n).parent.mkdir(parents=True, exist_ok=True)
                os.rename(root / n, new / "target" / n)
            with ThreadPoolExecutor(8) as ex:
                shas = list(ex.map(_seed_file, [(str(new / "target" / n), None) for n in rel]))
            m = {
                "toolchain": tid,
                "run": str(wt.parent),
                "at": now(),
                "files": dict(zip(rel, shas)),
            }
            (new / "seed.json").write_text(json.dumps(m))
            shutil.rmtree(SEED_ROOT / key, ignore_errors=True)
            os.rename(new, SEED_ROOT / key)
        msg = "kept for the next run: %d files, %d MB" % (len(rel), size // 10**6)
    except Exception as e:
        shutil.rmtree(new, ignore_errors=True)
        msg = "not kept: %s" % str(e)[:300]
    with open(log, "a") as f:
        f.write("BUILD FOLDER %s\n" % msg)


DISK_WORDS = ("durab", "fsync", "crash", "power", "kill", "torn", "recover")
DISK_CRATES = ("company-examplelib-exampledb",)
_DATA = {}


def cargo_test(run, wt, key, c, log):
    m = (c / "Cargo.toml").read_text()
    d = None
    if (
        key.startswith("examplelib")
        and c.name not in DISK_CRATES
        and not re.search(r"harness\s*=\s*false", m)
    ):
        tmp = str(wt.parent)
        if tmp not in _DATA:
            _DATA[tmp] = mem_dir("cardgate-data", 2)
        d = _DATA[tmp]
    if not d:
        return run("", {})

    def count(out, what):
        return sum(int(x) for x in re.findall(r"^test result: .*?(\d+) %s" % what, out, re.M))

    rc, out = run(" -- " + " ".join("--skip " + w for w in DISK_WORDS), {"TMPDIR": d})
    if not rc:
        rc, out2 = run(" -- " + " ".join(DISK_WORDS), {})
        if rc:
            return rc, out2
        ran = sum(count(out2, w) for w in ("passed", "failed", "ignored", "measured"))
        if ran == count(out, "filtered out"):
            return 0, out + out2
    with open(log, "a") as f:
        f.write("TESTS IN MEMORY: no verdict (rc=%s), the whole run on the disk decides\n" % rc)
    return run("", {})


def mk_wt(repo, ref, deps):
    mem = mem_tree(repo, ref)
    tmp = Path(mem or tempfile.mkdtemp(prefix="cardgate-", dir=scratch_root()))
    if mem:
        (tmp / "tmp").mkdir()
    wt = tmp / "wt"
    _WT_LIVE[str(tmp)] = str(repo)
    git(repo, "worktree", "add", "--detach", "-f", str(wt), ref, check=True)
    src = Path(deps) if deps else None
    if not (src and src.is_dir() and has_deps(src)):
        src = main_checkout(repo) or src
    links = []
    if src and src.is_dir():
        link_node_modules(src, wt, links)
    return tmp, wt, src, links


_WT_LIVE = {}


def rm_wt(repo, tmp):
    try:
        git(repo, "worktree", "remove", "--force", str(Path(tmp) / "wt"))
    except Exception:
        pass
    if str(tmp) in _MEM_LIVE:
        mem_drop(tmp)
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        git(repo, "worktree", "prune")
    except Exception:
        pass
    _WT_LIVE.pop(str(tmp), None)


def _rm_all_wt():
    for tmp, repo in list(_WT_LIVE.items()):
        rm_wt(repo, tmp)
    for d in list(_MEM_LIVE):
        mem_drop(d)


atexit.register(_rm_all_wt)


_GOT_SIG = []


def _term(signum, _frame):
    _GOT_SIG.append(
        signum
    )
    raise SystemExit(128 + signum)


def install_signal_handlers():
    for sg in (signal.SIGTERM, signal.SIGHUP):
        signal.signal(sg, _term)


def diff_files(diff):
    fs = re.findall(r"^diff --git a/\S+ b/(\S+)$", Path(diff).read_text(errors="replace"), re.M)
    return list(dict.fromkeys(fs))


MOD = re.compile(
    r"^\s*(?:#\[[^\]]*\]\s*)*(?:pub(?:\([^)]*\))?\s+)?mod\s+([A-Za-z_][A-Za-z0-9_]*)\s*;", re.M
)


def own_or_diff(a, diff):
    f = getattr(a, "own_files", None)
    if not f or not Path(f).exists():
        return diff_files(diff)
    own = set(Path(f).read_text().split())
    return [x for x in diff_files(diff) if x in own]


def cargo_target_root(wt, p):
    d = p.parent
    while True:
        c = d / "Cargo.toml"
        if c.exists():
            rel = re.escape(p.relative_to(d).as_posix())
            return bool(
                re.search(r'(?m)^\s*path\s*=\s*"(?:\./)?%s"' % rel, c.read_text(errors="replace"))
            )
        if d == Path(wt) or d == d.parent:
            return False
        d = d.parent


def missing_mods(wt, files):
    bad = []
    for f in files:
        p = wt / f
        if not f.endswith(".rs") or not p.exists():
            continue
        txt = p.read_text(errors="replace")
        if "#[path" in txt:
            continue
        crate_root = (
            p.name in ("lib.rs", "main.rs", "mod.rs", "build.rs")
            or p.parent.name in ("tests", "examples", "benches")
            or (p.parent.name == "bin" and p.parent.parent.name == "src")
            or cargo_target_root(wt, p)
        )
        base = p.parent if crate_root else p.parent / p.stem
        for m in MOD.findall(txt):
            if not (base / (m + ".rs")).exists() and not (base / m / "mod.rs").exists():
                bad.append("%s: mod %s; has no %s.rs or %s/mod.rs" % (f, m, m, m))
    return bad


def nearest(wt, f, marker):
    p = (wt / f).parent
    while True:
        if (p / marker).exists():
            return p
        if p == wt or wt not in p.parents:
            return None
        p = p.parent


def pkg_test_cmd(d, tests):
    if os.environ.get("CARDGATE_VITEST_CMD"):
        return os.environ["CARDGATE_VITEST_CMD"] + " run " + " ".join(tests), "vitest"
    try:
        scripts = json.loads((d / "package.json").read_text()).get("scripts") or {}
    except (OSError, ValueError):
        scripts = {}
    t = (scripts.get("test") or "").strip()
    if t and "no test specified" not in t:
        vb = d / "node_modules/.bin/vitest"
        if re.search(r"\bvitest\b", t) and vb.exists():
            m = re.match(r"^vitest((?:\s+[^\s&|;<>`$]+)*)\s*$", t)
            extra = [x for x in (m.group(1).split() if m else []) if x not in ("run", "watch")]
            return "%s run --passWithNoTests %s %s" % (
                vb,
                " ".join(extra),
                " ".join(tests),
            ), "vitest"
        return "npm test --silent", "npm test (%s)" % t[:60]
    mk = d / "Makefile"
    if mk.exists() and re.search(r"(?m)^test\s*:", mk.read_text(errors="replace")):
        return "make test", "make test"
    return None, "no package scripts.test / Makefile test target"


def is_xfail(f, pats):

    def m(p):
        p = p.strip().rstrip("/")
        return bool(p) and (f == p or f.startswith(p + "/") or fnmatch.fnmatch(f, p))

    pats = list(pats or ())
    if any(m(p[1:]) for p in pats if p.startswith("!")):
        return False
    return any(m(p) for p in pats if not p.startswith("!"))


def run_xfail(d, wt, xt, log):

    def one(t):
        run, how = pkg_test_cmd(d, [t])
        if how != "vitest":
            return "EXPECT-FAIL %s: runner '%s' cannot run one test file (needs vitest)" % (t, how)
        rc, out = sh(run.replace(" --passWithNoTests", ""), d, log)
        if not rc:
            return "EXPECT-FAIL test passed (defect not proven): %s" % t
        if not re.search(r"Tests\s+\d+ failed", re.sub(r"\x1b\[[0-9;]*m", "", out)):
            return (
                "EXPECT-FAIL test did not run (load error or excluded, no failed assertion): %s" % t
            )
        return None

    with ThreadPoolExecutor(4) as ex:
        bad = [b for b in ex.map(one, xt) if b]
    return "; ".join(bad)[:400] if bad else None


def own_check_script(d):
    try:
        if not json.load(open(d / "package.json")).get("scripts", {}).get("check"):
            return None
    except Exception:
        return None
    ws = d / "pnpm-workspace.yaml"
    if ws.exists() and re.search(r"^packages\s*:", ws.read_text(), re.M):
        return None
    return os.environ.get("CARDGATE_BUN", os.path.expanduser("~/.bun/bin/bun")) + " run check"


FANOUT_RE = re.compile(
    r"\bturbo(repo)?\b|\bnx\s+(run-many|affected)\b|\blerna\s+run\b|\bpnpm\b.*(\s-r\b|--recursive|--filter)"
    r"|(--workspaces\b|\s-ws\b|--workspace\b)"
)
DELEGATE_RE = re.compile(r"^(npm|pnpm|yarn|bun)\s+(run\s+)?test\s*$")


def root_fanout(d, wt):
    if d != wt:
        return None
    try:
        pj = json.loads((d / "package.json").read_text())
    except (OSError, ValueError):
        return None
    t = ((pj.get("scripts") or {}).get("test") or "").strip()
    if not t:
        return None
    ws = bool(pj.get("workspaces")) or (d / "pnpm-workspace.yaml").exists()
    if FANOUT_RE.search(t) or (ws and DELEGATE_RE.match(t)):
        return t
    return None


BRIEF_BAD_RE = re.compile(
    r"\b(Mac|xcodebuild|ssh|gradle\w*|adb|simulator|emulators?|AVDs?|connected\w*Test)\b|\bon[- ]device\b",
    re.I,
)
PLACEHOLDER_RE = re.compile(r"<[A-Za-z][^<>]*>")


def _is_placeholder_cmd(cmd):
    unquoted = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "", cmd or "")
    return bool(PLACEHOLDER_RE.search(unquoted)) or any(
        t in ("...", "\u2026") for t in unquoted.split()
    )


def _exe_ok(cmd):
    c = re.sub(r"^\s*cd\s+\S+\s*&&\s*", "", cmd)
    toks = c.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks.pop(0)
    if not toks:
        return False
    if "/" in toks[0]:
        return True
    path = (
        os.environ.get("PATH", "")
        + ":"
        + os.path.expanduser("~/.bun/bin")
        + ":"
        + os.path.expanduser("~/.cargo/bin")
    )
    if toks[0] == "htim" or toks[:2] == ["npx", "holy-time-is-money"]:
        return True
    path += ":" + os.path.dirname(
        os.path.abspath(__file__)
    )
    return shutil.which(toks[0], path=path) is not None


_SHELL_BUILTINS = ("test", "[", "true", "false", "cd", "echo", "exit")


def _semi_is_list(tok):
    if not tok or "`" in tok:
        return False
    return tok in _SHELL_BUILTINS or tok[0] in "$!" or _exe_ok(tok)


def has_shell_list(cmd):
    if " || " in cmd:
        return True
    return any(_semi_is_list(cmd[m.end() :].split(" ", 1)[0]) for m in re.finditer(r" ; ", cmd))


def _in_quotes(s, pos):
    q = None
    for c in s[:pos]:
        if q is None and c in "'\"`":
            q = c
        elif q == c:
            q = None
    return q is not None


def _cut_test_body(body):
    for m in re.finditer(r"(?<!&&)(?<!\|\|) \(| ; | \u2014 | -- | -> | => ", body):
        if m.group() in (" -> ", " => ") and _in_quotes(body, m.start()):
            continue
        if m.group() == " ; " and _semi_is_list(body[m.end() :].split(" ", 1)[0]):
            continue
        if m.group() == " -- ":
            tok = body[m.end() :].split(" ", 1)[0]
            if tok and (tok[0] in "-./$'\"<" or any(c in tok for c in "/.=") or _exe_ok(tok)):
                continue
        return body[: m.start()]
    return body


_HTIM_NAMES = ("htim", "wait-active", "holy-time-is-money")


def _htim_no_cmd(cmd):
    c = re.sub(r"^\s*cd\s+\S+\s*&&\s*", "", cmd or "")
    toks = c.split()
    while toks and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", toks[0]):
        toks.pop(0)
    if toks[:2] == ["npx", "holy-time-is-money"]:
        toks = toks[2:]
    if not toks or os.path.basename(toks[0]) not in _HTIM_NAMES:
        return False
    if os.path.basename(toks[0]) == "htim" and (len(toks) < 2 or toks[1] != "wait-active"):
        return False
    rest = toks[1:]
    return "--" not in rest or not rest[rest.index("--") + 1 :]


TEST_LINE_RE = re.compile(r"^TEST\s*(\([^)]*\))?\s*:")


def test_lines(lines):
    return [(i + 1, l) for i, l in enumerate(lines) if TEST_LINE_RE.match(l)]


def test_line_body(lines):
    line = next((l for l in lines if l.startswith("TEST:")), None)
    if line is None:
        line = next((l for l in lines if re.match(r"^TEST\s*\([^)]*\)\s*:", l)), None)
    if line is None:
        return None
    return re.sub(r"^TEST\s*(\([^)]*\))?\s*:\s*", "", line)


def pick_test_cmd(body):
    whole = body.strip().rstrip(".").strip()
    m = re.fullmatch(r"`([^`]+)`", whole)
    if m:
        return m.group(1).strip(), "block"
    vis = _cut_test_body(body).strip().rstrip(".").strip()
    if vis and "`" not in vis and re.match(r"(for|while|until|if|case)\s", vis):
        return "bash -c " + shlex.quote(vis), "visible"
    if vis and "`" not in vis and _exe_ok(vis) and not re.match(r"make\s+sure\b", vis):
        return vis, "visible"
    spans = [s.strip() for s in re.findall(r"`([^`]+)`", body)]
    if spans:
        return next((s for s in spans if not _is_placeholder_cmd(s)), spans[0]), "span"
    return vis, "visible"


def brief_test_cmd(brief_path):
    try:
        lines = Path(brief_path).read_text(errors="replace").splitlines()
    except OSError:
        return None
    if (
        len(test_lines(lines)) > 1
    ):
        return None
    body = test_line_body(lines)
    if body is None or BRIEF_BAD_RE.search(body):
        return None
    cmd, _how = pick_test_cmd(body)
    cmd = cmd.strip()
    if _is_placeholder_cmd(cmd):
        return None
    if not cmd or re.match(r"make\s+sure\b", cmd) or not _exe_ok(cmd) or _htim_no_cmd(cmd):
        return None
    return cmd


def _sccache_ensure_path():
    for p in (
        os.path.join(os.path.dirname(os.path.realpath(__file__)), "sccache-ensure.sh"),
        "/opt/mdaai/hq/bin/main-ops/sccache-ensure.sh",
    ):
        if os.path.exists(p):
            return p
    return None


def _sccache_env(shim_dir, base_env=None):
    out = dict(base_env or {})
    se = _sccache_ensure_path()
    if not se:
        return out
    if shim_dir:
        if not os.path.exists(os.path.join(shim_dir, "sccache")):
            subprocess.run([se, "--shim-dir", shim_dir], timeout=10, check=False)
        cur_path = out.get("PATH") or os.environ.get("PATH", "")
        if shim_dir not in cur_path.split(":"):
            out["PATH"] = shim_dir + (":" + cur_path if cur_path else "")
    rw = out["RUSTC_WRAPPER"] if "RUSTC_WRAPPER" in out else os.environ.get("RUSTC_WRAPPER")
    if rw != "":
        if rw and os.path.basename(rw) == "sccache" and os.path.sep in rw:
            out.setdefault("SCCACHE_BIN", rw)
        if rw is None or os.path.basename(rw) == "sccache":
            out["RUSTC_WRAPPER"] = se
    return out


PLACE_INFRA_RC = (
    64,
    65,
    69,
    73,
    74,
    75,
    124,
    137,
    143,
    255,
)


def place_cmd(wt, crate, sub):
    pr = Path(__file__).resolve().parent / "place-run"
    real = os.path.realpath(str(wt))
    if (
        os.environ.get("CARDGATE_PLACE", "1") == "0"
        or "apps/server" not in str(crate)
        or not re.fullmatch(r"/opt/mdaai/work/worktrees/[A-Za-z0-9._-]+", real)
        or os.environ.get("PLACE_FAKE_HOSTNAME", os.uname().nodename)
        != os.environ.get("PLACE_MAIN_HOST", "host-main")
        or not pr.exists()
    ):
        return ""
    rel = os.path.relpath(os.path.join(real, str(crate)), os.path.join(real, "apps/server"))
    return "%s --wt %s -- cargo %s --locked --manifest-path %s/Cargo.toml" % (pr, real, sub, rel)


EXAMPLELIB_SUITE_SKIPS = ("slow_recovery_test",)


def examplelib_place_of(wt):
    try:
        import examplelib_land

        r = git(wt, "rev-parse", "--path-format=absolute", "--git-common-dir")
        if r.returncode or not r.stdout.strip():
            return None
        common = Path(r.stdout.strip()).resolve()
        cfg = Path(os.environ.get("EXAMPLELIB_PLACES") or examplelib_land.CONFIG).resolve()
        for name, entry in json.loads(cfg.read_text()).items():
            place = examplelib_land.place_for(cfg.parent.parent / entry["workdir"])
            if place and common in (
                Path(place["mirror"]),
                Path(place["mirror"]) / ".git",
                Path(place["workdir"]) / ".git",
            ):
                return place
    except Exception:
        pass
    return None


def suite_covers(wt, crate):
    import tomllib

    if any(
        git(wt, "grep", "-q", "--cached", "-F", "fn %s(" % t, "--", str(crate)).returncode != 1
        for t in EXAMPLELIB_SUITE_SKIPS
    ):
        return False
    rel = crate.relative_to(wt)
    if rel == Path("."):
        return True
    ws = tomllib.loads((wt / "Cargo.toml").read_text()).get("workspace") or {}
    if any(rel.is_relative_to(x) for x in ws.get("exclude", [])):
        return False
    return any(len(Path(m).parts) == len(rel.parts) and rel.match(m) for m in ws.get("members", []))


def examplelib_suite_reuse(wt, crates, log):
    if not crates or not examplelib_place_of(wt):
        return set(), None
    tool = os.environ.get("CARDGATE_EXAMPLELIB_PREVERIFY") or str(
        Path(os.path.realpath(__file__)).parent / "examplelib-preverify"
    )

    def note(text):
        with open(log, "a") as lf:
            lf.write(text + "\n")

    def ask(op, tree):
        p = subprocess.run(
            [tool, op, str(tree)], stdin=subprocess.DEVNULL, capture_output=True, text=True
        )
        return p.returncode, p.stdout

    tree = wt.parent / "preverify-tree"
    try:
        covered = {c for c in crates if suite_covers(wt, c)}
        if not covered:
            note("CRATES BUILD: the suite does not test all of the changed crates' tests")
            return set(), None
        tree.mkdir()
        git(wt, "checkout-index", "-q", "-a", "--prefix=%s/" % tree, check=True)
        rc, out = ask("check", tree)
        while rc == 75:
            note("CRATES WAIT %s" % out.strip())
            wrc, _ = ask("wait", tree)
            rc, out = ask("check", tree)
            if rc == 75 and wrc not in (0, 1, 3):
                time.sleep(5)
        m = re.search(r"^PREVERIFY (GREEN|RED) key=(\S+)(?: log=(\S+))?$", out, re.M)
        if rc == 1 and m and m[1] == "RED":
            return set(), "Examplelib suite is RED on this content key=%s suite-log=%s" % (m[2], m[3])
        if rc == 0 and m and m[1] == "GREEN":
            ledger = Path(
                os.environ.get("ACCEPTOR_LEDGER")
                or Path(tool).resolve().parents[2] / "state/examplelib-land/suite-green.tsv"
            )
            rows = [l.split("\t") for l in ledger.read_text().splitlines()]
            runs = [r[2] for r in rows if len(r) == 4 and r[0] == m[2] and r[2]]
            if runs:
                note("CRATES REUSED %s %s" % (m[2], runs[-1]))
                return covered, None
        note("CRATES BUILD: no usable suite verdict (examplelib-preverify rc=%s)" % rc)
    except (Exception, SystemExit) as e:
        note("CRATES BUILD: examplelib-preverify not usable: %s" % str(e)[:300])
    finally:
        shutil.rmtree(tree, ignore_errors=True)
    return set(), None


FAR = {
    "exampledb": ("exampledb", ("host-b",), 4, False),
    "samplert": ("sample-runtime", (), 12, True),
}
FAR_SSH = (
    "ssh -o BatchMode=yes -o ConnectTimeout=10 -o ServerAliveInterval=20 -o ServerAliveCountMax=6 "
    "-o ControlMaster=no -o ControlPath=none"
)
FAR_SOFT = 3600
FAR_SCRIPT = r"""
umask 022
[ -d "$D/tree" ] || { echo "FAR the sent tree is not there"; exit 74; }
find "$R/runs" -mindepth 1 -maxdepth 1 -mmin +1440 -exec rm -rf {} + 2>/dev/null # left by a lost connection
S=
for n in 1 2; do
  mkdir -p "$R/slot$n/tree" "$R/slot$n/target" && exec 9>"$R/slot$n/lock" || exit 74
  if flock -n 9; then S=$R/slot$n; break; fi
done
[ -n "$S" ] || { echo "FAR both folders are in use: waits"; S=$R/slot1; exec 9>"$S/lock"; flock 9 || exit 74; }
[ "$(du -sm "$S/target" | cut -f1)" -lt 9000 ] || rm -rf "${S:?}/target"
# by content, without file times: a changed file gets the time of now (cargo sees it), an unchanged one keeps its own
rsync -rlpD --checksum --delete "$D/tree/" "$S/tree/" || { echo "FAR copy failed"; exit 74; }
for p in "${PINS[@]}"; do
  mkdir -p "$S/tree/$(dirname "${p%%=*}")" && ln -sfn "$R/pins/${p#*=}" "$S/tree/${p%%=*}" || exit 74
done
tree_id() { # git's own id of the files that were sent, as they lie there now
  local g
  g=$(mktemp -d "$D/id.XXXXXX") && git init -q --bare "$g/store" && (
    cd "$S/tree" && export GIT_DIR=$g/store GIT_WORK_TREE=$S/tree GIT_INDEX_FILE=$g/index GIT_LITERAL_PATHSPECS=1 &&
      git add -f --pathspec-from-file="$D/files" --pathspec-file-nul && git write-tree) 2>&1 | tail -n 1
}
a=$(tree_id)
[ "$a" = "$TREE" ] || { echo "FAR another tree arrived: $a, sent $TREE"; exit 74; }
if [ "$SHORT_TMP" = 1 ]; then T=$(mktemp -d /tmp/gate.XXXXXX); else mkdir -p "$S/tmp" && T=$(mktemp -d "$S/tmp/XXXXXX"); fi || exit 74
trap 'chmod -R u+w "$T" 2>/dev/null; rm -rf "${T:?}"' EXIT
path=$R/bin:$HOME/opt/zsh/usr/bin:$HOME/opt/zig:/usr/local/bin:/usr/bin:/bin
if [ -n "$RUST" ]; then
  tc=$HOME/.rustup/toolchains/$RUST
  [ -x "$tc/bin/cargo" ] || tc=$R/rust/$RUST
  [ "$("$tc/bin/rustc" -vV)" = "$RUSTC" ] || { echo "FAR another compiler than $RUST of the main server"; exit 74; }
  path=$tc/bin:$path
fi
box=(env -i HOME="$HOME" USER="$(id -un)" PATH="$path" LC_ALL=C.UTF-8 TMPDIR="$T" CARGO_HOME="$R/cargo" CARGO_TARGET_DIR="$S/target"
  CARGO_BUILD_JOBS="$WIDE" RUST_TEST_THREADS="$WIDE" CARGO_INCREMENTAL=0 RUSTC_WRAPPER= TLA2TOOLS="$HOME/mdaai-formal/tla2tools.jar"
  TLA_TOOLS="$HOME/mdaai-formal/tla2tools.jar" ZIG_GLOBAL_CACHE_DIR="$R/zig" ZIG_LOCAL_CACHE_DIR="$D/zig")
# the steps are offline; the packages the lock file names are fetched before them
for m in "${MANIFESTS[@]}"; do
  (cd "$S/tree" && exec "${box[@]}" cargo fetch --locked --manifest-path "$m") 9>&- </dev/null || { echo "FAR no packages for $m"; exit 74; }
done
rc=0 n=0
for s in "${STEPS[@]}"; do
  t=$SECONDS
  echo "FAR-STEP $n"
  (cd "$S/tree" && exec "${box[@]}" CARGO_NET_OFFLINE=true nice -n 10 bash -c "umask 022; ${s//@TREE@/$S/tree}") </dev/null 9>&- 2>&1
  rc=$?
  echo "FAR-STEP-END $n rc=$rc took=$((SECONDS - t))s"
  [ $rc = 0 ] || break
  n=$((n + 1))
done
free=$(df -Pm "$S" | awk 'NR == 2 { print $4 }')
[ "${free:-0}" -ge 1024 ] || { echo "FAR disk full, the result is not trusted"; exit 74; }
echo
echo "FAR-END $ID rc=$rc steps=$n tree=$(tree_id)"
exit $rc
"""


def far_repo(repo):
    if os.environ.get("CARDGATE_PLACE", "1") == "0" or os.environ.get(
        "PLACE_FAKE_HOSTNAME", os.uname().nodename
    ) != os.environ.get("PLACE_MAIN_HOST", "host-main"):
        return ""
    r = git(repo, "rev-parse", "--path-format=absolute", "--git-common-dir")
    home = os.path.realpath(r.stdout.strip() or "/")
    test = os.environ.get("CARDGATE_FAR_ROOT")
    if not home.startswith((test + "/",) if test else ("/opt/mdaai/data/", "/opt/mdaai/work/")):
        return ""
    if not test and home.startswith("/opt/mdaai/work/tmp/"):
        return ""
    key = repo_key(repo)
    return next((n for n, f in FAR.items() if key.startswith(f[0])), "")


def place_mod():
    import importlib.util
    from importlib.machinery import SourceFileLoader

    ld = SourceFileLoader("place_run", str(Path(os.path.realpath(__file__)).parent / "place-run"))
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("place_run", ld))
    old, sys.dont_write_bytecode = sys.dont_write_bytecode, True
    try:
        ld.exec_module(m)
    finally:
        sys.dont_write_bytecode = old
    return m


class NoVerdict(Exception):
    pass


def far_host(order, note):
    pr, t0, said = place_mod(), time.monotonic(), False
    while True:
        ok, notes = pr.usable((), True)
        if ok:
            names = [h for _, h in sorted(ok)]
            host = next((h for h in order if h in names), names[0])
            return host, dict(pr.limits()[1])[host]
        why = "; ".join(notes) or "no HOST line"
        if all(n.endswith("not reachable") for n in notes):
            raise NoVerdict("no build machine: " + why)
        if time.monotonic() - t0 >= float(os.environ.get("CARDGATE_FAR_WAIT", "3600")):
            raise NoVerdict("no room in time on a build machine: " + why)
        if not said:
            note("FAR waits for room: " + why)
        said = True
        time.sleep(float(os.environ.get("CARDGATE_FAR_POLL", "20")))


def far_run(wt, name, steps, log, manifests=()):
    _, order, threads, short_tmp = FAR[name]
    here = Path(os.path.realpath(__file__)).parent
    uid = "GATE-%s-%d-%s" % (name, os.getpid(), os.urandom(4).hex())
    box = Path(tempfile.mkdtemp(prefix="far-", dir=wt.parent))
    pid = box / "pid"
    q, host, far, holder, t0 = shlex.quote, None, None, None, time.monotonic()
    longest = os.environ.get("CARDGATE_FAR_WAIT", "3600")

    def note(text):
        with open(log, "a") as lf:
            lf.write(text + "\n")

    def tree_here():
        if git(wt, "diff", "--quiet").returncode:
            raise NoVerdict("the gate tree was changed by a check: no tree id")
        t = git(wt, "write-tree").stdout.strip()
        if not re.fullmatch(r"[0-9a-f]{40,64}", t):
            raise NoVerdict("no tree id")
        return t

    def must(cmd, what, **soft):
        rc, out = sh(cmd, wt, log, **soft)
        if rc:
            raise NoVerdict("%s (%s) rc=%s: %s" % (what, host, rc, out.strip()[-200:]))
        return out

    try:
        tree = tree_here()
        files = subprocess.run(
            ["git", "-C", str(wt), "ls-files", "-z"], capture_output=True, check=True
        ).stdout
        (box / "files").write_bytes(files)
        rust = rustc = ""
        if manifests or any(re.search(r"\b(cargo|rustc)\b", s) for s in steps):
            up = os.environ.get("CARDGATE_RUSTUP") or os.path.expanduser("~/.cargo/bin/rustup")
            p = subprocess.run([up, "which", "rustc"], cwd=wt, capture_output=True, text=True)
            tc = Path(p.stdout.strip()).parent.parent
            if p.returncode or not (tc / "bin/cargo").exists():
                raise NoVerdict("no Rust toolchain for this tree here: " + p.stderr.strip()[-200:])
            rust = tc.name
            rustc = subprocess.run(
                [str(tc / "bin/rustc"), "-vV"], capture_output=True, text=True
            ).stdout.strip()
        host, root = far_host(order, note)
        root = "%s/_gate/%s" % (root, name)
        holder = subprocess.Popen(["sleep", "14400"], stdin=subprocess.DEVNULL)
        door = os.environ.get("CARDGATE_FAR_DOOR") or str(here / "fair-yield")
        out = must(
            "env -u FAIR_GRANT %s ask %s %s --class cargo --threads %d --pid %d --wait %s -- true"
            % (q(door), host, uid, threads, holder.pid, longest),
            "no threads",
            timeout=float(longest) + 600,
        )
        m = re.search(r"^yes ([1-9]\d*)\b", out, re.M)
        if not m:
            raise NoVerdict("no threads on %s: %s" % (host, out.strip()[-200:]))
        far = root + "/runs/" + uid
        rsync = "rsync -a -e %s" % q(FAR_SSH)
        dirs = " ".join("%s/%s" % (root, d) for d in ("bin", "rust", "pins", "cargo", "zig"))
        listed = q(str(box / "files"))
        send = [
            "%s %s %s" % (FAR_SSH, host, q("mkdir -p %s %s/tree" % (dirs, far))),
            "%s --from0 --files-from=%s ./ %s:%s/tree/" % (rsync, listed, host, far),
            "%s %s %s:%s/" % (rsync, listed, host, far),
        ]
        just = shutil.which("just")
        if just:
            send.append("%s -L %s %s:%s/bin/just" % (rsync, q(just), host, root))
        pins = []
        for row in link_rows(repo_key(wt)):
            p = wt / row[1]
            if p.is_symlink():
                src = Path(os.path.realpath(p))
                pins.append("%s=%s" % (row[1], src.name))
                send.append(
                    "%s --delete %s/ %s:%s/pins/%s/" % (rsync, q(str(src)), host, root, src.name)
                )
        if rust:
            kept = "%s/rust/%s" % (root, rust)
            has = "[ -x $HOME/.rustup/toolchains/%s/bin/cargo ] || [ -e %s/.ok ]" % (rust, kept)
            send.append(
                "{ %s %s %s || { %s --exclude=share %s/ %s:%s/ && %s %s touch %s/.ok; }; }"
                % (FAR_SSH, host, q(has), rsync, q(str(tc)), host, kept, FAR_SSH, host, kept)
            )
        must(" && ".join(send), "copy failed")
        head = {
            "R": root,
            "D": far,
            "ID": uid,
            "TREE": tree,
            "RUST": rust,
            "RUSTC": rustc,
            "WIDE": m[1],
            "SHORT_TMP": "%d" % short_tmp,
        }
        text = "".join("%s=%s\n" % (k, q(v)) for k, v in head.items())
        for k, v in (("PINS", pins), ("MANIFESTS", manifests), ("STEPS", steps)):
            text += "%s=(%s)\n" % (k, " ".join(q(str(x)) for x in v))
        script = box / "run.sh"
        script.write_text(text + FAR_SCRIPT)
        note("FAR runs on %s, %s threads, not on the main server: %s" % (host, m[1], steps))
        if host == "host-c":
            line = "%s host-c --script %s %s --" % (q(str(here / "place-run")), q(str(script)), uid)
        else:
            scope = (
                "export XDG_RUNTIME_DIR=/run/user/$(id -u); exec systemd-run --user --scope -q "
                "--unit=%s -p MemoryMax=%s bash -s 2>&1"
                % (uid, os.environ.get("CARDGATE_FAR_MEM", "14G"))
            )
            line = "%s %s %s <%s" % (FAR_SSH, host, q(scope), q(str(script)))
        t1 = time.monotonic()
        rc, out = sh("echo $$ >%s; exec %s" % (q(str(pid)), line), wt, log, timeout=FAR_SOFT)
        pid.unlink(missing_ok=True)
        ends = re.findall(
            r"^FAR-END %s rc=(\d+) steps=(\d+) tree=(\S*)$" % re.escape(uid), out, re.M
        )
        if len(ends) != 1 or int(ends[0][0]) != rc:
            said = [x for x in out.splitlines() if x.startswith(("FAR ", "place-run: WHY"))]
            raise NoVerdict(
                "no clear answer from %s, rc=%s: %s"
                % (host, rc, (said or ["connection lost"])[-1][:200])
            )
        if ends[0][2] != tree or tree_here() != tree:
            raise NoVerdict(
                "the tree changed during the run on %s: %s, sent %s" % (host, ends[0][2], tree)
            )
        done = int(ends[0][1])
        if (rc == 0) != (done == len(steps)):
            raise NoVerdict("%s ran %d of %d steps, rc=%s" % (host, done, len(steps), rc))
        note(
            "FAR %s rc=%s tree=%s run %.0fs, with waiting and copying %.0fs"
            % (host, rc, tree, time.monotonic() - t1, time.monotonic() - t0)
        )
        return rc, done, out, host
    except (OSError, subprocess.SubprocessError, ValueError) as e:
        raise NoVerdict("%s: %s" % (type(e).__name__, str(e)[:200])) from e
    finally:
        if pid.exists():
            try:
                os.killpg(int(pid.read_text()), signal.SIGTERM)
            except (OSError, ValueError):
                pass
        if far:
            stop = "chmod -R u+w %s 2>/dev/null; rm -rf %s" % (far, far)
            if host != "host-c":
                stop = (
                    "export XDG_RUNTIME_DIR=/run/user/$(id -u); systemctl --user stop %s.scope 2>/dev/null; "
                    % uid
                ) + stop
            subprocess.run(
                [*FAR_SSH.split(), host, stop], stdin=subprocess.DEVNULL, capture_output=True
            )
        if holder:
            holder.kill()
            holder.wait()
        shutil.rmtree(box, ignore_errors=True)


def far_crates(wt, name, crates, log):
    toml = [str(c.relative_to(wt) / "Cargo.toml") for c in sorted(crates)]
    todo = [(sub, t) for t in toml for sub in ("check --tests", "test")]
    steps = ["cargo %s --offline --manifest-path %s" % (s, shlex.quote(t)) for s, t in todo]
    try:
        rc, done, out, host = far_run(wt, name, steps, log, toml)
    except NoVerdict as e:
        return SetupMissing("%s is not built on the main server: %s" % (name, e))
    if not rc:
        return None
    errs = [
        l for l in out.splitlines() if l.startswith("error") or "FAILED" in l or "panicked" in l
    ]
    sub, t = todo[done]
    return "cargo %s %s on %s rc=%s: %s" % (
        sub,
        os.path.dirname(t) or ".",
        host,
        rc,
        " | ".join(errs[:4])[:400],
    )


CMD_STATE = re.compile(r"(cd|export|set|unset|umask|source|\.)\s|\w+=\S*$")


def cmd_parts(cmd):
    parts, cur, quote, i = [], "", "", 0
    while i < len(cmd):
        c = cmd[i]
        if c == "\\" and quote != "'":
            cur, i = cur + cmd[i : i + 2], i + 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif cmd.startswith("&&", i):
            parts, cur, i = [*parts, cur], "", i + 2
            continue
        elif c in ";|&(){}`#\n":
            return [cmd]
        cur, i = cur + c, i + 1
    parts = [p.strip() for p in [*parts, cur]]
    if quote or not all(parts) or CMD_STATE.match(parts[-1]):
        return [cmd]
    pre, out = "", []
    for p in parts:
        if re.match(r"(if|for|while|until|case|function|!|\[\[)(\s|$)", p):
            return [cmd]
        if CMD_STATE.match(p):
            pre += p + " && "
        else:
            out.append(pre + p)
    return out


NO_BUILD = r"""#!/bin/bash
n=${0##*/} a=$1
[ "$n" != cargo ] || [[ $a != +* ]] || a=$2
case "$n $a" in
"cargo fmt" | "cargo metadata" | "cargo tree" | "cargo pkgid" | "cargo locate-project" | "cargo read-manifest") ok=1 ;;
"zig version" | "zig fmt" | "zig env" | "rustc --print"* | *" --version" | *" -V" | *" -vV" | *" -dumpmachine") ok=1 ;;
*) ok= ;;
esac
d=$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")
if [ -n "$ok" ]; then
  export PATH=${PATH//"$d:"/}
  exec "$n" "$@"
fi
echo "$n $*" >>"$d/started"
echo "$n: nothing is compiled on the main server" >&2
exit 97
"""


def far_cmd(wt, name, cmd, log, env):
    nb = wt.parent / "no-build"
    nb.mkdir(exist_ok=True)
    for n in ("cargo", "rustc", "zig", "cc", "gcc", "g++", "c++", "clang", "clang++"):
        (nb / n).write_text(NO_BUILD)
        (nb / n).chmod(0o755)
    env = dict(env, PATH="%s:%s" % (nb, env.get("PATH") or os.environ.get("PATH", "")))
    if os.environ.get("EXAMPLEDB_ZIG"):
        env["EXAMPLEDB_ZIG"] = str(nb / "zig")
    mark, sent, text = nb / "started", [], ""
    lock = ["Cargo.toml"] if (wt / "Cargo.toml").exists() and (wt / "Cargo.lock").exists() else []
    for part in cmd_parts(cmd):
        mark.unlink(missing_ok=True)
        rc, out = sh(part, wt, log, env)
        host = ""
        if mark.exists() or (rc and sent):
            sent.append(part.replace(str(wt), "@TREE@"))
            rc, _, out, host = far_run(wt, name, sent, log, lock)
        text += out
        if rc:
            return rc, text, host
    return 0, text, ""


def own_checks(wt, files, log, key, cmd=None, xfail=None, skip_cmd=False, stat=None):
    files = [f for f in files if (wt / f).exists()]
    bad = missing_mods(wt, files)
    if bad:
        return "missing mod file: " + "; ".join(bad)[:400]
    _home_cargo = os.path.expanduser("~/.cargo/bin/cargo")
    cargo = os.environ.get("CARDGATE_CARGO") or (
        _home_cargo if os.path.exists(_home_cargo) else "cargo"
    )
    crates = {nearest(wt, f, "Cargo.toml") for f in files if f.endswith(".rs")} - {None}
    tested, red = examplelib_suite_reuse(wt, crates, log)
    if red:
        return red
    crates -= tested
    far = far_repo(wt)
    if far and crates:
        bad = far_crates(wt, far, crates, log)
        if bad:
            return bad
        crates = set()
    tgt = os.environ.get("CARGO_TARGET_DIR")
    if not tgt and not far:
        tgt = gate_target(wt, any(not place_cmd(wt, c, "test") for c in crates))
        old = os.environ.get("CARDGATE_CTARGET", "/opt/mdaai/work/nightlane/ctarget-") + key
        if tgt == str(wt.parent) + "/target" and os.path.isdir(
            old
        ):
            tgt = old
    cmd_env = {}
    cmd_cargo = bool(cmd and not skip_cmd and not far and re.search(r"\bcargo\b", cmd))
    gated = not far and tgt == _TARGETS.get(str(wt.parent))
    if cmd_cargo and key.startswith("examplelib") and not os.environ.get("CARGO_TARGET_DIR"):
        t = gate_target(wt, True)
        gated = t != str(wt.parent) + "/target"
        tgt = t if gated else tgt
        cmd_env["CARGO_TARGET_DIR"] = tgt
    elif cmd_cargo and str(wt.parent) in _MEM_LIVE and target_in_tree(wt):
        tgt, gated = gate_target(wt, True), True
    if gated and (crates or cmd_cargo):
        seed_take(wt, key, tgt, cargo, log)
    if (
        cmd
        and not skip_cmd
        and not far
        and (wt / "build.zig").is_file()
        and "ZIG_LOCAL_CACHE_DIR" not in os.environ
    ):
        zc = mem_dir("cardgate-zig", 8)
        if zc:
            cmd_env["ZIG_LOCAL_CACHE_DIR"] = zc
    se = _sccache_ensure_path()
    shim_dir = str(wt.parent / ".sccache-shim")
    if crates and se:
        sh(se, wt, log)
    for c in sorted(crates):
        env = _sccache_env(shim_dir, {"CARGO_TARGET_DIR": tgt, "CARGO_NET_OFFLINE": "true"})
        subs = ("check --tests", "test")
        if "apps/server" in str(c):
            env["SQLX_OFFLINE"] = "true"
            subs = ("check --tests", "test --no-run")
        for sub in subs:
            rc, pl = None, place_cmd(wt, c, sub)
            if (
                pl
            ):
                rc, out = sh(pl, wt, log, env)
                if rc in PLACE_INFRA_RC:
                    rc = None
            if rc is None:

                def run(args, more, sub=sub, c=c, env=env):
                    line = "%s %s --offline --manifest-path %s/Cargo.toml%s" % (cargo, sub, c, args)
                    return sh(line, wt, log, dict(env, **more))

                rc, out = cargo_test(run, wt, key, c, log) if sub == "test" else run("", {})
            if rc:
                errs = [
                    l
                    for l in out.splitlines()
                    if l.startswith("error") or "FAILED" in l or "panicked" in l
                ]
                return "cargo %s %s rc=%s: %s" % (
                    sub,
                    c.relative_to(wt),
                    rc,
                    " | ".join(errs[:4])[:400],
                )
    pk = {}
    for f in files:
        if re.search(r"\.(m|c)?tsx?$", f) and "apps/admin/api" not in f:
            d = nearest(wt, f, "package.json")
            if d:
                pk.setdefault(d, []).append(f)
    for d, fs in sorted(pk.items()):

        def tool(name, env_name):
            if os.environ.get(env_name):
                return os.environ[env_name]
            b = d / "node_modules/.bin" / name
            if b.exists():
                return str(b)
            return None

        own = own_check_script(d)
        if own:
            rc, out = sh(
                own,
                d,
                log,
                {"PATH": os.path.expanduser("~/.bun/bin") + ":" + os.environ.get("PATH", "")},
            )
            if rc:
                return "bun run check %s rc=%s: %s" % (
                    d.relative_to(wt),
                    rc,
                    " | ".join(out.splitlines()[-4:])[:400],
                )
        elif (d / "tsconfig.json").exists() and tool("tsc", "CARDGATE_TSC_CMD"):
            rc, out = sh(tool("tsc", "CARDGATE_TSC_CMD") + " -b --noEmit", d, log)
            if rc:
                errs = [l for l in out.splitlines() if "error TS" in l]
                return "tsc %s rc=%s: %s" % (
                    d.relative_to(wt),
                    rc,
                    " | ".join(errs[:4] or out.splitlines()[-3:])[:400],
                )
        tests = [
            str((wt / f).relative_to(d))
            for f in fs
            if re.search(r"\.(test|spec)\.(m|c)?tsx?$", f) and not is_xfail(f, xfail)
        ]
        xt = [
            str((wt / f).relative_to(d))
            for f in fs
            if re.search(r"\.(test|spec)\.(m|c)?tsx?$", f) and is_xfail(f, xfail)
        ]
        if xt and not cmd:
            bad = run_xfail(d, wt, xt, log)
            if bad:
                return bad
            with open(log, "a") as lf:
                lf.write("owncheck: %d EXPECT-FAIL test file(s) failed as declared\n" % len(xt))
        if tests and not cmd:
            fo = root_fanout(d, wt)
            if fo:
                return (
                    "root all-packages test script not run (%s); add a runnable TEST: line to the brief"
                    % fo[:60]
                )
            run, how = pkg_test_cmd(d, tests)
            if not run:
                msg = "owncheck: %s: %s (tests not run here; never guess a runner)" % (d, how)
                with open(log, "a") as lf:
                    lf.write(msg + "\n")
                return (
                    "WHY:NOTEST %s: %s; changed tests %s would not run; add a runnable TEST: line to the brief"
                    % (d.relative_to(wt), how, " ".join(tests)[:120])
                )
            rc, out = sh(run, d, log)
            if rc:
                return "%s %s rc=%s: %s" % (
                    how,
                    " ".join(tests)[:200],
                    rc,
                    " | ".join(out.splitlines()[-3:])[:300],
                )
    if cmd and not skip_cmd:
        if se and not far and re.search(r"\b(cargo|sccache)\b", cmd):
            sh(se, wt, log)
        t0, there = time.monotonic(), ""
        if far:
            try:
                rc, out, there = far_cmd(wt, far, cmd, log, cmd_env)
            except NoVerdict as e:
                return SetupMissing("%s is not built on the main server: %s" % (far, e))
        else:
            rc, out = sh(cmd, wt, log, _sccache_env(shim_dir, cmd_env))
        if stat is not None:
            stat["cmd_wall"] = time.monotonic() - t0
            stat["cmd_rc"] = rc
        if rc:
            if there:
                bad = [l for l in out.splitlines() if l and not l.startswith(("FAR", "place-run:"))]
                return "check cmd on %s rc=%s: %s" % (there, rc, " | ".join(bad[-3:])[:300])
            if rc in (126, 127) or "No module named " in out or "command not found" in out:
                first = next((l for l in out.splitlines() if l.strip()), "rc=%s" % rc)
                msg = "OWNCHECK WARN tool missing: %s" % first[:200]
                print(msg, file=sys.stderr)
                with open(log, "a") as lf:
                    lf.write(msg + "\n")
                if stat is not None:
                    stat["cmd_rc"] = None
                return None
            return "check cmd rc=%s: %s" % (rc, " | ".join(out.splitlines()[-3:])[:300])
    if gated and tgt in _SEED_OF:
        seed_store(wt, tgt, sorted(crates) or [wt], cargo, log)
    return None


def brief_services(brief_path):
    try:
        lines = Path(brief_path).read_text(errors="replace").splitlines()
    except (OSError, TypeError):
        return False, None
    for l in lines:
        m = re.match(r"^SERVICES:\s*(.*)$", l)
        if m:
            pm = re.search(r"\bpg18(?::(\d+))?\b", m.group(1))
            if pm:
                return True, int(pm.group(1)) if pm.group(1) else None
    return False, None


PG_CRATES = ("sqlx", "tokio-postgres", "postgres", "diesel")


def auto_pg_reason(wt, cmd):
    if not cmd or not re.search(r"\bcargo\b", cmd):
        return None
    try:
        r = subprocess.run(
            ["git", "-C", str(wt), "ls-files", "*Cargo.lock", "Cargo.lock"],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    for rel in sorted(set(r.stdout.split())):
        try:
            text = (Path(wt) / rel).read_text(errors="replace")
        except OSError:
            continue
        for crate in PG_CRATES:
            if re.search(r'^name = "%s"$' % re.escape(crate), text, re.M):
                return "auto: cargo + %s in %s" % (crate, rel)
    return None


def _port_free(port):
    import socket

    s = socket.socket()
    try:
        s.bind(("127.0.0.1", port))
        return True
    except OSError:
        return False
    finally:
        s.close()


class ThrowawayPg:

    def __init__(self, port=None):
        self.port = port
        self.bin = os.environ.get("CARDGATE_PG_BIN", "/opt/mdaai/data/ci-local/_cache/pg18/wrap")
        self.root = None
        self.saved = {}

    def __enter__(self):
        import random

        if self.port is not None and not _port_free(self.port):
            raise RuntimeError("SERVICES pg18: port %d is busy" % self.port)
        mem = next((d for d in _WT_LIVE if d in _MEM_LIVE), None)
        self.root = tempfile.mkdtemp(prefix="cgpg.", dir=mem or scratch_root())
        try:
            data, sock = self.root + "/data", self.root + "/sock"
            os.makedirs(sock)
            r = subprocess.run(
                [
                    self.bin + "/initdb",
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
                capture_output=True,
                text=True,
            )
            if r.returncode:
                raise RuntimeError("SERVICES pg18: initdb failed: " + (r.stderr or r.stdout)[-200:])
            if self.port is None:
                for _ in range(50):
                    c = random.randint(32768, 60999)
                    if _port_free(c):
                        self.port = c
                        break
                else:
                    raise RuntimeError("SERVICES pg18: no free port")
            opts = (
                "-h 127.0.0.1 -p %d -k %s -c fsync=off -c synchronous_commit=off -c full_page_writes=off -c jit=off -c max_connections=200"
                % (
                    self.port,
                    sock,
                )
            )
            r = subprocess.run(
                [
                    self.bin + "/pg_ctl",
                    "-D",
                    data,
                    "-l",
                    self.root + "/pg.log",
                    "-w",
                    "-t",
                    "60",
                    "-o",
                    opts,
                    "start",
                ],
                capture_output=True,
                text=True,
            )
            if r.returncode:
                raise RuntimeError(
                    "SERVICES pg18: pg_ctl start failed: " + (r.stderr or r.stdout)[-200:]
                )
            url = "postgres://postgres@127.0.0.1:%d/postgres" % self.port
            for k, v in (
                ("TEST_POSTGRES_URL", url),
                ("DATABASE_URL", url),
                ("COMPARE_PG_BIN", self.bin),
            ):
                self.saved[k] = os.environ.get(k)
                os.environ[k] = v
            return self
        except BaseException:
            self.__exit__()
            raise

    def __exit__(self, *a):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        self.saved = {}
        if self.root:
            data = self.root + "/data"
            if os.path.exists(data + "/postmaster.pid"):
                subprocess.run(
                    [self.bin + "/pg_ctl", "-D", data, "-m", "immediate", "-w", "stop"],
                    capture_output=True,
                )
            shutil.rmtree(self.root, ignore_errors=True)
            self.root = None


def brief_xfail_entries(brief_path):
    try:
        txt = Path(brief_path).read_text(errors="replace")
    except OSError:
        return []
    import cardgate_lane

    return cardgate_lane.xfail_entries(txt)


def xfail_json_path(a):
    root = Path(os.environ.get("CARDGATE_ROOT", str(ROOT)))
    tag = re.sub(
        r"[^A-Za-z0-9._-]+",
        "_",
        a.card or (Path(a.brief).stem if getattr(a, "brief", None) else "") or "gate",
    )
    lane = re.sub(r"[^A-Za-z0-9._-]+", "_", getattr(a, "lane", None) or "unknown")
    return root / "logs" / ("%s.%s.xfail.json" % (tag, lane))


def resolve_brief_cmd(a):
    raw = brief_test_cmd(a.brief)
    if not raw:
        return None
    entries = brief_xfail_entries(a.brief)
    if not entries:
        return raw
    import cardgate_lane

    return cardgate_lane.xfail_gate_cmd(a.brief, entries, str(xfail_json_path(a)), test=raw)


def owncheck_setup_cmd(key):
    p = Path(os.environ.get("CARDGATE_OWNCHECK_SETUP", D + "/state/rules/OWNCHECK-SETUP.tsv"))
    try:
        lines = p.read_text(errors="replace").splitlines()
    except OSError:
        return None
    for ln in lines:
        if not ln.strip() or ln.lstrip().startswith("#"):
            continue
        cols = ln.split("\t")
        if cols[0].strip() == key and len(cols) > 1 and cols[1].strip():
            return cols[1].strip()
    return None


def owncheck_setup(wt, key, cmd, log):
    setup = owncheck_setup_cmd(key)
    if not setup or (cmd and setup in cmd):
        return None
    with open(log, "a") as lf:
        lf.write("owncheck setup (%s): %s\n" % (key, setup))
    se = _sccache_ensure_path()
    if se and re.search(r"\b(cargo|sccache)\b", setup):
        sh(se, wt, log)
    rc, out = sh(setup, wt, log, _sccache_env(str(wt.parent / ".sccache-shim")))
    if rc:
        return "owncheck setup failed: %s rc=%s" % (setup, rc)
    return None


class SetupMissing(str):
    pass


def why_tag(msg, tag):
    return "OWNCHECK-SETUP" if isinstance(msg, SetupMissing) else tag


def link_rows(key):
    p = Path(os.environ.get("CARDGATE_OWNCHECK_LINKS", D + "/state/rules/OWNCHECK-LINKS"))
    if not p.exists():
        return []
    out = []
    for n, ln in enumerate(p.read_text().splitlines(), 1):
        if not ln.strip() or ln.startswith("#"):
            continue
        cols = [c.strip() for c in ln.split("\t")]
        if len(cols) != 6 or not all(cols):
            raise ValueError("%s line %d: six columns wanted" % (p, n))
        if Path(cols[0]).name == key:
            out.append(cols)
    return out


def tree_pin(wt, spec):
    import tomllib

    name, _, dotted = spec.partition(":")
    try:
        v = tomllib.loads((wt / name).read_text())
        for k in dotted.split("."):
            v = v[k]
    except (OSError, KeyError, TypeError, tomllib.TOMLDecodeError) as e:
        raise ValueError("no pin at %s (%s)" % (spec, type(e).__name__)) from None
    if not re.fullmatch(r"[0-9a-f]{40}", str(v)):
        raise ValueError("%s is not a full commit: %s" % (spec, str(v)[:60]))
    return v


def differs_from_commit(src, gitdir, commit):
    with tempfile.TemporaryDirectory(prefix="cardgate-idx-", dir=scratch_root()) as t:
        env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
        env.update(GIT_DIR=gitdir, GIT_WORK_TREE=str(src), GIT_INDEX_FILE=t + "/index")

        def g(*a):
            return subprocess.run(
                ["git", *a], cwd=str(src), env=env, capture_output=True, text=True, errors="replace"
            )

        r = g("read-tree", commit)
        if r.returncode:
            return "%s does not hold commit %s" % (gitdir, commit)
        g("update-index", "-q", "--refresh")
        d = g("diff-files", "--name-only")
        o = g("ls-files", "--others", "--exclude-per-directory=.gitignore")
        if d.returncode or o.returncode:
            return "cannot compare: " + (d.stderr + o.stderr).strip()[-200:]
        names = d.stdout.splitlines() + o.stdout.splitlines()
        return "%d file(s) differ: %s" % (len(names), " ".join(names[:3])) if names else None


def link_parts(wt, key, log):
    try:
        rows_ = link_rows(key)
    except (OSError, ValueError) as e:
        return SetupMissing(str(e))
    for repo, path, source, pin_at, proof, why in rows_:
        dst = wt / path
        if source == "-" or os.path.lexists(dst):
            continue
        try:
            pin = tree_pin(wt, pin_at)
        except ValueError as e:
            return SetupMissing("%s: %s" % (path, e))
        src = Path(repo) / source.replace("{pin12}", pin[:12])
        if not src.is_dir():
            there = sorted(
                p.name for p in src.parent.glob(Path(source.replace("{pin12}", "*")).name)
            )
            return SetupMissing(
                "%s: this tree pins %s, which is not at %s; there: %s; %s"
                % (path, pin, src, " ".join(there) or "nothing", why)
            )
        kind, _, where = proof.partition(":")
        bad = (
            differs_from_commit(src, where, pin) if kind == "git-tree" else "unknown proof " + proof
        )
        if bad:
            return SetupMissing("%s: %s is not the pinned %s: %s" % (path, src, pin, bad))
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.symlink_to(src)
        with open(log, "a") as f:
            f.write("owncheck link: %s -> %s (content = pin %s)\n" % (path, src, pin))
    return None


def log_size(log):
    return os.path.getsize(log) if os.path.isfile(log) else 0


def missing_part(wt, key, log, start, bad, xfail):
    if not bad and not xfail:
        return bad
    text = bad or ""
    if os.path.isfile(log):
        with open(log, "rb") as f:
            f.seek(start)
            text += "\n" + f.read().decode(errors="replace")
    for _repo, path, _source, _pin, _proof, why in link_rows(key):
        full = os.path.normpath(wt / path)
        if os.path.exists(full):
            continue
        rel = re.escape(path) + ("/" if path.isalnum() else "")
        if re.search(r"%s(?![\w.-])|(?<![\w./-])%s(?![\w-])" % (re.escape(full), rel), text):
            return SetupMissing(
                "%s is not in git and not in the scratch copy: %s; the check said: %s"
                % (path, why, bad or "a test failed as EXPECT-FAIL declares")
            )
    return bad


def card_wt_paths(a):
    out = []
    b = getattr(a, "brief", None)
    if b:
        try:
            m = re.search(r"^\s*WORKTREE:\s*(/\S+)", Path(b).read_text(errors="replace"), re.M)
        except OSError:
            m = None
        if m:
            out.append(m.group(1).rstrip("/"))
    card = getattr(a, "card", None)
    if card:
        out.append("/opt/mdaai/work/worktrees/" + card)
    return list(dict.fromkeys(out))


def rebase_cmd(cmd, paths, wt):
    for old in paths:
        cmd = re.sub(re.escape(old) + r"(?=[/\s'\";&]|$)", lambda _m: str(wt), cmd)
    return cmd


def run_on(a, ref, three_way):
    diff = Path(a.diff)
    if not diff.exists() or not diff.read_text(errors="replace").strip():
        return 0, "empty diff"
    log = a.log or os.devnull
    t_run = time.monotonic()
    if not a.cmd and getattr(a, "brief", None):
        a.cmd = resolve_brief_cmd(a)
        with open(log, "a") as lf:
            lf.write("owncheck cmd from brief TEST: %s\n" % (a.cmd or "(none usable)"))
    tmp, wt, dsrc, links = mk_wt(a.repo, ref, a.deps)
    try:
        rcmd = a.cmd
        if a.cmd:
            paths = card_wt_paths(a)
            new = rebase_cmd(a.cmd, paths, wt)
            if new != a.cmd:
                with open(log, "a") as lf:
                    lf.write("owncheck cmd rebased: %s -> %s\n" % ("; ".join(paths), wt))
                rcmd = new
        if git(
            wt, "apply", "--index", "--whitespace=nowarn", "--check", str(diff.resolve())
        ).returncode:
            if not three_way:
                return 1, "diff does not apply on its own base %s" % ref[:9]
            r = git(wt, "apply", "--3way", "--whitespace=nowarn", str(diff.resolve()))
            if r.returncode:
                return 1, "conflict on tip %s: %s" % (
                    ref[:9],
                    (r.stderr.strip().splitlines() or ["?"])[-1][:300],
                )
        elif git(wt, "apply", "--index", "--whitespace=nowarn", str(diff.resolve())).returncode:
            return 1, "git apply failed on %s" % ref[:9]
        done = checked_before(a, wt, diff, log, t_run)
        if done[1]:
            return 0, "ok on %s REUSED all checks of %s" % (ref[:9], done[1])
        lerr = link_parts(wt, repo_key(a.repo), log)
        if lerr:
            return 1, lerr
        derr = fix_deps(wt, dsrc, links, log)
        if derr:
            return 1, derr
        serr = owncheck_setup(wt, repo_key(a.repo), a.cmd, log)
        if serr:
            return 1, serr
        tc, tree, hit = tree_reuse(a, wt, ref, log)
        stat, log0 = {}, log_size(log)
        want_pg, pg_port = brief_services(a.brief) if getattr(a, "brief", None) else (False, None)
        auto_reason = None
        if not want_pg and a.cmd:
            auto_reason = auto_pg_reason(wt, rcmd)
        if want_pg or auto_reason:
            try:
                with ThrowawayPg(pg_port) as pg:
                    with open(log, "a") as lf:
                        lf.write(
                            "owncheck SERVICES: throwaway pg18 (%s) on 127.0.0.1:%d\n"
                            % (auto_reason or "brief SERVICES", pg.port)
                        )
                    bad = own_checks(
                        wt,
                        own_or_diff(a, diff),
                        log,
                        repo_key(a.repo),
                        rcmd,
                        xfail_list(a),
                        bool(hit),
                        stat,
                    )
            except RuntimeError as e:
                return 1, str(e)
        else:
            bad = own_checks(
                wt,
                own_or_diff(a, diff),
                log,
                repo_key(a.repo),
                rcmd,
                xfail_list(a),
                bool(hit),
                stat,
            )
        tree_record(a, tc, tree, hit, stat, diff, ref, t_run)
        bad = missing_part(wt, repo_key(a.repo), log, log0, bad, xfail_list(a))
        if bad:
            return 1, bad
        if not a.cmd or hit or stat.get("cmd_rc") == 0:
            checked_now(a, wt, done[0], ref, time.monotonic() - t_run, bool(links))
        return 0, "ok on %s" % ref[:9] + (
            " REUSED %s from %s (%d s saved)"
            % (tree, str(hit.get("commit"))[:40], int(float(hit.get("wall") or 0)))
            if hit
            else ""
        )
    finally:
        rm_wt(a.repo, tmp)


_CHECKED = {}


def checked_before(a, wt, diff, log, t_run):
    tree = git(wt, "write-tree").stdout.strip()
    cargo = os.environ.get("CARDGATE_CARGO") or os.path.expanduser("~/.cargo/bin/cargo")
    what = [
        hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
        toolchain_id(wt, cargo),
        a.cmd,
        sorted(own_or_diff(a, diff)),
        sorted(xfail_list(a)),
        owncheck_setup_cmd(repo_key(a.repo)),
        os.environ.get("CARDGATE_PLACE", "1"),
    ]
    step = "cardgate-all-checks " + hashlib.sha256(json.dumps(what).encode()).hexdigest()
    if not tree:
        return (None, step), None
    tc = treecache_mod()
    run = _CHECKED.get((repo_key(a.repo), tree, step))
    if not run and tc and what[1]:
        v = tc.get(str(wt), tree, step)
        run = v and "%s at %s log=%s" % (v.get("commit"), v.get("at"), v.get("log"))
    if run:
        with open(log, "a") as f:
            f.write(
                "REUSED CHECKS tree=%s: identical to the tree of run %s; not run again\n"
                % (tree, run)
            )
        tree_record(a, tc, tree, {"commit": run}, {}, diff, "", t_run)
    return (tree, step), run


def checked_now(a, wt, id_, ref, wall, linked):
    tree, step = id_
    if not tree:
        return
    label = "%s+diff@%s" % (a.card or "-", ref[:12])
    _CHECKED[(repo_key(a.repo), tree, step)] = "%s (%s)" % (label, wt.parent)
    tc = treecache_mod()
    if tc and not linked:
        try:
            tc.put(
                a.repo, tree, step, "PASS", log=a.log or "-", wall=wall, commit=label, card=a.card
            )
        except Exception as e:
            print("treecache record: %s" % e, file=sys.stderr)


def treecache_mod():
    if os.environ.get("CARDGATE_TREECACHE", "1") == "0":
        return None
    if os.environ.get("CARDGATE_ROOT") and not os.environ.get("TREECACHE_ROOT"):
        return None
    import importlib.util
    from importlib.machinery import SourceFileLoader

    p = os.path.join(os.path.dirname(os.path.realpath(__file__)), "treecache")
    if not os.path.isfile(p):
        return None
    ld = SourceFileLoader("treecache", p)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("treecache", ld))
    ld.exec_module(m)
    return m


def tree_reuse(a, wt, ref, log):
    tc = treecache_mod()
    if not tc or not a.cmd:
        return tc, None, None
    tree = git(wt, "write-tree").stdout.strip() or None
    hit = tc.get(str(wt), tree, a.cmd) if tree else None
    if hit:
        with open(log, "a") as lf:
            lf.write(
                "REUSED %s from %s (%d s saved): '%s' PASSED on this identical tree (%s); not run again\n"
                % (
                    tree,
                    hit.get("commit"),
                    int(float(hit.get("wall") or 0)),
                    tc.norm_step(a.cmd),
                    hit.get("source") or "treecache",
                )
            )
        print(
            "REUSED %s from %s (%d s saved)"
            % (tree, str(hit.get("commit"))[:40], int(float(hit.get("wall") or 0))),
            file=sys.stderr,
        )
    return tc, tree, hit


def tree_record(a, tc, tree, hit, stat, diff, ref, t_run):
    if not tc:
        return
    try:
        if tree and not hit and stat.get("cmd_rc") is not None:
            label = "%s+diff@%s" % (a.card or "-", ref[:12])
            tip = getattr(a, "tip", None)
            if (
                tip
                and git(a.repo, "rev-parse", "-q", "--verify", tip + "^{tree}").stdout.strip()
                == tree
            ):
                label = git(a.repo, "rev-parse", tip + "^{commit}").stdout.strip() or label
            tc.put(
                a.repo,
                tree,
                a.cmd,
                "PASS" if stat["cmd_rc"] == 0 else "FAIL",
                log=a.log or "-",
                wall=stat.get("cmd_wall", 0),
                commit=label,
                card=a.card,
            )
        if a.card:
            lines = sum(
                1
                for l in Path(diff).read_text(errors="replace").splitlines()
                if l[:1] in "+-" and not l.startswith(("+++", "---"))
            )
            tc.gatewall(
                a.card,
                "owncheck: " + (a.cmd or "-"),
                time.monotonic() - t_run,
                bool(hit),
                lines,
                tc.repo_name(a.repo) or "-",
            )
    except Exception as e:
        print("treecache record: %s" % e, file=sys.stderr)


def xfail_list(a):
    out = [
        x.strip()
        for v in (getattr(a, "expect_fail", None) or [])
        for x in v.split(",")
        if x.strip()
    ]
    if getattr(a, "brief", None):
        for e in brief_xfail_entries(a.brief):
            if "::" not in e and e not in out:
                out.append(e)
    return out


def do_owncheck(a):
    rc, msg = run_on(a, a.base, False)
    why = why_tag(msg, "OWNCHECK")
    if rc and a.log:
        msg += " log=%s" % a.log
    print(("OWNCHECK OK " if rc == 0 else "DIDNT WHY:%s " % why) + msg)
    if rc:
        reject(a.lane, a.card or "-", why, msg)
    return 6 if rc else 0


def do_stalebase(a):
    tip = tip_of(a.repo, a.tip)
    base = git(a.repo, "rev-parse", a.base + "^{commit}").stdout.strip() if a.base else ""
    if tip == base:
        print("STALEBASE OK tip==base %s" % tip[:9])
        return 0
    rc, msg = run_on(a, tip, True)
    why = why_tag(msg, "STALEBASE")
    if rc and a.log:
        msg += " log=%s" % a.log
    print(("STALEBASE OK " if rc == 0 else "DIDNT WHY:%s " % why) + msg)
    if rc:
        reject(a.lane, a.card or "-", why, msg)
    return 7 if rc else 0


TRAILER_RE = re.compile(r"(?mi)^\s*(co-authored-by:|claude-session:|.*generated with\b)")


def trailer_commits(repo, base, ref="HEAD"):
    r = git(repo, "log", "--first-parent", "--format=%H%x00%B%x01", "%s..%s" % (base, ref))
    bad = []
    for ent in r.stdout.split("\x01"):
        sha, _, body = ent.strip().partition("\x00")
        if sha and TRAILER_RE.search(body):
            bad.append(sha)
    return bad


def cmd_trailers(a):
    bad = trailer_commits(a.repo, a.base, a.ref)
    if bad:
        msg = (
            "commit %s carries a Co-Authored-By/Claude-Session/Generated-with line: rewrite the message without it"
            % bad[0][:9]
        )
        print("REFUSED WHY:TRAILER " + bad[0][:9] + " " + msg)
        reject(a.lane, a.card or "-", "TRAILER", msg)
        return 8
    print("TRAILERS OK")
    return 0


def cmd_gate(a):
    rc = do_owncheck(a)
    return rc if rc else do_stalebase(a)


def group_chain(repo, head, tips):
    out, cur = [], git(repo, "rev-parse", "-q", "--verify", head + "^{commit}").stdout.strip()
    if not cur:
        return out, "no commit %s" % head
    who = ("-c", "user.name=cardgate", "-c", "user.email=cardgate@localhost")
    for cid, tip in tips:
        m = git(repo, *who, "merge-tree", "--write-tree", "--name-only", cur, tip)
        tree = (m.stdout.splitlines() or [""])[0].strip()
        if m.returncode or not re.fullmatch(r"[0-9a-f]{40,64}", tree):
            return out, "%s: conflict on %s" % (cid, " ".join(m.stdout.splitlines()[1:4])[:200])
        c = git(repo, *who, "commit-tree", tree, "-p", cur, "-p", tip, "-m", "group " + cid)
        cur = c.stdout.strip()
        if c.returncode or not cur:
            return out, "%s: commit-tree failed: %s" % (cid, c.stderr.strip()[-200:])
        out.append((cid, tree))
    return out, None


def cmd_grouptree(a):
    chain, err = group_chain(a.repo, a.head, [tuple(c.split("=", 1)) for c in a.card])
    for cid, tree in chain:
        print("%s %s" % (cid, tree))
    if err:
        print("GROUPTREE CONFLICT %s" % err, file=sys.stderr)
        return 9
    if a.tested and chain[-1][1] != a.tested:
        print(
            "GROUPTREE DIFFERS base+cards=%s tested=%s" % (chain[-1][1], a.tested), file=sys.stderr
        )
        return 9
    return 0


def cmd_groupcheck(a):
    log = a.log or os.devnull
    briefs = dict(b.split("=", 1) for b in a.brief or [])
    p = git(a.repo, "diff", "--name-only", "--no-renames", "-z", a.base, a.ref)
    if p.returncode:
        print("DIDNT WHY:GROUPCHECK cannot diff %s..%s" % (a.base[:9], a.ref[:9]))
        return 6
    files = [f for f in p.stdout.split("\0") if f]
    tmp, wt, dsrc, links = mk_wt(a.repo, a.ref, None)
    bad, stat, cmds, xfail, pg_port, want_pg = None, {}, [], [], None, None
    try:
        for cid in a.card:
            one = argparse.Namespace(
                card=cid, brief=briefs.get(cid), lane="group", expect_fail=None
            )
            cmd = resolve_brief_cmd(one) if one.brief else None
            if not cmd:
                bad = "%s has no runnable TEST line" % cid
                break
            cmd = rebase_cmd(cmd, card_wt_paths(one), wt)
            if cmd not in cmds:
                cmds.append(cmd)
            xfail += xfail_list(one)
            w, port = brief_services(one.brief)
            if w or auto_pg_reason(wt, cmd):
                want_pg, pg_port = True, port or pg_port
        bad = bad or link_parts(wt, repo_key(a.repo), log)
        bad = bad or fix_deps(wt, dsrc, links, log)
        bad = bad or owncheck_setup(wt, repo_key(a.repo), None, log)
        if not bad:
            joined = " && ".join("( %s\n)" % c for c in cmds)
            args = (wt, files, log, repo_key(a.repo), joined, xfail, False, stat)
            log0 = log_size(log)
            if want_pg:
                with ThrowawayPg(pg_port):
                    bad = own_checks(*args)
            else:
                bad = own_checks(*args)
            bad = missing_part(wt, repo_key(a.repo), log, log0, bad, xfail)
        if not bad and stat.get("cmd_rc") != 0:
            bad = "the TEST lines did not run (tool missing?)"
    except RuntimeError as e:
        bad = str(e)
    finally:
        rm_wt(a.repo, tmp)
    tree = git(a.repo, "rev-parse", a.ref + "^{tree}").stdout.strip()
    if bad:
        print("DIDNT WHY:%s tree=%s %s log=%s" % (why_tag(bad, "GROUPCHECK"), tree, bad, log))
        return 6
    print("GROUPCHECK OK tree=%s cards=%s" % (tree, ",".join(a.card)))
    return 0


def stamp_path(lane):
    return ROOT / "lanes" / (lane + ".pass")


def committed_blob():
    r = subprocess.run(
        ["git", "-C", str(SELF.parent), "rev-parse", "HEAD:./" + SELF.name],
        capture_output=True,
        text=True,
    )
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def working_dirty():
    r = subprocess.run(
        ["git", "-C", str(SELF.parent), "diff", "--quiet", "HEAD", "--", SELF.name],
    )
    return r.returncode != 0


def check_running(lane):
    try:
        pid, since = (
            (ROOT.parent / "out" / "lanecheck" / (lane + ".running")).read_text().split()[:2]
        )
        os.kill(int(pid), 0)
    except (OSError, ValueError):
        return ""
    return (
        "; bin/main-ops/test-cardgate-lane.sh %s is running now (pid %s since %s), retry when it ends"
        % (lane, pid, since)
    )


def cmd_launchok(a):
    p = stamp_path(a.lane)
    txt = p.read_text() if p.exists() else ""
    m = re.search(r"\bblob=([0-9a-f]{40,64})\b", txt)
    if m:
        ok = txt.startswith("PASS") and m.group(1) == committed_blob()
    else:
        ok = txt.startswith("PASS") and p.stat().st_mtime > SELF.stat().st_mtime
    if not ok:
        print(
            "REFUSED lane %s: no cardgate conformance PASS for the committed cardgate.py; run bin/main-ops/test-cardgate-lane.sh %s%s"
            % (a.lane, a.lane, check_running(a.lane))
        )
        return 4
    print("OK lane %s conformance %s" % (a.lane, txt.split()[1:3]))
    return 0


def cmd_stamp(a):
    if working_dirty() and os.environ.get("CARDGATE_STAMP_ALLOW_DIRTY") != "1":
        print("REFUSED stamp: working %s differs from HEAD; commit it first" % SELF.name)
        return 5
    p = stamp_path(a.lane)
    p.parent.mkdir(parents=True, exist_ok=True)
    blob = committed_blob()
    p.write_text("PASS %s %s%s\n" % (now(), a.lane, " blob=" + blob if blob else ""))
    print("STAMPED %s" % p)
    return 0


def cmd_lanegreen(a):
    gdir = Path(os.environ.get("CARDGATE_LANEGREEN_DIR", D + "/state/out/cglane-green"))
    if a.op == "fp":
        parts = []
        for path in ("bin/main-ops", "state/rules/CARD-LANES.tsv"):
            r = subprocess.run(
                ["git", "-C", a.x, "rev-parse", "--verify", "-q", a.y + ":" + path],
                capture_output=True,
                text=True,
            )
            if r.returncode != 0 or not r.stdout.strip():
                print("NOFP")
                return 1
            parts.append(r.stdout.strip())
        print(hashlib.sha1("\n".join(parts).encode()).hexdigest())
        return 0
    f = gdir / (a.x + "." + a.y)
    if not re.fullmatch(r"[0-9a-f]{40}", a.y) or "/" in a.x:
        return 2
    if a.op == "check":
        return 0 if f.exists() else 1
    gdir.mkdir(parents=True, exist_ok=True)
    f.write_text(now() + "\n")
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="cardgate.py")
    sp = ap.add_subparsers(dest="cmd", required=True)

    def card_args(p, card=True):
        if card:
            p.add_argument("card")
        p.add_argument("--lane", default="unknown")
        p.add_argument("--repo", required=True)
        p.add_argument("--item")
        p.add_argument("--target", action="append")
        p.add_argument("--test", action="append")
        p.add_argument("--covered", action="append")
        p.add_argument("--tip")
        p.add_argument("--files", action="append")

    for n, f in (("dedupe", cmd_dedupe), ("claim", cmd_claim), ("overlap", cmd_overlap)):
        p = sp.add_parser(n)
        card_args(p)
        p.add_argument("--exclusive-files", action="append")
        p.add_argument("--no-dedupe", action="store_true")
        p.add_argument("--status")
        p.set_defaults(fn=f)
    for n, f in (("owncheck", do_owncheck), ("stalebase", do_stalebase), ("gate", cmd_gate)):
        p = sp.add_parser(n)
        p.add_argument("card", nargs="?")
        p.add_argument("--lane", default="unknown")
        p.add_argument("--repo", required=True)
        p.add_argument("--base", required=True)
        p.add_argument("--diff", required=True)
        p.add_argument("--tip")
        p.add_argument("--cmd")
        p.add_argument(
            "--brief", help="card brief: its TEST: line is the check cmd when --cmd is absent"
        )
        p.add_argument("--deps")
        p.add_argument(
            "--own-files", dest="own_files", help="stacked card: file with its own paths"
        )
        p.add_argument("--log")
        p.add_argument(
            "--expect-fail", action="append", help="EXPECT-FAIL test paths/globs (comma list ok)"
        )
        p.set_defaults(fn=f)
    p = sp.add_parser("status")
    p.add_argument("card")
    p.add_argument("status")
    p.set_defaults(fn=cmd_status)
    p = sp.add_parser("release")
    p.add_argument("card")
    p.add_argument("status")
    p.set_defaults(fn=cmd_release)
    for n, f in (("launchok", cmd_launchok), ("stamp", cmd_stamp)):
        p = sp.add_parser(n)
        p.add_argument("lane")
        p.set_defaults(fn=f)
    p = sp.add_parser("trailers")
    p.add_argument("card", nargs="?")
    p.add_argument("--lane", default="unknown")
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--ref", default="HEAD")
    p.set_defaults(fn=cmd_trailers)
    p = sp.add_parser("grouptree")
    p.add_argument("--repo", required=True)
    p.add_argument("--head", required=True)
    p.add_argument("--tested")
    p.add_argument("card", nargs="+", help="<ID>=<tip>, in landing order")
    p.set_defaults(fn=cmd_grouptree)
    p = sp.add_parser("groupcheck")
    p.add_argument("--repo", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--ref", required=True)
    p.add_argument("--brief", action="append", help="<ID>=<brief file>")
    p.add_argument("--log")
    p.add_argument("card", nargs="+")
    p.set_defaults(fn=cmd_groupcheck)
    p = sp.add_parser("lanegreen")
    p.add_argument("op", choices=("fp", "check", "record"))
    p.add_argument("x")
    p.add_argument("y")
    p.set_defaults(fn=cmd_lanegreen)
    p = sp.add_parser("list")
    p.add_argument("--live", action="store_true")
    p.set_defaults(fn=cmd_list)
    p = sp.add_parser("sweep")
    p.set_defaults(fn=cmd_sweep)
    p = sp.add_parser("reap")
    p.set_defaults(fn=cmd_reap)
    p = sp.add_parser("note-reject")
    p.add_argument("card")
    p.add_argument("--lane", default="unknown")
    p.add_argument("--reason", required=True)
    p.add_argument("--detail", default="")
    p.add_argument("--item")
    p.set_defaults(fn=cmd_note)
    a = ap.parse_args(argv)
    install_signal_handlers()
    return a.fn(a)


if __name__ == "__main__":
    try:
        _rc = main(sys.argv[1:])
    except SystemExit as _e:
        _rc = _e.code
    if _GOT_SIG:
        _rc = 128 + _GOT_SIG[0]
    sys.exit(_rc)
