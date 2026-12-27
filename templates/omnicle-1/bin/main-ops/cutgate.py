#!/usr/bin/env python3
# cutgate.py: refuses a task card that is a repeat, overlaps other work, lacks a usable test line,
# or asks for the wrong model. The worker launcher calls it before a worker starts.
# Without it, time and money go into work that is doubled or cannot be checked.
import argparse, json, os, re, shlex, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import sys as _sys, os as _os

_sys.path.insert(0, _os.path.dirname(_os.path.realpath(__file__)))
import files_spec

D = Path("/opt/mdaai/hq")
WORKERS = Path(os.environ.get("CUTGATE_WORKERS", D / "state/workers"))
SRC = Path(os.environ.get("CUTGATE_SRC", D / "state/jobs/prompts/src"))
GH_CACHE = Path(os.environ.get("CUTGATE_GH_CACHE", D / "state/cards/cutgate-gh.json"))
GH_TTL = 600
WINDOW = timedelta(days=7)

CUTTER_MODEL_MIN = "opus"
RANK = {"haiku": 1, "sonnet": 2, "opus": 3, "fable": 4}


def model_rank(m):
    m = (m or "").lower()
    for k in ("fable", "opus", "sonnet", "haiku"):
        if k in m:
            return RANK[k]
    return 0


def cutter_model():
    want = os.environ.get("CUTTER_MODEL", CUTTER_MODEL_MIN)
    if model_rank(want) < RANK[CUTTER_MODEL_MIN]:
        print(
            "cutgate: CUTTER_MODEL=%s below %s ignored" % (want, CUTTER_MODEL_MIN), file=sys.stderr
        )
        return CUTTER_MODEL_MIN
    if (
        "fable" in want.lower()
    ):
        import subprocess

        g = subprocess.run(
            [
                sys.executable,
                "-I",
                str(D / "bin/main-ops/fablegate.py"),
                "check",
                os.environ.get("FABLE_CARD", "CUTTER"),
                want,
            ],
            capture_output=True,
            text=True,
        )
        if g.returncode != 0:
            print(
                "cutgate: CUTTER_MODEL=%s refused, %s -> %s"
                % (want, g.stderr.strip()[:200], CUTTER_MODEL_MIN),
                file=sys.stderr,
            )
            return CUTTER_MODEL_MIN
    return want


def is_helper_id(card_id):
    segs = (card_id or "").upper().split("-")
    return any(re.fullmatch(r"A(?:J|F|CI?)\d+", g) for g in segs[1:])


def is_helper_role(brief_text=""):
    return bool(
        re.search(
            r"(?mi)^\s*ROLE:[ \t]*(?:(?:opus|sonnet|haiku|fable)\s+)?(?:judge|reviewer|fix\s+round)\b",
            brief_text or "",
        )
    )


def is_cutter(card_id, brief_text=""):
    if is_helper_id(card_id) or is_helper_role(brief_text):
        return False
    text = brief_text or ""
    if re.search(r"(?mi)^\s*ROLE:\s*cutter\b", text):
        return True
    if re.search(r"(?mi)^\s*ROLE:\s*worker\b", text):
        return False
    segs = (card_id or "").upper().split("-")
    return any(re.search(r"CUT(TER)?\d*$", g) for g in segs)


def is_orchestrator(card_id, brief_text=""):
    segs = (card_id or "").upper().split("-")
    text = brief_text or ""
    if any(re.search(r"^F?ORCH(ESTRATOR)?\d*$", g) for g in segs) or re.search(
        r"(?mi)^\s*ROLE:\s*orchestrator\b", text
    ):
        return True
    roles = re.findall(r"(?mi)^ROLE:[ \t]*(.*)$", text)
    if any(re.match(r"\s*cutter\b", r, re.I) for r in roles):
        return False
    if any(
        "orchestrat" in r.lower() for r in roles
    ):
        return True
    if any(("ORCH" in g or "PLAN" in g) for g in segs) and re.search(
        r"(?i)\bPLAN[\w.\-]*\.md\b|ORCHESTRATION\.md", text
    ):
        return True
    return False


REPOS = {
    "shopapp": {
        "path": "/opt/mdaai/work/shopapp",
        "ref": "refs/remotes/origin/develop",
        "fetch": ["origin", "develop"],
        "slug": "example-org/shopapp",
        "match": ["shopapp"],
    },
    "examplelib": {
        "path": "/opt/mdaai/work/mirrors/examplelib.git",
        "ref": "refs/heads/main",
        "fetch": None,
        "slug": None,
        "match": ["/examplelib", "examplelib"],
    },
    "mdaai": {
        "path": "/opt/mdaai/hq",
        "ref": "refs/heads/main",
        "fetch": None,
        "slug": None,
        "match": ["mdaai", "MDAAI-HQ"],
    },
    "exampledb": {
        "path": "/opt/mdaai/hq/exampledb",
        "ref": "refs/heads/main",
        "fetch": None,
        "slug": None,
        "match": ["/exampledb", "exampledb"],
    },
    "exampletool": {
        "path": "/opt/mdaai/work/nightlane/repos/exampletool-public",
        "ref": "refs/remotes/origin/main",
        "fetch": ["origin", "main"],
        "slug": None,
        "match": ["exampletool"],
    },
}
if os.environ.get("CUTGATE_REPOS"):
    REPOS.update(json.loads(os.environ["CUTGATE_REPOS"]))


def git(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, errors="replace")


STOP = set(
    """android apple native mobile shopapp examplelib exampledb exampletool real card cards test tests files file only with from that
this into when where then than have been also must make made like more none need needs after before every each other their
there which while still about under over just keep same land landed develop review proof check checks green fixed issue
issues owner brief wall unit cases case helper helpers edge covers coverage private path paths sonnet haiku opus fable model fixes work works using used new add adds added remove""".split()
)


def stems(text):
    out = set()
    for w in re.findall(r"[^\W\d_]{4,}", text or ""):
        w = w.lower()
        if w in STOP:
            continue
        out.add(w[:6])
    return out


def issue_refs(text):
    refs = set()
    for line in (text or "").splitlines():
        for m in re.finditer(r"(?<![\w&])#(\d{1,4})\b", line):
            pre = line[max(0, m.start() - 14) : m.start()].upper()
            if "MISTAKE" in pre or "ORDER" in pre or "PR " in pre:
                continue
            refs.add(int(m.group(1)))
    return refs


def clean_path(tok):
    tok = tok.rstrip(".,:;").lstrip(":")
    while tok.startswith("./"):
        tok = tok[2:]
    return tok


def files_of(text):
    fs = []
    for line in (text or "").splitlines():
        m = re.match(r"^\s*(FILES:|CHANGE |SEAMS |INCLUDE )(.*)", line)
        if not m:
            continue
        for tok in re.split(r"[\s;,()`'\"]+", m.group(2)):
            if "/" in tok and not tok.startswith("http"):
                fs.append(clean_path(tok))
    return fs


def area(path, depth=3):
    p = re.split(r"[*?\[{]", path, maxsplit=1)[0]
    segs = [s for s in p.split("/") if s][:depth]
    return "/".join(segs)


def _ev_placeholder(s):
    return re.match(r"(?i)^(none|n/?a|-)\s*(\(.*)?$", s.strip()) is not None


def parse_card(arg):
    p = Path(arg) if ("\n" not in arg and len(arg) < 400) else None
    if p is not None and p.is_file():
        text = p.read_text(errors="replace")
    else:
        text = arg
    cid, title = "", ""
    first = text.splitlines()[0] if text.strip() else ""
    m = re.match(
        r"^#?\s*\**\s*([A-Z]{1,4}[0-9]{3,4}-[A-Za-z0-9-]+|NL-[A-Z]+[0-9]+[A-Z]?)\b[^)]*\)?\s*(.*)",
        first,
    )
    if m:
        cid, title = m.group(1), m.group(2)
    mi = re.search(r"(?m)^ID (\S+)", text)
    if mi:
        cid = mi.group(1)
        mt = re.search(r"(?m)^TITLE (.*)", text)
        title = mt.group(1) if mt else title
    mb = re.match(r"^(B\d+) \| (\w+) \| (.*)", text)
    if mb:
        cid, title = mb.group(1), mb.group(3)
    if not cid and p is not None and p.is_file():
        cid = p.name.split(".")[0]
    issues = issue_refs(
        first
        + "\n"
        + "\n".join(l for l in text.splitlines() if re.search(r"(?i)issue|gh |github", l))
    )
    if mb:
        issues |= issue_refs(text)
    ev = [
        e for e in re.findall(r"(?m)^EVIDENCE-ABSENT:\s*(.+?)\s*$", text) if not _ev_placeholder(e)
    ]
    hint = ""
    mr = re.search(r"(?m)^(?:REPO:? |Repo:? )(\S+)", text)
    if mr:
        hint = mr.group(1)
    elif mb:
        hint = mb.group(2)
    return {
        "id": cid,
        "title": title.strip(),
        "text": text,
        "issues": issues,
        "files": files_of(text),
        "evidence": ev,
        "repo_hint": hint,
    }


def repo_of(card, override=None):
    if override:
        for k, r in REPOS.items():
            if override == k or override == r["path"] or any(s in override for s in r["match"][:1]):
                return k
        return override
    h = card["repo_hint"]
    for k, r in REPOS.items():
        if h and any(s in h for s in r["match"]):
            return k
    for k, r in REPOS.items():
        if r["path"] in card["text"]:
            return k
    for k, r in REPOS.items():
        if re.search(r"(?i)\b%s\b" % re.escape(r["match"][-1]), card["title"]):
            return k
    return None


def base_id(cid):
    b = re.sub(r"(-(R|AF|AC|ACI|MF)\d+)+$", "", cid or "")
    return re.sub(r"^(NL-[A-Z]+\d+)F$", r"\1", b)


def areas_meet(a, b):
    return any(x == y or x.startswith(y + "/") or y.startswith(x + "/") for x in a for y in b)


def _title_similar(a_title, b_text, strict=False):
    sa, sb = stems(a_title), stems(b_text)
    if not sa:
        return False, ""
    common = sa & sb
    ratio = len(common) / len(sa)
    if strict:
        ok = len(common) >= 4 and ratio >= 0.5
    else:
        ok = len(common) >= 4 or (len(common) == 3 and ratio >= 0.4)
    return ok, "title~%d/%d(%s)" % (len(common), len(sa), ",".join(sorted(common))[:60])


def row_tokens(title):
    out = set()
    t = title or ""
    for m in re.finditer(r"\b(?:QA|QAP)\d{1,3}\b", t, re.I):
        out.add(m.group(0).upper())
    for m in re.finditer(r"(?i)\brows?\b\s+([^:();,]+)", t):
        for tok in re.split(r"[\s+/&]+", m.group(1).strip()):
            if re.fullmatch(r"[A-Z][A-Z0-9_-]{1,15}", tok) and tok not in {
                "API",
                "CLI",
                "SDK",
                "UI",
                "UX",
                "CI",
                "PR",
                "QA",
            }:
                out.add(tok)
            elif re.fullmatch(r"\d{1,3}", tok):
                out.add("ROW" + tok)
            else:
                break
    return out


def similar(a_title, a_files, b_text, b_files, strict=False):
    areas_a = {area(f, 4) for f in a_files if area(f, 4)}
    areas_b = {area(f, 4) for f in b_files if area(f, 4)}
    if areas_a and areas_b:
        if not areas_meet(areas_a, areas_b):
            return False, ""
        return _title_similar(a_title, b_text, strict=strict)
    _, det = _title_similar(a_title, b_text, strict=strict)
    return False, det


def gh_issue(slug, n):
    cache = {}
    if GH_CACHE.exists():
        try:
            cache = json.loads(GH_CACHE.read_text())
        except Exception:
            cache = {}
    key = "%s#%d" % (slug, n)
    e = cache.get(key)
    if e and time.time() - e.get("_t", 0) < GH_TTL:
        return e
    cmd = (os.environ.get("CUTGATE_GH_CMD") or "gh").split() + [
        "issue",
        "view",
        str(n),
        "-R",
        slug,
        "--json",
        "number,title,state,closedAt,comments",
    ]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode:
        return None
    d = json.loads(r.stdout)
    e = {
        "title": d.get("title", ""),
        "state": d.get("state"),
        "closedAt": d.get("closedAt"),
        "comments": [
            {"at": c.get("createdAt"), "b": (c.get("body") or "")[:600]}
            for c in d.get("comments", [])
        ],
        "_t": time.time(),
    }
    cache[key] = e
    try:
        GH_CACHE.parent.mkdir(parents=True, exist_ok=True)
        tmp = GH_CACHE.with_suffix(".tmp%d" % os.getpid())
        tmp.write_text(json.dumps(cache))
        tmp.replace(GH_CACHE)
    except OSError:
        pass
    return e


FIXRE = re.compile(
    r"(?i)\b(fixed|already fixed|verified|touched by|landed|resolved|fix(?:ed)? in)\b.{0,80}?(\b[0-9a-f]{7,40}\b|card/)"
)


NEGRE = re.compile(
    r"(?i)\b(not done|still (?:fail|broken|red|open|missing)|still reproduc\w*|(?:re)?produces again"
    r"|regress(?:ed|ion)|reopen(?:ed)?|partial(?:ly)?|remaining|not fixed)\b"
)


def issue_partial(e, asof_utc):
    last = None
    for c in (e or {}).get("comments", []):
        if c["at"] and c["at"] < asof_utc and (NEGRE.search(c["b"]) or FIXRE.search(c["b"])):
            last = c
    return bool(last and NEGRE.search(last["b"]) and not FIXRE.search(last["b"]))


def issue_fixed(e, asof_utc):
    if not e:
        return None
    if e.get("closedAt") and e["closedAt"] < asof_utc:
        return "closed %s" % e["closedAt"][:16]
    if issue_partial(e, asof_utc):
        return None
    for c in e.get("comments", []):
        if c["at"] and c["at"] < asof_utc:
            m = FIXRE.search(c["b"])
            if m:
                return "comment %s '%s'" % (c["at"][:16], m.group(0)[:50])
    return None


_ABANDONED = {}


def abandoned_ids():
    f = os.environ.get("CUTGATE_ABANDONED") or str(D / "state/main/abandoned.txt")
    if f not in _ABANDONED:
        ids = set()
        try:
            for l in Path(f).read_text(errors="replace").splitlines():
                t = l.split(None, 1)[:1]
                if t and re.fullmatch(r"[A-Za-z]\w*\d\w*(-\w+)*", t[0]) and t[0] != "OPEN":
                    ids.add(t[0])
        except OSError:
            pass
        _ABANDONED[f] = ids
    return _ABANDONED[f]


def card_corpus(asof, repo_k):
    lo, hi = (asof - WINDOW).timestamp(), asof.timestamp()
    out = []
    for p in list(WORKERS.glob("*.brief.md")) + list(SRC.glob("NL-*.md")):
        try:
            mt = p.stat().st_mtime
        except OSError:
            continue
        if not (lo <= mt < hi):
            continue
        cid = p.name[: -len(".brief.md")] if p.name.endswith(".brief.md") else p.name[:-3]
        if is_cutter(cid):
            continue
        res = WORKERS / ("%s.result" % cid)
        state = "LIVE"
        if res.exists() and res.stat().st_mtime < hi:
            last = [
                l
                for l in res.read_text(errors="replace").splitlines()
                if l.startswith(("DID ", "DIDNT "))
            ]
            state = "DIDNT" if last and last[-1].startswith("DIDNT") else "DID"
            if state == "DID" and re.search(
                r"(?i)no code change|already (fixed|on develop)|nothing to do",
                last[-1] if last else "",
            ):
                state = "DID-NOCODE"
            elif state == "DID" and re.search(r"\bnocommit\s+verdict=", last[-1] if last else ""):
                state = "ABANDONED"
        elif cid in abandoned_ids():
            state = "ABANDONED"
        out.append((cid, p, state))
    return out


_PC = {}


def _parsed(p):
    if p not in _PC:
        _PC[p] = parse_card(str(p))
    return _PC[p]


_FETCHED = set()


def tip_commits(repo_k, asof, fetch):
    r = REPOS.get(repo_k)
    if not r or not Path(r["path"]).exists():
        return None, []
    if fetch and r.get("fetch") and r["path"] not in _FETCHED:
        _FETCHED.add(r["path"])
        try:
            age = time.time() - (Path(r["path"]) / ".git" / "FETCH_HEAD").stat().st_mtime
        except OSError:
            age = None
        if age is None or age >= float(os.environ.get("CUTGATE_FETCH_MAX_AGE", "300")):
            git(r["path"], "fetch", "-q", *r["fetch"])
    tip = git(
        r["path"], "rev-list", "-1", "--before=%d" % asof.timestamp(), r["ref"]
    ).stdout.strip()
    if not tip:
        return None, []
    lg = git(
        r["path"],
        "log",
        "--no-merges",
        "--since=%d" % (asof - WINDOW).timestamp(),
        "--format=\x1e%H\x1f%B\x1f",
        "--name-only",
        tip,
    ).stdout
    cs = []
    for blk in lg.split("\x1e")[1:]:
        parts = blk.split("\x1f")
        if len(parts) < 3:
            continue
        cs.append((parts[0], parts[1], [f for f in parts[2].split("\n") if f.strip()]))
    return tip, cs


CARD_ID_RE = re.compile(r"\b((?:K|W|J)\d{4}-[A-Z0-9][A-Za-z0-9-]*|NL-[A-Z]+\d+[A-Z]?)\b")


def brief_text(cid):
    for p in (WORKERS / ("%s.brief.md" % cid), SRC / ("%s.md" % cid)):
        if p.exists():
            return p.read_text(errors="replace")
    return ""


def dupcheck(card, repo_k, asof, fetch=True, exclude=()):
    exclude = {base_id(x) for x in exclude}
    hits = []
    asof_utc = asof.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    me = base_id(card["id"])
    rround = me != (card["id"] or "")
    r = REPOS.get(repo_k, {})
    covered = {}
    my_areas = {area(f, 4) for f in card["files"] if area(f, 4)}
    for cid, p, state in card_corpus(asof, repo_k):
        if base_id(cid) == me or base_id(cid) in exclude or state in ("DIDNT", "ABANDONED"):
            continue
        oc = _parsed(p)
        if repo_of(oc) != repo_k:
            continue
        o_areas = {area(f, 4) for f in oc["files"] if area(f, 4)}
        same_area = areas_meet(my_areas, o_areas)
        both = card["issues"] & oc["issues"]
        if both and state == "LIVE":
            if my_areas and o_areas:
                if same_area:
                    hits.append(
                        (
                            "LIVE-CARD",
                            cid,
                            "same issue %s, card not finished"
                            % ",".join("#%d" % i for i in sorted(both)),
                        )
                    )
                    continue
            else:
                same_rows = row_tokens(card["title"]) & row_tokens(oc["title"])
                tok, tdet = (
                    (False, "")
                    if rround
                    else _title_similar(card["title"], oc["title"], strict=True)
                )
                if same_rows or tok:
                    why = "same row %s" % ",".join(sorted(same_rows)) if same_rows else tdet
                    hits.append(
                        (
                            "LIVE-CARD",
                            cid,
                            "same issue %s (%s), card not finished"
                            % (",".join("#%d" % i for i in sorted(both)), why),
                        )
                    )
                    continue
        if both and same_area:
            res = WORKERS / ("%s.result" % cid)
            rt = res.read_text(errors="replace")[-1500:] if res.exists() else ""
            for i in both:
                if re.search(
                    r"(?i)(closed?|fixed|already)[^.]{0,60}#%d\b|#%d\b[^.]{0,40}(closed|fixed)"
                    % (i, i),
                    rt,
                ):
                    covered.setdefault(i, "card %s (%s) closed/fixed #%d" % (cid, state, i))
        ok, det = similar(card["title"], card["files"], oc["title"], oc["files"], strict=True)
        if ok and not rround:
            hits.append(
                (
                    "LIVE-CARD" if state == "LIVE" else "RECENT-CARD",
                    cid,
                    "%s same area (%s)" % (det, state),
                )
            )
    tip, commits = tip_commits(repo_k, asof, fetch)
    code_areas = {a for a in my_areas if "." not in a.rsplit("/", 1)[-1]} or my_areas
    for sha, msg, files in commits:
        if any(base_id(c) == me or base_id(c) in exclude for c in CARD_ID_RE.findall(msg)):
            continue
        named = set(int(x) for x in re.findall(r"(?<![\w&])#(\d{1,4})\b", msg))
        c_areas = {area(f, 4) for f in files}
        for i in card["issues"] & named:
            if not code_areas or areas_meet(code_areas, c_areas):
                covered.setdefault(i, "commit %s names #%d" % (sha[:9], i))
        for cid in set(CARD_ID_RE.findall(msg)):
            if (
                base_id(cid) == me
                or base_id(cid) in exclude
                or (code_areas and not areas_meet(code_areas, c_areas))
            ):
                continue
            for i in card["issues"] & issue_refs(brief_text(cid)):
                covered.setdefault(i, "commit %s = card %s (#%d)" % (sha[:9], cid, i))
        ok, det = similar(card["title"], card["files"], msg.split("\n", 1)[0], files)
        if (
            not ok and card["files"] and not rround
        ):
            subj = stems(msg.split("\n", 1)[0])
            com = stems(card["title"]) & subj
            a3 = {area(f, 3) for f in card["files"]} & {area(f, 3) for f in files}
            if a3 and len(com) >= 4 and len(com) / max(1, len(stems(card["title"]))) >= 0.4:
                ok, det = (
                    True,
                    "title~%d/%d(%s) area3"
                    % (len(com), len(stems(card["title"])), ",".join(sorted(com))[:60]),
                )
        if ok and not rround:
            ids = [c for c in CARD_ID_RE.findall(msg) if base_id(c) != me]
            if ids and all(base_id(c) in exclude for c in ids):
                continue
            hits.append(("TIP-COMMIT", ids[0] if ids else sha[:9], "%s %s" % (sha[:9], det)))
    if card["issues"] and r.get("slug"):
        for i in sorted(card["issues"]):
            e = gh_issue(r["slug"], i)
            if (
                i in covered
                and issue_partial(e, asof_utc)
                and not (e.get("closedAt") and e["closedAt"] < asof_utc)
            ):
                del covered[i]
            if i in covered:
                continue
            f = issue_fixed(e, asof_utc)
            if f:
                covered[i] = "#%d %s" % (i, f)
    if card["issues"] and not rround and all(i in covered for i in card["issues"]):
        det = "; ".join(covered[i] for i in sorted(card["issues"]))
        orig = (CARD_ID_RE.findall(det) or re.findall(r"\b[0-9a-f]{9}\b", det) or ["issue"])[0]
        hits.append(("ISSUE-FIXED", orig, det[:240]))
    if tip and card["evidence"]:
        for ev in card["evidence"]:
            g = git(r["path"], "grep", "-q", "-F", "-e", ev, tip)
            if g.returncode == 0:
                hits.append(("EVIDENCE", tip[:9], "'%s' already on tip" % ev[:60]))
    return hits


def parse_asof(s):
    if not s:
        return datetime.now(timezone.utc)
    d = datetime.fromisoformat(s)
    if d.tzinfo is None:
        d = d.astimezone()
    return d


def cmd_dupcheck(a):
    card = parse_card(a.card)
    if a.id:
        card["id"] = a.id
    rk = repo_of(card, a.repo)
    if not rk:
        print("OK %s (no product repo: dedupe n/a)" % card["id"])
        return 0
    asof = parse_asof(a.asof)
    hits = dupcheck(card, rk, asof, fetch=not a.no_fetch, exclude=round_siblings(card, asof))
    if a.json:
        print(json.dumps({"id": card["id"], "repo": rk, "hits": hits}))
    if hits:
        s, o, d = hits[0]
        print("WHY:DUP %s original=%s %s: %s" % (card["id"], o, s, d))
        for h in hits[1:4]:
            print("  also %s original=%s %s" % h)
        return 3
    if not a.json:
        print(
            "OK %s repo=%s issues=%s"
            % (card["id"], rk, ",".join("#%d" % i for i in sorted(card["issues"])) or "-")
        )
    return 0


def cmd_modelcheck(a):
    text = Path(a.brief).read_text(errors="replace") if a.brief and Path(a.brief).exists() else ""
    if is_cutter(a.id, text) and model_rank(a.model) < RANK[CUTTER_MODEL_MIN]:
        print(
            "REFUSED %s WHY:MODEL cutter cards run on %s or higher (got %s)"
            % (a.id, CUTTER_MODEL_MIN, a.model)
        )
        return 8
    if is_orchestrator(a.id, text):
        if "fable" not in (a.model or "").lower():
            print(
                "REFUSED %s WHY:MODEL the work orchestrator runs on fable only (got %s)"
                % (a.id, a.model)
            )
            return 8
        ok, t = trigger_state(projects=brief_projects(text))
        if not ok:
            print("REFUSED %s WHY:NOTRIGGER %s" % (a.id, t))
            return 5
    if is_cutter(a.id, text):
        ok, t = trigger_state(projects=brief_projects(text))
        if not ok:
            print("REFUSED %s WHY:NOTRIGGER %s" % (a.id, t))
            return 5
    return 0


MAX_TRIGGER_H = 168


def trigger_paths():
    f = Path(os.environ.get("CUT_TRIGGER_FILE", D / "state/main/CUT-TRIGGER"))
    o = Path(os.environ.get("CUT_TRIGGER_ORDERS", D / "private/orders"))
    return f, o


def norm_projects(v):
    return sorted({x.strip().lower() for x in re.split(r"[\s,;]+", v or "") if x.strip()})


def brief_projects(text):
    out = []
    for m in re.finditer(r"(?mi)^PROJECTS?:\s*(.+)$", text or ""):
        out += norm_projects(m.group(1))
    return sorted(set(out))


def trigger_state(now=None, projects=None):
    ok, t = _trigger_state(now)
    want = norm_projects(",".join(projects or []))
    if not ok or not want:
        return ok, t
    f, _ = trigger_paths()
    kv = dict(
        l.split("=", 1)
        for l in f.read_text(errors="replace").splitlines()
        if "=" in l and not l.startswith("#")
    )
    if "projects" not in kv:
        return True, t + " (legacy trigger without projects=: not project-scoped)"
    have = norm_projects(kv["projects"])
    out = [p for p in want if p not in have]
    if out:
        return (
            False,
            "trigger covers projects %s, not %s (only the projects named in the trigger)"
            % (
                ",".join(have) or "-",
                ",".join(out),
            ),
        )
    return True, t + " projects=" + ",".join(have)


def _trigger_state(now=None):
    now = time.time() if now is None else now
    f, orders = trigger_paths()
    if not f.exists():
        return (
            False,
            "no %s (cutting only on trigger; MAIN: cut-trigger <order> <hours>)"
            % f,
        )
    kv = dict(
        l.split("=", 1)
        for l in f.read_text(errors="replace").splitlines()
        if "=" in l and not l.startswith("#")
    )
    order = kv.get("order", "").strip()
    op = Path(order) if order.startswith("/") else D / order
    try:
        inside = op.resolve().is_relative_to(orders.resolve())
    except Exception:
        inside = False
    if not order or not inside or not op.is_file():
        return False, "trigger order '%s' is not an existing file in %s" % (order, orders)
    try:
        exp = int(kv.get("expires", "0"))
    except ValueError:
        exp = 0
    if exp <= now:
        return False, "trigger expired %s (order %s)" % (
            datetime.fromtimestamp(exp).strftime("%F %T") if exp else "?",
            op.name,
        )
    return True, "order=%s expires=%s" % (op.name, datetime.fromtimestamp(exp).strftime("%F %T"))


def cmd_trigger_check(a):
    ok, t = trigger_state(projects=a.project)
    print(("OK trigger %s" if ok else "REFUSED WHY:NOTRIGGER %s") % t)
    return 0 if ok else 5


def cmd_trigger_set(a):
    f, orders = trigger_paths()
    op = Path(a.order).expanduser()
    op = op if op.is_absolute() else (D / op if (D / op).exists() else Path.cwd() / op)
    try:
        inside = op.resolve().is_relative_to(orders.resolve())
    except Exception:
        inside = False
    if not inside or not op.is_file():
        print("REFUSED trigger-set: '%s' is not an existing owner order in %s" % (a.order, orders))
        return 2
    projs = norm_projects(a.projects)
    if not projs:
        print(
            "REFUSED trigger-set: name the projects the owner triggered, e.g. examplelib,exampledb"
        )
        return 2
    if not (0 < a.hours <= MAX_TRIGGER_H):
        print("REFUSED trigger-set: hours must be 0 < h <= %d" % MAX_TRIGGER_H)
        return 2
    now = int(time.time())
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(
        "# owner cut trigger (cutgate.py / bin/main-ops/cut-trigger). Cutting paths refuse without it.\n"
        "order=%s\nset=%d\nhours=%g\nexpires=%d\nprojects=%s\n"
        % (op.resolve(), now, a.hours, now + int(a.hours * 3600), ",".join(projs))
    )
    a.project = None
    return cmd_trigger_check(a)


def cmd_trigger_clear(a):
    f, _ = trigger_paths()
    f.unlink(missing_ok=True)
    print("OK trigger cleared")
    return 0


MAX_CARD_FILES = 8


def card_files(text):
    fs = []
    for m in re.finditer(r"(?m)^\s*FILES:(.*)$", text or ""):
        for tok in files_spec.parse(re.sub(r"[;()`'\"]+", " ", m.group(1))):
            tok = clean_path(tok)
            if (
                tok
                and tok.upper() != "NEW"
                and not tok.startswith("http")
                and ("/" in tok or "." in tok)
            ):
                fs.append(tok)
    return list(dict.fromkeys(fs))


def _card_repo_raw(text, fallback=""):
    m = re.search(r"(?m)^(?:REPO:?|WORKTREE:\s*card-worktree)\s+(\S+)", text or "")
    return (m.group(1) if m else fallback or "").rstrip("/.,;")


def resolve_repo(raw):
    raw = (raw or "").rstrip("/.,;")
    if not raw:
        return None, None, None
    if raw in REPOS:
        cfg = REPOS[raw]
        return raw, cfg["path"], cfg["ref"]
    for k, cfg in REPOS.items():
        if cfg.get("path", "").rstrip("/") == raw:
            return k, cfg["path"], cfg["ref"]
    base = os.path.basename(raw)
    if base:
        for k, cfg in REPOS.items():
            if base == k or base == os.path.basename(cfg.get("path", "").rstrip("/")):
                return k, cfg["path"], cfg["ref"]
        for k, cfg in REPOS.items():
            if base in (cfg.get("match") or ()):
                return k, cfg["path"], cfg["ref"]
    p = Path(raw)
    if p.is_dir() and git(str(p), "rev-parse", "--git-dir").returncode == 0:
        return raw, str(p), "HEAD"
    return None, None, None


def card_repo(text, fallback=""):
    r = _card_repo_raw(text, fallback)
    if not r:
        return ""
    k, _, _ = resolve_repo(r)
    if k and k in REPOS:
        return k
    return os.path.basename(r)


def files_meet(a, b):
    import fnmatch

    a, b = a.rstrip("/"), b.rstrip("/")
    return (
        a == b
        or b.startswith(a + "/")
        or a.startswith(b + "/")
        or fnmatch.fnmatch(a, b)
        or fnmatch.fnmatch(b, a)
    )


def round_cards(args):
    out = []
    for arg in args:
        p = Path(arg)
        if p.suffix == ".tsv":
            hdr = None
            for line in p.read_text(errors="replace").splitlines():
                cols = line.split("\t")
                if hdr is None:
                    hdr = [c.strip().lower() for c in cols]
                    continue
                if len(cols) < 2:
                    continue
                row = dict(zip(hdr, cols))
                cid = row.get("id", "").strip()
                if not cid:
                    continue
                t = brief_text(cid)
                if not t:
                    print(
                        "WARN %s: no brief (state/workers/%s.brief.md): FILES unknown" % (cid, cid)
                    )
                lane = row.get("parallel-lane") or row.get("lane") or cid
                cwd = (row.get("cwd") or "").split()
                deps = row.get("depends", "") + " " + " ".join(re.findall(r"(?m)^DEPENDS:(.*)$", t))
                out.append((cid, lane.strip(), card_repo(t, cwd[-1] if cwd else ""), t, deps))
        else:
            t = p.read_text(errors="replace")
            m = re.search(r"^#\s*(\S+)", t)
            cid = m.group(1) if m else p.stem.replace(".brief", "")
            lm = re.search(r"(?m)^LANE:\s*(\S+)", t)
            deps = " ".join(re.findall(r"(?m)^DEPENDS:(.*)$", t))
            out.append((cid, lm.group(1) if lm else cid, card_repo(t), t, deps))
    return out


DATASAFE_RX = re.compile(
    r"(?i)\b(backups?|restor(?:e|es|ing)|retention|delet(?:e|es|ing|ion)|prun(?:e|es|ing)|migrat(?:e|es|ing|ion|ions)|compact(?:s|ing|ion)?)\b"
)


def datasafe_missing(text):
    lines = (text or "").splitlines()
    title = next((l for l in lines if l.startswith("# ")), "")
    task = [l for l in lines if re.match(r"^\s*(TASK|GOAL|FILES):", l)]
    body = "\n".join([title] + task).replace("/", " ").replace("_", " ").replace("-", " ")
    if not DATASAFE_RX.search(body):
        return None
    m = re.search(r"(?m)^\s*DATASAFE:(.*)$", text or "")
    got = set(re.findall(r"\bP([1-4])\b\s+\S", m.group(1))) if m else set()
    miss = ["P%d" % i for i in range(1, 5) if str(i) not in got]
    return miss or None


def closed_ids():
    f = os.environ.get("CUTGATE_LEDGER") or str(D / "state/cards/LEDGER.tsv")
    try:
        lines = Path(f).read_text(errors="replace").splitlines()
    except OSError:
        return set()
    state = {c[0]: c[1] for c in (l.split("\t") for l in lines) if len(c) > 1}
    return {i for i, s in state.items() if s in ("LANDED", "DONE", "ABANDONED")}


def roundcheck(cards, max_files=MAX_CARD_FILES):
    overlaps, oversize = [], []
    fl = [(cid, lane, repo, card_files(t), t) for cid, lane, repo, t, _ in cards]
    ids = [c[0] for c in cards]
    before = {c: set() for c in ids}
    last = {}
    for cid, lane, _r, _t, deps in cards:
        before[cid] |= {d for d in re.split(r"[\s,;]+", deps or "") if d in before and d != cid}
        if lane in last:
            before[cid].add(last[lane])
        last[lane] = cid
    for _ in ids:
        grew = False
        for c in ids:
            add = set().union(*(before[d] for d in before[c])) - before[c] if before[c] else set()
            if add:
                before[c] |= add
                grew = True
        if not grew:
            break
    for cid, lane, repo, fs, t in fl:
        if len(fs) > max_files and not re.search(r"(?m)^SIZE:\s*\S", t):
            oversize.append(
                "%s names %d FILES > %d (split it or add `SIZE: <owner reason>`)"
                % (cid, len(fs), max_files)
            )
    datasafe = []
    for cid, lane, repo, fs, t in fl:
        miss = datasafe_missing(t)
        if miss:
            datasafe.append(
                "%s touches backup/restore/retention/delete/prune/migrate/compact: missing %s in `DATASAFE: P1 <test> | P2 <test> | P3 <test|n/a: why> | P4 <test|n/a: why>`"
                % (cid, " ".join(miss))
            )
    roundcheck.datasafe = datasafe
    closed = closed_ids()
    for i in range(len(fl)):
        for j in range(i + 1, len(fl)):
            a, b = fl[i], fl[j]
            if (
                a[1] == b[1]
                or (a[2] and b[2] and a[2] != b[2])
                or a[0] in before[b[0]]
                or b[0] in before[a[0]]
                or a[0] in closed
                or b[0] in closed
            ):
                continue
            hit = sorted({x for x in a[3] for y in b[3] if files_meet(x, y)})
            if hit:
                overlaps.append(
                    "%s (lane %s) and %s (lane %s) share %s (overlapping cards go in one queue)"
                    % (a[0], a[1], b[0], b[1], " ".join(hit[:4]))
                )
    return overlaps, oversize


def launch_ids(path):
    ids, id_col = [], None
    try:
        lines = Path(path).read_text(errors="replace").splitlines()
    except OSError:
        return ids
    for line in lines:
        cols = line.split("\t")
        if id_col is None:
            hdr = [c.strip().lower() for c in cols]
            id_col = hdr.index("id") if "id" in hdr else 1
            continue
        if len(cols) > id_col:
            cid = cols[id_col].strip()
            if cid:
                ids.append(cid)
    return ids


def rounds_of(cid, days=14):
    out, cut = [], time.time() - days * 86400
    for p in sorted(Path(os.environ.get("CUTGATE_OUT", D / "state/out")).glob("*/LAUNCH.tsv")):
        try:
            if p.stat().st_mtime < cut:
                continue
            if cid in launch_ids(p):
                out.append(p)
        except OSError:
            pass
    return out


CUT_BY_RE = re.compile(r"(?i)\bcut by\s+([A-Z]{1,4}\d{1,4}-[A-Za-z0-9-]+)\b")


def cut_by_of(text):
    m = CUT_BY_RE.search(text or "")
    return m.group(1).upper() if m else ""


def round_siblings(card, asof=None):
    sibs = set()
    cid = card.get("id") or ""
    if cid:
        for q in {cid, base_id(cid)} - {""}:
            for lp in rounds_of(q):
                sibs.update(launch_ids(lp))
    cutter = cut_by_of(card.get("text", ""))
    if cutter:
        now = asof or datetime.now(timezone.utc)
        lo, hi = (now - WINDOW).timestamp(), now.timestamp()
        for p in WORKERS.glob("*.brief.md"):
            try:
                mt = p.stat().st_mtime
            except OSError:
                continue
            if not (lo <= mt <= hi + 60):
                continue
            if cut_by_of(_parsed(p)["text"]) == cutter:
                sibs.add(p.name[: -len(".brief.md")])
    return sibs


def services_refusal(cid, text):
    if os.environ.get("SERVICES_OK"):
        return None
    if not re.search(r"(?m)^REPO\s+shopapp\b", text):
        return None
    test = _line(text, "TEST") or ""
    needs = re.search(r"apps/core.*cargo\s+test|TEST_POSTGRES_URL|DATABASE_URL", test)
    if needs and not re.search(r"(?m)^SERVICES:\s*postgres\b", text):
        return (
            "REFUSED WHY:SERVICES %s: TEST needs postgres (cargo test in apps/core / TEST_POSTGRES_URL / DATABASE_URL) "
            "but the brief has no `SERVICES: postgres` line (override SERVICES_OK=<reason>)" % cid
        )
    return None


def _bun_test_form(d):
    default = "bun test --timeout 600000 ./<file>.test.mjs"
    try:
        for y in sorted((d / ".github" / "workflows").glob("*.y*ml")):
            for l in y.read_text(errors="replace").splitlines():
                m = re.search(r"\bbun test\b([^\n#|&;]*)", l)
                if m:
                    flags = [
                        w for w in m.group(1).split() if w.startswith("-") or re.match(r"^\d+$", w)
                    ]
                    return ("bun test %s ./<file>.test.mjs" % " ".join(flags)).replace("  ", " ")
    except OSError:
        pass
    return default


def runner_refusal(cid, text):
    if os.environ.get("ROUND_OK"):
        return None
    raw = _card_repo_raw(text)
    if not raw:
        return None
    _, path, _ = resolve_repo(raw)
    d = Path(path or raw)
    if not d.is_dir():
        return None
    bun = (d / "bun.lock").exists() or (d / "bun.lockb").exists()
    if not bun:
        try:
            ag = (d / "AGENTS.md").read_text(errors="replace")
            bun = bool(
                re.search(
                    r"(?i)\bbunx?\b\s*(test|run|install|x)\b|\bbunx\b|runner[^\n]{0,40}\bbun\b|\bbun\b[^\n]{0,40}runner",
                    ag,
                )
            )
        except OSError:
            pass
    if not bun:
        return None
    bad = re.compile(r"(?:^|[\s;&|`(])(node\s+--test|npm|npx|pnpm|yarn)(?=\s|$)")
    for key in ("TEST", "ACCEPT"):
        m = bad.search(_line(text, key) or "")
        if m:
            return (
                "REFUSED WHY:RUNNER %s: repo uses bun; use bun test / bunx, e.g. `%s` (%s line calls `%s`; override ROUND_OK=<reason>)"
                % (cid, _bun_test_form(d), key, m.group(1))
            )
    return None


def card_group(cid, text=""):
    m = re.search(r"(?m)^GROUP:[ \t]*(\S+)", text or "")
    if m:
        return m.group(1)
    g = re.sub(r"(?:-(?:R|MF|AF|AC|ACI|AJ)\d+|-JUDGE)+$", "", cid)
    m = re.match(r"^([^-]+-[A-Za-z]+)\d", g)
    return m.group(1) if m else g


HELD_NEVER = r"-JUDGE$|-AJ\d+$|-(?:R|MF|AF|AC|ACI)\d+$|^J\d"
PIPE_NAMES = {}
PIPE_AGE_S = 14 * 86400


class PipeUnreadable(Exception):
    pass


def pipe_name(repo):
    base = os.path.basename(repo)
    return PIPE_NAMES.get(base, base)


def pipe_rows(root):
    try:
        text = (Path(root) / "state/rules/FLOW.tsv").read_text(errors="replace")
    except OSError as e:
        return {}, ["state/rules/FLOW.tsv cannot be read (%s): no limit" % type(e).__name__]
    rows, bad = {}, []
    for no, line in enumerate(text.splitlines(), 1):
        if not line.strip() or line.startswith("#"):
            continue
        f = [x.strip() for x in line.split("\t")]
        if len(f) < 4 or not f[0].startswith("/") or not (f[2].isdigit() and f[3].isdigit()):
            bad.append(
                "FLOW.tsv line %d is broken, no limit for that row: %s" % (no, " ".join(f)[:80])
            )
            continue
        rows[f[0].rstrip("/")] = (int(f[2]), int(f[3]))
    return rows, bad


def pipe_repo(path, rows):
    path = (path or "").rstrip("/")
    while path.startswith("/") and path != "/":
        if path in rows:
            return path
        if os.path.exists(path + "/.git"):
            return None
        path = os.path.dirname(path)
    return None


def pipe_card_repo(cid, workers, root):
    cids = [cid]
    base = re.sub(r"-(?:AF|R|AC|ACI|AJ|MF)\d+$", "", cid or "")
    if base and base != cid:
        cids.append(base)
        if base.startswith("J") and len(base) > 1 and base[1].isdigit():
            cids.append("W" + base[1:])
    for one in cids:
        for p in (
            Path(workers) / (one + ".brief.md"),
            Path(root) / "state/jobs/prompts/src" / (one + ".md"),
        ):
            try:
                m = re.search(r"(?m)^REPO:[ \t]*(\S+)", p.read_text(errors="replace"))
            except OSError:
                continue
            if m:
                return m.group(1)
    return ""


def pipe_records(root, end):
    cache_path = Path(root) / "state/out/flow/pipe-cache.json"
    try:
        old = json.loads(cache_path.read_text())
    except (OSError, ValueError):
        old = {}
    new, todo, broken = {}, [], []
    try:
        with os.scandir(Path(root) / "state/autoland") as it:
            for e in it:
                if not e.name.endswith(".json"):
                    continue
                st = e.stat()
                have = old.get(e.name[:-5])
                if have and have[0] == st.st_mtime_ns:
                    new[e.name[:-5]] = have
                else:
                    todo.append((e.name[:-5], e.path, st))
    except FileNotFoundError:
        pass
    except OSError as e:
        raise PipeUnreadable("state/autoland cannot be read (%s)" % type(e).__name__)

    def one(path):
        with open(path, "rb") as f:
            j = json.loads(f.read())
        if j.get("did") and not j.get("end"):
            return str(j.get("repo") or "").rstrip("/")
        return ""

    late = 0
    if todo:
        from concurrent.futures import ThreadPoolExecutor, wait

        todo.sort(key=lambda x: -x[2].st_mtime)
        pool = ThreadPoolExecutor(16)
        jobs = {pool.submit(one, path): (cid, st) for cid, path, st in todo}
        done, left = wait(jobs, timeout=max(0, end - time.monotonic()))
        pool.shutdown(wait=False, cancel_futures=True)
        late = len(left)
        for job in done:
            cid, st = jobs[job]
            try:
                new[cid] = [st.st_mtime_ns, job.result()]
            except FileNotFoundError:
                continue
            except (OSError, ValueError, AttributeError):
                if time.time() - st.st_mtime < PIPE_AGE_S:
                    broken.append(cid)
                else:
                    new[cid] = [st.st_mtime_ns, ""]
    if new != old:
        try:
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = cache_path.with_name("pipe-cache.%d.tmp" % os.getpid())
            tmp.write_text(json.dumps(new))
            tmp.replace(cache_path)
        except OSError:
            pass
    if broken:
        raise PipeUnreadable("broken autoland record %s" % " ".join(sorted(broken)[:3]))
    if late:
        raise PipeUnreadable("%d autoland records not read in time (kept what was read)" % late)
    return {cid: v[1] for cid, v in new.items()}


def pipe_hand(repo, records, workers, end, skip):

    def git(*args):
        try:
            return subprocess.run(
                ["git", "-C", repo, *args],
                capture_output=True,
                text=True,
                timeout=max(0.05, end - time.monotonic()),
            )
        except (OSError, subprocess.TimeoutExpired):
            raise PipeUnreadable("git in %s does not answer" % repo)

    r = git(
        "for-each-ref", "--format=%(refname) %(objectname)", "--no-merged=main", "refs/heads/card/"
    )
    if r.returncode:
        raise PipeUnreadable("git cannot list the card branches of %s" % repo)
    n = 0
    for line in r.stdout.splitlines():
        ref, _, tip = line.partition(" ")
        cid = ref[len("refs/heads/card/") :]
        if cid == skip or cid in records:
            continue
        path = Path(workers) / (cid + ".result")
        try:
            if time.time() - path.stat().st_mtime > PIPE_AGE_S:
                continue
            m = re.search(r"(?m)^DID\s.*?\bsha=([0-9a-f]{7,40})", path.read_text(errors="replace"))
        except OSError:
            continue
        if m and (
            tip.startswith(m.group(1))
            or git("merge-base", "--is-ancestor", m.group(1), "main").returncode != 0
        ):
            n += 1
    return n


def pipe_units(systemctl):
    try:
        r = subprocess.run(
            [
                systemctl,
                "--user",
                "list-units",
                "--plain",
                "--no-legend",
                "--state=active",
                "mdaai-w-*",
            ],
            capture_output=True,
            text=True,
            timeout=1.5,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if r.returncode:
        return None
    return [
        x.split()[0].removeprefix("mdaai-w-").removesuffix(".service")
        for x in r.stdout.splitlines()
        if x.split()
    ]


def pipe_counts(root, rows, repos, ids, workers, deadline, skip=""):
    end = time.monotonic() + deadline
    notes, out, records = [], {}, None
    try:
        records = pipe_records(root, end)
    except PipeUnreadable as e:
        notes.append(str(e))
    merged_by_autoland = {str(root).rstrip("/")}
    try:
        for line in (
            (Path(root) / "state/main/live-repos.tsv").read_text(errors="replace").splitlines()
        ):
            if line and not line.startswith("#"):
                merged_by_autoland.add(line.split("\t")[0].rstrip("/"))
    except OSError:
        pass
    builders = None
    if ids is None:
        notes.append("running workers cannot be listed")
    else:
        builders = [
            pipe_repo(pipe_card_repo(i, workers, root), rows)
            for i in ids
            if i != skip and not re.search(HELD_NEVER, i)
        ]
    for repo in repos:
        finished = None
        if not os.path.isdir(repo):
            notes.append("repo %s is gone" % repo)
            out[repo] = (None, None)
            continue
        if records is not None:
            finished = sum(
                1
                for cid, r in records.items()
                if r
                and cid != skip
                and not re.search(r"^J\d{4}-|^NL-", cid)
                and pipe_repo(r, rows) == repo
            )
            if repo not in merged_by_autoland:
                try:
                    finished += pipe_hand(repo, records, workers, end, skip)
                except PipeUnreadable as e:
                    notes.append(str(e))
                    finished = None
        out[repo] = (finished, None if builders is None else builders.count(repo))
    return out, notes


def pipe_warn(root, msg):
    import fcntl

    root = Path(root)
    try:
        (root / "state/inbox").mkdir(parents=True, exist_ok=True)
        (root / "state/out/flow").mkdir(parents=True, exist_ok=True)
        with open(root / "state/inbox/.bg.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            said = root / "state/out/flow/pipe-said.txt"
            key = "%s\t%s" % (time.strftime("%Y-%m-%d"), re.sub(r"^\d+ ", "", msg))
            seen = said.read_text().splitlines() if said.exists() else []
            if key in seen:
                return
            said.write_text("".join(x + "\n" for x in seen[-200:] + [key]))
            with open(root / "state/inbox/inbox.tsv", "a") as f:
                f.write(
                    "\t".join(
                        [
                            time.strftime("%Y-%m-%d %H:%M:%S"),
                            "bg",
                            "PIPE-GATE",
                            "ALARM",
                            "-",
                            ("WHY:PIPECOUNT " + msg)[:600],
                            "state/rules/FLOW.tsv",
                        ]
                    )
                    + "\n"
                )
    except OSError:
        pass
    print("WARN pipe: %s" % msg, file=sys.stderr)


def pipe_refusal(cid):
    if os.environ.get("LOAD_OK") or re.search(HELD_NEVER, cid or ""):
        return ""
    if (
        "CUTGATE_WORKERS" in os.environ or "CARD_WORKTREE_BASE" in os.environ
    ) and "PIPE_ROOT" not in os.environ:
        return ""
    root = Path(os.environ.get("PIPE_ROOT") or D)
    try:
        brief = (WORKERS / ("%s.brief.md" % cid)).read_text(errors="replace")
    except OSError:
        brief = ""
    if re.search(r"(?m)^PIPE:[ \t]*free[ \t]+\S", brief):
        return ""
    try:
        rows, bad = pipe_rows(root)
        for msg in bad:
            pipe_warn(root, msg)
        repo = pipe_repo(pipe_card_repo(cid, WORKERS, root), rows)
        if not repo:
            return ""
        ids = pipe_units(os.environ.get("PIPE_SYSTEMCTL") or "systemctl")
        counts, notes = pipe_counts(
            root,
            rows,
            [repo],
            ids,
            WORKERS,
            float(os.environ.get("PIPE_DEADLINE") or 1.7),
            skip=cid,
        )
        for msg in notes:
            pipe_warn(root, msg)
    except Exception as e:
        pipe_warn(root, "the count failed for %s: %r" % (cid, e))
        return ""
    finished, running = counts[repo]
    q, limit = rows[repo]
    if finished is not None and finished >= q:
        return "WHY:LOAD pipe %s: %d finished and not merged (limit %d)" % (
            pipe_name(repo),
            finished,
            q,
        )
    if running is not None and running >= limit:
        return "WHY:LOAD pipe %s: %d builders (limit %d)" % (pipe_name(repo), running, limit)
    return ""


SUITE_WHY = "WHY:SUITE the train runs the suite: name one test file or one package"
SUITE_READS = r"(grep|rg|echo|printf|sed|cat|ls|git|test|\[)(\s|$)|(ba|z)?sh\s+-n\s"


def suite_refusal(cid, text, command=None):
    if (
        "CUTGATE_WORKERS" in os.environ or "CARD_WORKTREE_BASE" in os.environ
    ) and "PIPE_ROOT" not in os.environ:
        return ""
    cid, text = cid or "", text or ""
    if re.search(HELD_NEVER, cid) or is_helper_id(cid) or is_helper_role(text):
        return ""
    if re.search(r"(?m)^SUITE:[ \t]*\S", text):
        return ""
    m = re.search(r"(?m)^REPO:[ \t]*([^\s;]+)", text)
    if not m:
        return ""
    root = Path(os.environ.get("PIPE_ROOT") or D)
    try:
        flow = (root / "state/rules/FLOW.tsv").read_text(errors="replace")
        listed = (root / "state/rules/SUITE-PATTERNS.tsv").read_text(errors="replace")
    except OSError:
        return ""
    trains = {}
    for line in flow.splitlines():
        f = [x.strip() for x in line.split("\t")]
        if f[0].startswith("/"):
            trains[f[0].rstrip("/")] = len(f) > 5 and bool(f[5])
    repo = pipe_repo(m[1], trains)
    if not repo or not trains[repo]:
        return ""
    patterns = [
        f[1]
        for f in (x.split("\t") for x in listed.splitlines() if not x.startswith("#"))
        if len(f) == 2 and f[0].rstrip("/") == repo
    ]
    lines = re.findall(r"(?m)^TEST:[ \t]*(.*)$", text) if command is None else [command]
    for line in lines:
        for part in re.split(r"&&|\|\||;|\||\n", line):
            part = part.strip()
            if not re.match(SUITE_READS, part) and any(re.search(p, part) for p in patterns):
                return "%s (suite command: %s)" % (SUITE_WHY, part[:120])
    return ""


def load_refusal(cid):
    if os.environ.get("LOAD_OK") or re.search(HELD_NEVER, cid or ""):
        return ""
    if (
        "CUTGATE_WORKERS" in os.environ or "CARD_WORKTREE_BASE" in os.environ
    ) and "PLACE_FAKE_LOCAL" not in os.environ:
        return ""
    try:
        r = subprocess.run(
            [
                sys.executable,
                "-I",
                str(Path(__file__).resolve().parent / "place-run"),
                "guard",
                "--wait",
                os.environ.get("LOADGUARD_WAIT", "60"),
            ],
            capture_output=True,
            text=True,
        )
    except (subprocess.SubprocessError, OSError):
        return ""
    return r.stdout.strip() if r.returncode == 75 else ""


AUTOLAND = Path(os.environ.get("CUTGATE_AUTOLAND", D / "state/autoland"))


def _records():
    out = {}
    for n in os.listdir(AUTOLAND) if AUTOLAND.exists() else []:
        if not n.endswith(".json"):
            continue
        try:
            r = json.loads((AUTOLAND / n).read_text())
            out[n[:-5]] = r if isinstance(r, dict) else None
        except (OSError, ValueError):
            out[n[:-5]] = None
    return out


def _latest_state(cid):
    f = os.environ.get("CUTGATE_LEDGER") or str(D / "state/cards/LEDGER.tsv")
    try:
        lines = Path(f).read_text(errors="replace").splitlines()
    except OSError:
        return ""
    return {c[0]: c[1] for c in (l.split("\t") for l in lines) if len(c) > 1}.get(cid, "")


def _has_did(cid):
    for d in (WORKERS, WORKERS.parent / "jobs"):
        try:
            text = (d / (cid + ".result")).read_text(errors="replace")
        except FileNotFoundError:
            continue
        last = [x for x in text.splitlines() if x.strip()][-1:]
        if last and last[0].startswith("DID "):
            return True
    return False


def _own_work(path, texts):

    def out(*args):
        r = git(path, "--no-optional-locks", *args)
        if r.returncode != 0:
            raise OSError("git %s: %s" % (args[0], r.stderr.strip()[:200]))
        return r.stdout.strip()

    if not (Path(path) / ".git").exists():
        raise OSError("no .git")
    if out("status", "--porcelain"):
        return True
    names = ["main", "develop", "origin/main", "origin/develop"]
    for text in texts:
        for line in re.findall(r"(?m)^(?:WORKTREE|BASE):(.*)$", text):
            names += re.findall(r"\b(?:base|from)[: ]+([\w./-]*[\w-])", line)
        names += re.findall(r"(?m)^base=(\S+)$", text)
    head = (
        out("symbolic-ref", "-q", "--short", "HEAD")
        if git(path, "symbolic-ref", "-q", "HEAD").returncode == 0
        else ""
    )
    bases = [
        n
        for n in dict.fromkeys(names)
        if n not in ("HEAD", head)
        and git(path, "rev-parse", "-q", "--verify", n + "^{commit}").returncode == 0
    ]
    if not bases:
        raise OSError("no base")
    return out("rev-list", "--count", "HEAD", "--not", *bases) != "0"


def tree_waits(path, branch, brief):
    import wtcap_lib

    try:
        cids = dict.fromkeys([os.path.basename(str(path)), wtcap_lib.card_id(path, branch)])
        records = _records()
        real = os.path.realpath(str(path))
        for rid, r in records.items():
            mine = rid in cids or bool(r and r.get("wt") and os.path.realpath(str(r["wt"])) == real)
            if mine and (r is None or r.get("step") != "done"):
                return "record %s %s" % (
                    rid,
                    "not readable" if r is None else "at step %s" % r.get("step"),
                )
        texts, open_cards = [], False
        for cid in cids:
            r = records.get(cid) or {}
            state = _latest_state(cid)
            if (
                r.get("end") in ("LANDED", "SELF-LANDED", "ABANDONED")
                or state in ("LANDED", "ABANDONED")
                or cid in abandoned_ids()
            ):
                continue
            if _has_did(cid):
                return "%s is DID and not landed" % cid
            open_cards = True
            texts.append(brief(cid))
            if r.get("base"):
                texts.append("base=%s" % r["base"])
        if open_cards and _own_work(str(path), texts):
            return "work of its own"
        return ""
    except OSError as e:
        return "not readable: %s" % e


def cmd_treeguard(a):
    why = load_refusal(a.id)
    if why:
        print("HELD %s %s (override LOAD_OK=<reason>)" % (a.id, why))
        return 9
    if os.environ.get("NEW_TREE_OK") or (
        "CARD_WORKTREE_BASE" in os.environ and not os.environ.get("TREEGUARD_TEST")
    ):
        return 0
    import wtcap_lib

    def brief(cid):
        try:
            return (WORKERS / ("%s.brief.md" % cid)).read_text(errors="replace")
        except OSError:
            return ""

    g = card_group(a.id, brief(a.id))
    for path, branch in wtcap_lib.worktrees(a.repo):
        cid = os.path.basename(str(path))
        if cid == a.id or card_group(cid, brief(cid)) != g:
            continue
        if not tree_waits(path, branch, brief) and not wtcap_lib.inuse(path):
            print(
                "REFUSED %s WHY:TREE-REUSE a free tree of the same group %s exists: %s. Launch the card in that tree "
                "(claude-worker.sh gives it its own branch card/%s there) instead of a new one; a truly separate tree: "
                "NEW_TREE_OK=<reason>" % (a.id, g, path, a.id)
            )
            return 11
    return 0


def cmd_launchcheck(a):
    why = pipe_refusal(a.id) or load_refusal(a.id)
    if why:
        print("HELD %s %s (override LOAD_OK=<reason>)" % (a.id, why))
        return 9
    rc = 0
    bp = WORKERS / ("%s.brief.md" % a.id)
    if bp.exists():
        text = bp.read_text(errors="replace")
        fr = files_refusal(a.id, text)
        if fr:
            print(fr)
            rc = 8
        fp = fullpar_filter_refusal(text)
        if fp:
            print("REFUSED %s WHY:FULLPAR-FILTER %s" % (a.id, fp))
            rc = rc or 10
        tl = testline_refusal(text)
        if tl:
            print(
                "REFUSED %s WHY:TESTLINE TEST must be a runnable shell command: %s"
                % (a.id, tl)
            )
            rc = rc or 10
        sr = services_refusal(a.id, text)
        if sr:
            print(sr)
            rc = rc or 9
        rr = runner_refusal(a.id, text)
        if rr:
            print(rr)
            rc = rc or 12
        if not os.environ.get("TESTSCRIPT_OK"):
            tsr = testscript_refusal(text)
            if tsr:
                print("REFUSED %s WHY:TESTCMD %s" % (a.id, tsr))
                rc = rc or 10
        tn = testcount_refusal(text)
        if tn:
            print("REFUSED %s WHY:TEST %s" % (a.id, tn))
            rc = rc or 10
        ts = testsyntax_refusal(text)
        if ts:
            print("REFUSED %s WHY:TEST %s" % (a.id, ts))
            rc = rc or 10
        pg = pgtest_refusal(text)
        if pg:
            print("REFUSED %s WHY:PGTEST %s" % (a.id, pg))
            rc = rc or 10
        su = suite_refusal(a.id, text)
        if su:
            print("REFUSED %s %s" % (a.id, su))
            rc = rc or 10
        cl = cutter_lastline_refusal(a.id, text)
        if cl:
            print("REFUSED %s WHY:CUTLINE %s" % (a.id, cl))
            rc = rc or 11
        for w_ in hold_line_warns(text):
            print("WARN %s %s" % (a.id, w_))
        if not rc and not os.environ.get("TESTNEIGHBOR_OK"):
            try:
                for r_ in testneighbor_refusals(a.id, text):
                    print("WARN %s TESTNEIGHBOR %s" % (a.id, r_))
            except Exception as e:
                print("WARN %s testneighbors error: %s" % (a.id, str(e)[:120]))
        if not rc and not os.environ.get("FILESNEIGHBOR_OK"):
            try:
                for r_ in filesneighbor_refusals(a.id, text):
                    print("WARN %s FILESNEIGHBOR %s" % (a.id, r_))
            except Exception as e:
                print("WARN %s filesneighbors error: %s" % (a.id, str(e)[:120]))
    for p in rounds_of(a.id):
        ov, sz = roundcheck(round_cards([str(p)]))
        mine = lambda l: re.search(r"(^|\s)%s\s" % re.escape(a.id), l)
        for l in ov:
            if mine(l):
                print("REFUSED %s WHY:OVERLAP %s (round %s)" % (a.id, l, p.parent.name))
                rc = rc or 5
        for l in sz:
            if mine(l):
                print("REFUSED %s WHY:SIZE %s (round %s)" % (a.id, l, p.parent.name))
                rc = rc or 6
        for l in roundcheck.datasafe:
            if mine(l):
                print("REFUSED %s WHY:DATASAFE %s (round %s)" % (a.id, l, p.parent.name))
                rc = rc or 7
    return rc


def cmd_datasafe(a):
    t = Path(a.brief).read_text(errors="replace")
    cid = Path(a.brief).name.split(".")[0]
    miss = datasafe_missing(t)
    if miss:
        print(
            "REFUSED %s WHY:DATASAFE task/FILES touch backup/restore/retention/delete/prune/migrate/compact; add "
            "`DATASAFE: P1 <test> | P2 <test> | P3 <test|n/a: why> | P4 <test|n/a: why>` (missing %s, "
            "state/rules/PROCESS-IMPROVEMENTS.md)" % (cid, " ".join(miss))
        )
        return 7
    print("OK %s datasafe" % cid)
    return 0


def share_groups(cards, max_files=MAX_CARD_FILES):
    alone = re.compile(r"(^|/)(migrations?|contracts?)(/|$|\*)|(^|/)spec/openapi")
    groups = []
    for cid, _lane, repo, text, deps in cards:
        fs = [
            f
            for f in dict.fromkeys(
                card_files(text)
                + files_spec.parse(re.findall(r"(?m)^\s*(?:NEW|TESTFILES):(.*)$", text))
            )
            if ("/" in f or "." in f) and not f.startswith("state/")
        ]
        if (
            not repo
            or not card_files(text)
            or not fs
            or len(card_files(text)) > max_files
            or any(alone.search(f) for f in fs)
            or re.search(r"(?m)^(SHARED-WT|BASE-CHANGE):", text)
        ):
            continue
        m = re.search(r"(?m)^BASE:\s*(\S+)", text) or re.search(
            r"(?m)^WORKTREE:.*\bbase[ =:]+([\w./-]+)", text
        )
        key = (repo, m.group(1) if m else "")
        for g in groups:
            if (
                g["key"] == key
                and len(g["cards"]) < 4
                and not any(c in deps or cid in d for c, _, d in g["cards"])
                and not any(files_meet(p, q) for _, gf, _ in g["cards"] for p in gf for q in fs)
            ):
                g["cards"].append((cid, fs, deps))
                break
        else:
            groups.append({"key": key, "cards": [(cid, fs, deps)]})
    return [(g["key"], [c[0] for c in g["cards"]]) for g in groups if len(g["cards"]) > 1]


def print_shares(cards, max_files=MAX_CARD_FILES):
    gs = share_groups(cards, max_files)
    for (repo, base), ids in gs:
        print(
            "SHARE %s%s: %s could work in one tree -> `SHARED-WT: %s <reason>` in %s"
            % (repo, " base " + base if base else "", " ".join(ids), ids[0], " ".join(ids[1:]))
        )
    return gs


def cmd_sharecheck(a):
    if not print_shares(round_cards(a.round)):
        print("OK sharecheck: no small disjoint cards of one repo and base")
    return 0


def cmd_roundcheck(a):
    cards = round_cards(a.round)
    ov, sz = roundcheck(cards, a.max_files)
    for l in ov:
        print("REFUSED WHY:OVERLAP " + l)
    for l in sz:
        print("REFUSED WHY:SIZE " + l)
    for l in roundcheck.datasafe:
        print("REFUSED WHY:DATASAFE " + l)
    if ov:
        return 5
    if sz:
        return 6
    if roundcheck.datasafe:
        return 7
    print(
        "OK round %d cards: no FILES overlap across parallel lanes, every card <= %d FILES"
        % (len(cards), a.max_files)
    )
    print_shares(cards, a.max_files)
    return 0


def _brief_args(args):
    out = []
    for arg in args:
        p = Path(arg)
        t = p.read_text(errors="replace")
        m = re.search(r"^#\s*(\S+)", t, re.M)
        out.append((m.group(1) if m else p.stem.replace(".brief", ""), t, str(p)))
    return out


def _line(text, key):
    m = re.search(r"(?m)^%s:?[ \t]+(.*)$" % re.escape(key), text or "")
    return m.group(1).strip() if m else None


def _repo_tree_at(repo_path, ref):
    r = git(repo_path, "ls-tree", "-r", "--name-only", ref)
    if r.returncode != 0:
        return None, None, "cannot list %s at %s: %s" % (repo_path, ref, r.stderr.strip()[:120])
    files = set(r.stdout.splitlines())
    dirs = set()
    for f in files:
        parts = f.split("/")
        for i in range(1, len(parts)):
            dirs.add("/".join(parts[:i]))
    return files, dirs, None


def _repo_tree(name):
    label, path, ref = resolve_repo(name)
    if not label:
        return None, "unknown REPO %r" % name
    files, _, err = _repo_tree_at(path, ref)
    return files, err


def check_files(cid, text, trees, strict=True):
    import fnmatch

    toks = []
    pre = []
    for ln in re.findall(r"(?m)^\s*FILES:(.*)$", text):
        for tok in files_spec.parse(re.sub(r"[;()`'\"]+", " ", ln)):
            tok = clean_path(tok)
            om = files_spec.OUT_RE.match(tok)
            if om:
                if om.group(1) != cid:
                    pre.append(
                        "%s%s: state/out/ path of another card (report-only FILES must be state/out/%s/**)"
                        % (("%s: " % cid) if strict else "", tok, cid)
                    )
                continue
            if (
                tok
                and tok.upper() != "NEW"
                and not tok.startswith("http")
                and ("/" in tok or "." in tok)
            ):
                toks.append(tok)
    if not toks:
        return pre
    raw = _card_repo_raw(text)
    if not raw:
        return pre + ["%s: no REPO line (files cannot be checked)" % cid] if strict else pre
    repo, repo_path, ref = resolve_repo(raw)
    if not repo:
        if strict:
            return pre + ["%s: unknown REPO %r" % (cid, raw)]
        print(
            "WARN %s: unknown REPO %r (not in REPOS and not a git dir): skipping FILES check"
            % (cid, raw)
        )
        return pre
    cache_key = (repo_path, ref)
    if cache_key not in trees:
        trees[cache_key] = _repo_tree_at(repo_path, ref)
    tree, dirs, err = trees[cache_key]
    if err:
        if strict:
            return pre + ["%s: %s" % (cid, err)]
        print("WARN %s: %s (skipping FILES check)" % (cid, err))
        return pre
    new_set = set()
    for ln in re.findall(r"(?m)^NEW:(.*)$", text):
        ln = re.sub(r"\(.*?\)", " ", ln)
        for tok in re.split(r"[\s;,`'\"]+", ln):
            t = clean_path(tok.split("=")[0]).rstrip("/")
            if t and t.lower() not in ("-", "none", "n/a"):
                new_set.add(t)
    made_by = set()
    for ln in re.findall(r"(?m)^MADE-BY:(.*)$", text):
        ln = re.sub(r"\(.*?\)", " ", ln)
        for tok in re.split(r"[\s;,`'\"]+", ln):
            t = clean_path(tok.split("=")[0]).rstrip("/")
            if t and t.lower() not in ("-", "none", "n/a"):
                made_by.add(t)

    def _new_parent_ok(p):
        parent = p.rsplit("/", 1)[0] if "/" in p else ""
        if not parent or parent in dirs:
            return True
        if parent in new_set:
            return _new_parent_ok(parent)
        return False

    out = list(pre)
    prefix = ("%s: " % cid) if strict else ""
    for tok in dict.fromkeys(toks):
        t = tok.rstrip("/")
        if t in made_by:
            continue
        if t in tree or t in dirs or any(fnmatch.fnmatch(f, t) for f in tree):
            continue
        parent = t.rsplit("/", 1)[0] if "/" in t else ""
        if t in new_set or (parent and parent in new_set):
            if _new_parent_ok(t):
                continue
            out.append(
                "%s%s on NEW: but parent %s not in %s %s and not on NEW:"
                % (prefix, tok, parent, repo, ref)
            )
            continue
        out.append("%s%s not in %s %s and not on NEW:/MADE-BY:" % (prefix, tok, repo, ref))
    return out


def cmd_filescheck(a):
    trees, bad = {}, []
    cards = _brief_args(a.brief)
    for cid, t, _ in cards:
        bad += check_files(cid, t, trees)
    for l in bad:
        print("REFUSED WHY:FILES " + l)
    if bad:
        return 5
    print(
        "OK filescheck %d briefs: every FILES token exists on its repo tip or is NEW/MADE-BY"
        % len(cards)
    )
    return 0


FIELDS = [
    "REPO",
    "WORKTREE",
    "DEPENDS",
    "LAND-GROUP",
    "CI-GROUP",
    "CI",
    "TIER",
    "ACCEPT",
    "TEST",
    "EVIDENCE-ABSENT",
]


def files_refusal(cid, text, repo_dir=None):
    v = _line(text, "FILES")
    if v is None:
        return None
    _, bad = files_spec.validate(v, repo_dir, cid)
    return "REFUSED WHY:FILES %s: %s" % (cid, files_spec.refusal(bad)) if bad else None


def check_fields(cid, text):
    bad = []
    for k in FIELDS:
        if _line(text, k) is None and not (k == "ACCEPT" and re.search(r"(?m)^ACCEPT\b", text)):
            bad.append("missing %s" % k)
    if not (_line(text, "FILES") is not None or _line(text, "OUT") is not None):
        bad.append("missing FILES or OUT")
    last = [l for l in text.splitlines() if l.strip()]
    if not (last and re.search(r"\bDID\b", last[-1]) and re.search(r"\bDIDNT\b", last[-1])):
        bad.append("no final DID/DIDNT line")
    return ["%s: %s" % (cid, b) for b in bad]


def cmd_fieldcheck(a):
    cards = _brief_args(a.brief)
    bad, fbad = [], []
    groups = {}
    for i, (cid, t, _) in enumerate(cards):
        bad += check_fields(cid, t)
        fr = files_refusal(cid, t)
        if fr:
            fbad.append(fr)
        lg, cg, ci = (
            _line(t, "LAND-GROUP"),
            _line(t, "CI-GROUP"),
            (_line(t, "CI") or "").split()[:1],
        )
        if lg and cg and cg.split()[0].lower() != "none":
            groups.setdefault(cg.split()[0], []).append((cid, ci[0].lower() if ci else ""))
    order = {}
    if a.launch:
        for line in Path(a.launch).read_text(errors="replace").splitlines()[1:]:
            c = line.split("\t")
            if len(c) > 1 and c[0].strip().isdigit():
                order[c[1]] = int(c[0])
    for g, members in groups.items():
        if order:
            members = sorted(members, key=lambda m: order.get(m[0], 10**6))
        ng = [m[0] for m in members if m[1] == "group"]
        if len(ng) != 1:
            bad.append("CI-GROUP %s: %d `CI: group` cards (want exactly 1)" % (g, len(ng)))
        elif members[-1][0] != ng[0]:
            bad.append(
                "CI-GROUP %s: `CI: group` card %s is not last (last is %s)"
                % (g, ng[0], members[-1][0])
            )
    for l in bad:
        print("REFUSED WHY:FIELDS " + l)
    for l in fbad:
        print(l)
    if bad or fbad:
        return 5
    print("OK fieldcheck %d briefs: all fields present, CI-GROUP group cards last" % len(cards))
    return 0


def _prefix_block(text):
    m = re.search(r"<!-- lane-prefix:start [^>]*-->.*?<!-- lane-prefix:end -->", text, re.S)
    return m.group(0) if m else None


def cmd_prefixcheck(a):
    byrepo, bad = {}, []
    for cid, t, _ in _brief_args(a.brief):
        blk = _prefix_block(t)
        if blk is None:
            bad.append("%s: no lane-prefix block" % cid)
            continue
        if re.search(
            r"\b\d{4}-\d{2}-\d{2}\b|\b\d{1,2}:\d{2}(?::\d{2})?\b|\b\d{1,2}\.\d{1,2}\.(?:\d{2,4})?\s",
            blk,
        ):
            bad.append("%s: lane-prefix block contains a date or time" % cid)
        byrepo.setdefault(card_repo(t) or "?", []).append((cid, blk))
    for repo, items in byrepo.items():
        base = items[0][1]
        for cid, blk in items[1:]:
            if blk != base:
                bad.append(
                    "%s: lane-prefix block differs from %s (REPO %s)" % (cid, items[0][0], repo)
                )
    for l in bad:
        print("REFUSED WHY:PREFIX " + l)
    if bad:
        return 5
    print("OK prefixcheck: %d repos, prefix blocks byte-identical, no date/time" % len(byrepo))
    return 0


def cmd_overlapcheck(a):
    rows = round_cards([a.launch])
    info = {}
    for cid, lane, repo, t, deps in rows:
        info[cid] = (
            lane,
            repo,
            card_files(t),
            set(re.findall(r"W\d{4}-[A-Z0-9]+(?:-[A-Z0-9]+)*", deps)),
        )

    def dep_closure(c, seen=None):
        seen = seen if seen is not None else set()
        for d in info.get(c, (0, 0, 0, set()))[3]:
            if d not in seen:
                seen.add(d)
                dep_closure(d, seen)
        return seen

    clo = {c: dep_closure(c) for c in info}
    bad, ids = [], list(info)
    for i, x in enumerate(ids):
        for y in ids[i + 1 :]:
            lx, rx, fx, _ = info[x]
            ly, ry, fy, _ = info[y]
            if lx == ly or rx != ry or y in clo[x] or x in clo[y]:
                continue
            for p in fx:
                for q in fy:
                    if files_meet(p, q):
                        bad.append(
                            "%s (%s) and %s (%s) may run together and share %s"
                            % (x, lx, y, ly, p if p == q else p + " ~ " + q)
                        )
    for l in bad:
        print("REFUSED WHY:OVERLAP " + l)
    if bad:
        return 5
    print(
        "OK overlapcheck %d cards: no FILES overlap between independent parallel cards" % len(rows)
    )
    return 0


REPLAY = {}



def cmd_replay(a):
    rows, tp, fp, fn, tn = [], 0, 0, 0, 0
    for cid, truth in REPLAY.items():
        p = WORKERS / ("%s.brief.md" % cid)
        if not p.exists():
            continue
        card = parse_card(str(p))
        card["id"] = cid
        rk = repo_of(card)
        asof = datetime.fromtimestamp(p.stat().st_mtime, timezone.utc)
        hits = dupcheck(card, rk, asof, fetch=False) if rk else []
        flag = 1 if hits else 0
        tp += flag and truth
        fp += flag and not truth
        fn += (not flag) and truth
        tn += (not flag) and not truth
        h = hits[0] if hits else ("", "", "")
        rows.append(
            "%s\t%s\ttruth=%s\tflag=%s\t%s\t%s\t%s" % (cid, rk, truth, flag, h[0], h[1], h[2][:150])
        )
    print("\n".join(rows))
    known = tp + fn
    print(
        "REPLAY flagged=%d/%d fp=%d tn=%d precision=%s recall=%s"
        % (
            tp,
            known,
            fp,
            tn,
            "%.2f" % (tp / (tp + fp)) if tp + fp else "n/a",
            "%.2f" % (tp / known) if known else "n/a",
        )
    )
    return 0


_HERE = Path(__file__).resolve().parent
_DUP_REPOS = ("shopapp", "examplelib", "exampledb", "exampletool")


def _run_py(script, *args):
    r = subprocess.run(
        [sys.executable, "-I", str(_HERE / script), *args], capture_output=True, text=True
    )
    return r.returncode, (r.stdout + r.stderr).strip()


def _main_checkouts():
    out = [os.path.realpath("/opt/mdaai/hq")]
    f = os.environ.get("LIVE_REPOS_TSV") or str(D / "state/main/live-repos.tsv")
    try:
        for ln in open(f):
            if ln.strip() and not ln.startswith("#"):
                out.append(os.path.realpath(ln.split("\t")[0].strip()))
    except OSError:
        pass
    return out


def selfland_exempt(card_id, text=""):
    cid = card_id or ""
    return bool(
        "CUT" in cid
        or is_cutter(cid, text)
        or is_orchestrator(cid, text)
        or re.search(r"(?mi)^ROLE:[ \t]*(cutter|judge|scout|ops|orchestrator)", text or "")
        or re.search(r"^J[0-9]|-A?J[0-9]*(-|$)", cid)
    )


def brief_cwd(text):
    tail = lambda x: x.rstrip("`,;.)")
    for ln in (text or "").splitlines():
        if re.match(r"^\s*(- )?`?WORKTREE:", ln):
            m = (
                re.search(r"->\s*`?(/\S+)", ln)
                or re.search(r"\bcwd\s+`?(/\S+)", ln)
                or re.search(r"(/\S+)", ln)
            )
            return tail(m.group(1)) if m else ""
    for ln in (text or "").splitlines():
        if re.match(r"^\s*ROLE:", ln):
            m = re.search(r"\bcwd\s+`?(/\S+)", ln)
            if m:
                return tail(m.group(1))
    return ""


def selfland_refusal(card_id, text, cwd):
    if selfland_exempt(card_id, text):
        return ""
    c = os.path.realpath(cwd) if cwd else ""
    if c and any(c == m or c.startswith(m.rstrip("/") + "/") for m in _main_checkouts()):
        why = "cwd %s is a main checkout" % cwd
    elif not c:
        why = "brief names no cwd/worktree (default cwd is the main checkout)"
    else:
        return ""
    return (
        "%s: run /opt/mdaai/hq/bin/main-ops/card-worktree <repo> %s and pass /opt/mdaai/work/worktrees/%s as cwd"
        % (why, card_id, card_id)
    )


def cmd_selfland(a):
    text = Path(a.brief).read_text(errors="replace")
    r = selfland_refusal(a.id, text, a.cwd)
    if r:
        print("REFUSED %s WHY:SELFLAND %s" % (a.id, r))
        return 1
    return 0


TESTARGS_REQUIRED = {
    "test-cardgate-lane.sh": 1
}


CUTTER_CARDS_FORM = "cards=<ids>|none|transferred:<repo>#<n>|<PREFIX>-<NN>..<NN>"
CUTTER_CARDS_RE = re.compile(r"\bcards=(<[^>]+>|\S+)")
CUTTER_CARDS_RANGE_RE = re.compile(r"^([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)-(\d+)\.\.(?:\1-)?(\d+)$")
CUTTER_CARDS_ID_RE = re.compile(r"^[A-Za-z0-9]+-[A-Za-z0-9-]+$")
CUTTER_CARDS_MAX_RANGE = 1000
CUTTER_CARDS_COUNT_RE = re.compile(
    r"^(?:<\s*(?:n|count|num(?:ber)?|cnt|int(?:eger)?|\d+|\\d\+?)\s*>|n|count|num(?:ber)?|cnt|\d+|\\d\+?)$",
    re.IGNORECASE,
)


def expand_cutter_cards(val):
    ids = []
    for tok in (val or "").split(","):
        if not tok or tok.startswith("transferred"):
            continue
        rm = CUTTER_CARDS_RANGE_RE.match(tok)
        if rm:
            prefix, start_s, end_s = rm.group(1), rm.group(2), rm.group(3)
            start, end = int(start_s), int(end_s)
            if start <= end and (end - start) <= CUTTER_CARDS_MAX_RANGE:
                width = len(start_s)
                ids.extend(f"{prefix}-{n:0{width}d}" for n in range(start, end + 1))
            continue
        if CUTTER_CARDS_ID_RE.match(tok):
            ids.append(tok)
    return ids


def cutter_lastline_refusal(cid, text):
    if os.environ.get("CUTLINE_OK"):
        return ""
    if is_helper_id(cid) or is_helper_role(text):
        return ""
    if not (
        is_cutter(cid, text)
        or any(re.search(r"(?:^|/)state/workers/[^/]*\.brief\.md$", f) for f in card_files(text))
    ):
        return ""
    for line in (text or "").splitlines():
        m = re.search(r"(?i)\b(?:last|final)\s+line\s+exactly\b(.*)", line)
        if not m:
            continue
        tail = m.group(1)
        templates = [
            re.split(r"\s+(?:or|\|)\s+(?=DIDNT\b)", s, maxsplit=1)[0]
            for s in re.findall(r"`([^`]+)`", tail)
            if re.match(r"^\s*DID\s+\S", s)
        ]
        if not templates:
            templates = [
                re.split(r"\s+(?:or|\|)\s+(?=DIDNT\b)", s, maxsplit=1)[0]
                for g1, g2 in re.findall(r"'([^']+)'|\"([^\"]+)\"", tail)
                for s in (g1 or g2,)
                if re.match(r"^\s*DID\s+\S", s)
            ]
        if not templates:
            templates = re.findall(
                r"\bDID\s+[^'\"`|\n]+?(?=\s+(?:or|\|)\s+DIDNT\b|\s+DIDNT\b|$)", tail
            )
        for tpl in templates:
            cm = CUTTER_CARDS_RE.search(tpl)
            if not cm:
                return (
                    "cutter last-line DID template lacks %s (post-gate CUTCHECK refuses it)"
                    % CUTTER_CARDS_FORM
                )
            val = cm.group(1)
            if CUTTER_CARDS_COUNT_RE.match(val.split("|", 1)[0]):
                return (
                    "cutter last-line DID template uses count cards=%s; use %s (post-gate CUTCHECK refuses counts)"
                    % (val, CUTTER_CARDS_FORM)
                )
    return ""


def testcount_refusal(text):
    if os.environ.get("TESTCOUNT_OK"):
        return ""
    try:
        import cardgate
    except Exception:
        return ""
    tl = cardgate.test_lines((text or "").splitlines())
    if len(tl) > 1:
        return (
            "%d TEST: lines (lines %s): keep one real command line, rename prose to TESTSPEC:"
            % (
                len(tl),
                ",".join(str(n) for n, _ in tl),
            )
        )
    return ""


_TESTLINE_PLACEHOLDER_RE = re.compile(r"<[A-Za-z0-9_.][^<>]*>")
_TESTLINE_PROSE_START_RE = re.compile(
    r"^(?:run\s+the|same\s+as|as\s+in|the|an|a|see)(?:[ \t]+|$)",
    re.IGNORECASE,
)
_TESTLINE_PROSE_PHRASE_RE = re.compile(
    r"\b(?:after\s+the|you\s+add|name\s+the\s+command)\b",
    re.IGNORECASE,
)


def _testline_is_report_or_scout(text):
    wt_m = re.search(r"(?m)^\s*(?:-\s+)?`?WORKTREE:?[ \t]+(.*)$", text or "")
    wt = wt_m.group(1).strip(" \t`") if wt_m else ""
    if not wt or wt.lower() in ("none", "-"):
        return True
    f_vals = re.findall(r"(?m)^\s*(?:-\s+)?`?FILES:[ \t]*(.*)$", text or "")
    if f_vals:
        toks = files_spec.parse(f_vals)
        if toks and all(t.startswith("state/") for t in toks):
            return True
    return False


def fullpar_filter_refusal(text):
    for raw in re.findall(r"(?m)^TEST(?:\s*\([^)]*\))?:[ \t]*(.*)$", text or ""):
        if re.search(r"\bFULL_PAR=1\b", raw) and re.search(r"-(?:only|skip)-testing", raw):
            return "TEST combines FULL_PAR=1 with -only-testing (FULL_PAR runs the full scheme and ignores the filter): use one or the other"
    return ""


def testline_refusal(text):
    for raw in re.findall(r"(?m)^TEST(?:\s*\([^)]*\))?:[ \t]*(.*)$", text or ""):
        val = raw.strip()
        if not val:
            return "TEST line is empty"
        if val.lower() == "none":
            if not _testline_is_report_or_scout(text):
                return "TEST: none is only allowed for report-only/scout briefs (no WORKTREE line or FILES: state/)"
            continue
        unquoted = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "", val)
        ph = _TESTLINE_PLACEHOLDER_RE.search(unquoted)
        if ph:
            return "contains placeholder %r" % ph.group(0)
        lead = val.lstrip(" \t`\"'")
        ms = _TESTLINE_PROSE_START_RE.match(lead)
        if ms:
            return "starts with prose %r" % ms.group(0).strip()
        mp = _TESTLINE_PROSE_PHRASE_RE.search(unquoted)
        if mp:
            return "contains prose %r" % mp.group(0)
    return ""


def pgtest_refusal(text):
    t = text or ""
    if "shopapp" not in t:
        return ""
    for tl in re.findall(r"(?m)^TEST:[ \t]*(.*)$", t):
        if (
            "server" in tl
            and re.search(r"cargo\s+(?:\+\S+\s+)?test\b", tl)
            and "shopapp-pgtest" not in tl
            and "place-run" not in tl
        ):
            return (
                "Shopapp backend cargo test needs Postgres: use /opt/mdaai/hq/bin/main-ops/shopapp-pgtest -- "
                "cargo test --locked -p <crate> -- --include-ignored (goes through place-run: runs on the machine "
                "with room, not on host-main; state/rules/MACHINES.md)"
            )
    return ""


def testsyntax_refusal(text):
    try:
        import cardgate, tempfile, shutil
    except Exception:
        return ""
    with tempfile.NamedTemporaryFile("w", suffix=".brief.md", delete=False) as tf:
        tf.write(text or "")
    try:
        cmd = cardgate.brief_test_cmd(tf.name)
    finally:
        os.unlink(tf.name)
    if not cmd:
        return ""
    r = subprocess.run(["bash", "-n", "-c", cmd], capture_output=True, text=True, timeout=20)
    if r.returncode != 0:
        first = (r.stderr.strip().splitlines() or ["syntax error"])[0]
        return "TEST is not runnable bash (bash -n): %s" % first[:200]
    extra_path = os.pathsep.join(
        os.path.expanduser(d) for d in ("~/.cargo/bin", "~/.local/bin", "~/.bun/bin")
    )

    def _is_cmd(w):
        return bool(
            shutil.which(w)
            or shutil.which(w, path=extra_path)
            or subprocess.run(["bash", "-c", 'type -t -- "$1" >/dev/null', "x", w]).returncode == 0
        )

    try:
        lx = shlex.shlex(cmd, posix=True, punctuation_chars=True)
        lx.whitespace_split = True
        words = list(lx)
    except ValueError:
        words = []
    for i, w in enumerate(words[:-1]):
        nxt = words[i + 1]
        if w == "+" and re.fullmatch(r"[A-Za-z_][\w.+-]*", nxt):
            if _is_cmd(nxt):
                return "TEST joins commands with ' + ' (prose, not a shell separator): use ' && '"
    tail = re.split(r"&&|\|\||;|\|", cmd)[-1].strip()
    if re.fullmatch(r"[a-z]+(?: [a-z]+)*", tail) and len(tail.split()) >= 4:
        w = tail.split()[0]
        if not _is_cmd(w):
            return (
                "TEST ends in prose [%s]: put only the command in TEST, remarks in a separate line"
                % tail[:80]
            )
    return ""


def testcmd_refusal(text):
    try:
        import cardgate
    except Exception:
        return ""
    body = cardgate.test_line_body((text or "").splitlines())
    if not body or cardgate.BRIEF_BAD_RE.search(body):
        return ""
    cmd, how = cardgate.pick_test_cmd(body)
    if cmd and cardgate._htim_no_cmd(cmd):
        return "TEST command is an htim/wait-active wrapper with no command after `--`: write the real command (wrap it with htim only inside the command)"
    vis = cardgate._cut_test_body(body).strip().rstrip(".").strip()
    if not vis or not cardgate._exe_ok(vis) or cardgate.PLACEHOLDER_RE.search(vis):
        return ""
    if how == "visible" and cardgate.has_shell_list(vis):
        return (
            "TEST is a shell list without backticks (' ; ' / '||' between commands): write ONE backticked command, "
            "e.g. `sh -c 'a; b'`"
        )
    picked = cmd.strip() if how in ("block", "visible", "span") else ""
    if picked != vis:
        return (
            "TEST visible command [%s] differs from the command the gate would run [%s]: put the real command first, hints without backticks"
            % (vis[:80], picked[:80])
        )
    return ""


def testargs_refusal(text, repo_dir=None):
    line = _line(text, "TEST")
    if not line:
        return ""
    try:
        lex = shlex.shlex(line, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return ""
    segs, cur = [], []
    for t in toks:
        if t in ("&&", "||", ";", "|", "&"):
            segs.append(cur)
            cur = []
        else:
            cur.append(t)
    segs.append(cur)
    base = repo_dir or brief_cwd(text) or "/opt/mdaai/hq"
    for seg in segs:
        i = 0
        while i < len(seg) and (
            seg[i] in ("bash", "sh", "env") or "=" in seg[i] or seg[i].startswith("-")
        ):
            i += 1
        if i >= len(seg):
            continue
        name = os.path.basename(seg[i])
        if not (name.endswith(".sh") or name in TESTARGS_REQUIRED):
            continue
        args, rest, k = [], seg[i + 1 :], 0
        while k < len(rest):
            t = rest[k]
            if t.isdigit() and k + 1 < len(rest) and rest[k + 1][:1] in "<>":
                k += 1
                continue
            if t[:1] in "<>" or re.fullmatch(r"\d*[<>]+&?", t):
                k += 2
                continue
            args.append(t)
            k += 1
        need = TESTARGS_REQUIRED.get(name, 0)
        p = seg[i] if os.path.isabs(seg[i]) else os.path.join(base, seg[i])
        try:
            with open(p, errors="replace") as fh:
                head = fh.readlines()[:60]
        except OSError:
            head = []
        nums = [int(n) for ln in head for n in re.findall(r"\$\{(\d+):\?", ln)]
        need = max([need] + nums)
        if need and len(args) < need:
            hint = (
                "test-cardgate-lane.sh <lane>"
                if name == "test-cardgate-lane.sh"
                else "%s <arg>" % name
            )
            return 'TEST segment "%s" calls %s with %d arg(s), needs %d (e.g. %s)' % (
                " ".join(seg),
                name,
                len(args),
                need,
                hint,
            )
    return ""


def _ts_segments(line):
    m = re.search(r"`([^`]+)`", line)
    if m:
        line = m.group(1)
    try:
        lex = shlex.shlex(line, posix=True, punctuation_chars=True)
        lex.whitespace_split = True
        toks = list(lex)
    except ValueError:
        return []
    segs, cur = [], []
    for t in toks:
        if t in ("&&", "||", ";", "|", "&"):
            segs.append(cur)
            cur = []
        else:
            cur.append(t)
    segs.append(cur)
    out = []
    for sg in segs:
        j = 0
        while j < len(sg) and re.match(r"[A-Za-z_]\w*=", sg[j]):
            j += 1
        out.append(sg)
    return out


def _ts_brief_paths(text):
    ps = []
    for key in ("FILES", "TESTFILES", "NEW"):
        for m in re.finditer(r"(?m)^%s:?[ \t]+(.*)$" % key, text or ""):
            ps += [x for x in re.split(r"[\s,`|]+", m.group(1)) if "/" in x or "." in x]
    return ps


def _ts_make_targets(d):
    todo = []
    for mf in ("Makefile", "makefile", "GNUmakefile"):
        if os.path.isfile(os.path.join(d, mf)):
            todo.append(os.path.join(d, mf))
            break
    else:
        return None
    names, seen = set(), set()
    while todo:
        f = todo.pop()
        if f in seen:
            continue
        seen.add(f)
        try:
            body = open(f, errors="replace").read()
        except OSError:
            continue
        for ln in body.splitlines():
            m = re.match(r"^([^\s:#=\t][^:#=]*?)\s*::?(?!=)", ln)
            if m:
                names.update(m.group(1).split())
            m = re.match(r"^\s*-?include\s+(.*)$", ln)
            if m:
                for inc in m.group(1).split():
                    q = inc if os.path.isabs(inc) else os.path.join(d, inc)
                    if os.path.isfile(q):
                        todo.append(q)
    return names


def testscript_refusal(text, repo_dir=None):
    line = _line(text, "TEST")
    if not line:
        return ""
    rm = re.search(r"(?m)^(?:REPO:? |Repo:? )(\S+)", text or "")
    repo = repo_dir or (rm.group(1).strip("`,;.") if rm else "")
    bc = brief_cwd(text)
    if bc and os.path.isdir(bc):
        cwd = bc
    elif repo and os.path.isdir(repo):
        cwd = repo
    else:
        cwd = ""
    return _ts_check(line, cwd, repo, _ts_brief_paths(text))


def _ts_real(path, repo):
    m = re.match(r"(/opt/mdaai/work/worktrees/[^/]+)(/.*)?$", path)
    if m and not os.path.isdir(m.group(1)) and repo and os.path.isdir(repo):
        return repo + (m.group(2) or "")
    return path


def _ts_check(line, cwd, repo, newp):
    for seg in _ts_segments(line):
        if seg and seg[0].startswith("("):
            k = next((n for n, w in enumerate(seg) if w.endswith(")")), len(seg) - 1)
            seg = seg[k + 1 :]
        i = 0
        while i < len(seg):
            w = seg[i]
            if re.match(r"[A-Za-z_]\w*=", w) or w in ("env", "time", "command", "nice", "--"):
                i += 1
            elif w == "timeout":
                i += 2
            elif w.endswith("heavy-lock"):
                i += 1
                while i < len(seg) and seg[i] == "--gate":
                    i += 1
            elif w == "htim" or w.endswith("/htim") or w.endswith("/q") or w == "q":
                j = i + 1
                if w.startswith("htim") or w.endswith("/htim"):
                    if seg[j : j + 1] != ["wait-active"]:
                        break
                if "--" not in seg[j:]:
                    i = len(seg)
                else:
                    i = seg.index("--", j) + 1
            else:
                break
        seg = seg[i:]
        if not seg:
            continue
        if seg[0] == "cd" and len(seg) > 1:
            t = seg[1]
            q = t if os.path.isabs(t) else (os.path.normpath(os.path.join(cwd, t)) if cwd else "")
            cwd = q if q and os.path.isdir(_ts_real(q, repo)) else ""
            continue
        if not cwd:
            continue
        rcwd = _ts_real(cwd, repo)
        if seg[0] in ("sh", "bash") and len(seg) > 2 and seg[1] == "-c":
            r_ = _ts_check(seg[2], cwd, repo, newp)
            if r_:
                return r_
            continue
        cmd, args = seg[0], seg[1:]
        if (
            any(
                a in ("--cwd", "-C", "--prefix", "--filter", "--workspace", "-w")
                or a.startswith(("--cwd=", "--prefix=", "--filter="))
                for a in args
            )
            and cmd != "make"
        ):
            continue
        if cmd == "bunx" and args[:1] == ["--bun"] and len(args) > 1:
            cmd, args = args[1], args[2:]
        script = None
        if cmd in ("bun", "npm", "pnpm", "yarn"):
            if (
                args[:1] in (["run"], ["run-script"])
                and len(args) > 1
                and not args[1].startswith("-")
            ):
                script = args[1]
            elif cmd in ("npm", "pnpm", "yarn") and args[:1] == ["test"]:
                script = "test"
        if script is not None:
            if "$" in script:
                continue
            pj = os.path.join(rcwd, "package.json")
            if not os.path.isfile(pj):
                return 'TEST segment "%s" calls package script "%s" but %s does not exist' % (
                    " ".join(seg),
                    script,
                    pj,
                )
            try:
                have = list((json.load(open(pj)).get("scripts") or {}).keys())
            except (OSError, ValueError, AttributeError):
                continue
            if script not in have:
                return (
                    'TEST segment "%s" calls package script "%s" not in %s scripts (have: %s)'
                    % (" ".join(seg), script, pj, ", ".join(have[:12]) or "none")
                )
            continue
        if cmd == "make":
            d, tg, k, skip = cwd, [], 0, False
            while k < len(args):
                a_ = args[k]
                if a_ in ("-C", "--directory") and k + 1 < len(args):
                    d = (
                        args[k + 1]
                        if os.path.isabs(args[k + 1])
                        else os.path.join(rcwd, args[k + 1])
                    )
                    k += 2
                    continue
                if a_ in ("-f", "--file") or a_.startswith("--file="):
                    skip = True
                elif not a_.startswith("-") and "=" not in a_ and "$" not in a_:
                    tg.append(a_)
                k += 1
            d = _ts_real(d, repo)
            if skip or not os.path.isdir(d):
                continue
            names = _ts_make_targets(d)
            if names is None:
                return 'TEST segment "%s" calls make but %s has no Makefile' % (" ".join(seg), d)
            for t in tg:
                if t not in names:
                    return (
                        'TEST segment "%s" calls make target "%s" not in %s Makefile (have: %s)'
                        % (" ".join(seg), t, d, ", ".join(sorted(names)[:12]))
                    )
            continue
        if cmd in ("bun", "node", "bash", "sh", "python3", "python") and args:
            if args[0].startswith("-") or (
                cmd == "bun" and args[0] in ("test", "run", "x", "install", "add", "build")
            ):
                continue
            a0 = args[0]
            if "$" in a0 or "`" in a0 or "*" in a0:
                continue
            if not a0.endswith(
                (".js", ".mjs", ".cjs", ".ts", ".tsx", ".sh", ".py")
            ) and cmd not in ("bash", "sh"):
                continue
            pth = _ts_real(a0, repo) if os.path.isabs(a0) else os.path.join(rcwd, a0)
            if os.path.exists(pth):
                continue
            rel = os.path.normpath(a0).lstrip("/")
            if any(
                clean_path(n) == rel or n.endswith("/" + rel) or rel.endswith("/" + clean_path(n))
                for n in newp
            ):
                continue
            return (
                'TEST segment "%s" runs script "%s" which does not exist in %s and is not in FILES/TESTFILES/NEW'
                % (" ".join(seg), a0, cwd)
            )
    return ""


_TN_CODE = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".tsx", ".py", ".go", ".sh", ".bash")
_TN_CAP = 8


def _tn_is_test(path):
    b = path.rsplit("/", 1)[-1]
    return bool(
        re.search(r"(^|[._-])(test|tests|spec)([._-]|$)|_test\.|\.(test|spec)\.", b)
        or re.search(r"(^|/)(tests?|__tests__|spec)/", path)
    )


def _tn_blob(repo_path, ref, path):
    r = git(repo_path, "show", "%s:%s" % (ref, path))
    return r.stdout if r.returncode == 0 else ""


def _tn_blobs(repo_path, ref, paths):
    paths = list(paths)
    if not paths:
        return {}
    p = subprocess.run(
        ["git", "-C", repo_path, "cat-file", "--batch"],
        input="".join("%s:%s\n" % (ref, x) for x in paths).encode(),
        capture_output=True,
    )
    out, buf, i = {}, p.stdout, 0
    for x in paths:
        nl = buf.find(b"\n", i)
        if nl < 0:
            break
        hdr = buf[i:nl].split()
        if len(hdr) == 3 and hdr[1] == b"blob":
            n = int(hdr[2])
            out[x] = buf[nl + 1 : nl + 1 + n].decode(errors="replace")
            i = nl + 1 + n + 1
        else:
            out[x] = ""
            i = nl + 1
    return out


def _tn_mentions(repo_path, ref, stem):
    r = git(repo_path, "grep", "-l", "-I", "-F", "-e", stem, ref)
    out = []
    for l in r.stdout.splitlines():
        f = l.split(":", 1)[1] if l.startswith(ref + ":") else l
        if f.endswith(_TN_CODE):
            out.append(f)
    return out


def _tn_refs(importer, content, target):
    import posixpath

    idir = posixpath.dirname(importer)
    tstem = re.sub(r"\.[A-Za-z]+$", "", target)
    tbase = target.rsplit("/", 1)[-1]
    if importer.endswith(".go") and target.endswith(".go"):
        return posixpath.dirname(target) == idir
    if re.search(r"\.(js|mjs|cjs|jsx|ts|tsx)$", importer):
        for m in re.finditer(r"""['"](\.{1,2}/[^'"\n]*)['"]""", content):
            res = posixpath.normpath(posixpath.join(idir, m.group(1)))
            rs = re.sub(r"\.[A-Za-z]+$", "", res)
            if res == target or res == tstem or rs == tstem or res + "/index" == tstem:
                return True
            if tstem.endswith("/index") and res == tstem[: -len("/index")]:
                return True
    if importer.endswith(".py") and target.endswith(".py"):
        mod = tstem.replace("/", ".")
        last = tstem.rsplit("/", 1)[-1]
        for m in re.finditer(
            r"(?m)^\s*(?:from\s+([\w.]+)\s+import\s+([^\n#]+)|import\s+([\w., ]+))", content
        ):
            mods = [m.group(1) or ""] + [
                x.strip().split(" ")[0] for x in (m.group(3) or "").split(",")
            ]
            names = [x.strip().split(" ")[0] for x in (m.group(2) or "").split(",")]
            if any(x and (mod.endswith(x) or x.rsplit(".", 1)[-1] == last) for x in mods):
                return True
            if m.group(1) and last in names:
                return True
    content = "\n".join(l for l in content.splitlines() if not l.lstrip().startswith(("#", "//")))
    if target in content or (
        len(tbase) > 3 and re.search(r"(?<![\w.-])%s(?![\w-])" % re.escape(tbase), content)
    ):
        return importer.endswith((".sh", ".bash", ".py", ".go")) or importer == target
    return False


def _tn_corpus(repo_path, ref):
    r = git(repo_path, "ls-tree", "-r", "--name-only", ref)
    paths = [x for x in r.stdout.splitlines() if x.endswith(_TN_CODE)]
    return {k: v for k, v in _tn_blobs(repo_path, ref, paths).items() if "\0" not in v}


def testneighbors(repo_path, ref, files, depth=2):
    pairs, seen = [], set()
    bcache = _tn_corpus(repo_path, ref)
    mcache = {}
    for f in files:
        if _tn_is_test(f):
            continue
        frontier, visited = [f], {f}
        for d in range(depth):
            nxt = []
            for tgt in frontier:
                stem = re.sub(r"\.[A-Za-z]+$", "", tgt.rsplit("/", 1)[-1])
                if tgt.endswith(".go"):
                    cands = [
                        x for x, v in bcache.items() if x.endswith("_test.go") and "package" in v
                    ]
                else:
                    key = stem
                    if key not in mcache:
                        mcache[key] = [x for x, v in bcache.items() if stem in v]
                    cands = mcache[key]
                for c in sorted(set(cands)):
                    if c in visited:
                        continue
                    if not _tn_refs(c, bcache.get(c, ""), tgt):
                        continue
                    visited.add(c)
                    if _tn_is_test(c):
                        if (c, f) not in seen:
                            seen.add((c, f))
                            pairs.append((c, f))
                    else:
                        nxt.append(c)
            frontier = nxt
    return pairs


def _tn_tokens(text, key):
    toks = []
    for ln in re.findall(r"(?m)^\s*%s:(.*)$" % key, text):
        for tok in files_spec.parse(re.sub(r"[;()`'\"]+", " ", ln)):
            tok = tok.rstrip(".:,")
            if tok and tok.upper() != "NEW" and ("/" in tok or "." in tok):
                toks.append(tok)
    return toks


def _tn_covers(toks, path):
    import fnmatch

    return any(
        t == path or fnmatch.fnmatch(path, t) or (t.endswith("/") and path.startswith(t))
        for t in toks
    )


def _tn_unaffected(text):
    ok, nowhy = {}, []
    for ln in re.findall(r"(?m)^\s*TESTS-UNAFFECTED:[ \t]*(.*)$", text):
        for seg in ln.split(";"):
            seg = seg.strip().strip("`")
            if not seg:
                continue
            parts = seg.split(None, 1)
            if len(parts) == 2 and parts[1].strip():
                ok[parts[0]] = parts[1].strip()
            else:
                nowhy.append(parts[0])
    return ok, nowhy


def testneighbor_pairs(cid, text, trees=None):
    toks = [t for t in _tn_tokens(text, "FILES") if not t.endswith("/") and "*" not in t]
    if not toks:
        return [], None
    raw = _card_repo_raw(text)
    if not raw:
        return [], "no REPO line"
    repo, repo_path, ref = resolve_repo(raw)
    if not repo:
        return [], "unknown REPO %r" % raw
    tree, _, err = _repo_tree_at(repo_path, ref)
    if err:
        return [], err
    return testneighbors(repo_path, ref, [t for t in toks if t in tree]), None


def testneighbor_refusals(cid, text):
    pairs, warn = testneighbor_pairs(cid, text)
    if warn:
        print("WARN %s: testneighbors skipped (%s)" % (cid, warn))
        return []
    have = _tn_tokens(text, "FILES") + _tn_tokens(text, "TESTFILES")
    unaff, nowhy = _tn_unaffected(text)
    out = []
    for t, f in pairs:
        if _tn_covers(have, t):
            continue
        if t in unaff:
            continue
        if t in nowhy:
            out.append("%s TESTS-UNAFFECTED needs a why (`TESTS-UNAFFECTED: %s <why>`)" % (t, t))
        else:
            out.append(
                "%s touches %s: put it in FILES/TESTFILES or add `TESTS-UNAFFECTED: %s <why>`"
                % (t, f, t)
            )
    if len(out) > _TN_CAP:
        more = len(out) - _TN_CAP
        out = out[:_TN_CAP]
        out[-1] += " (+%d more neighbors: run `cutgate.py testneighbors <brief>`)" % more
    return out


_FILES_NEIGHBORS = [
    (
        "spec/build/generate.mjs",
        "spec/req/*",
        ["spec/ledger/coverage.json", "spec/build/coverage.json"],
    ),
]


def filesneighbor_refusals(cid, text):
    import fnmatch

    toks = _tn_tokens(text, "FILES")
    rows = [r for r in _FILES_NEIGHBORS if any(fnmatch.fnmatch(t, r[1]) for t in toks)]
    if not rows:
        return []
    raw = _card_repo_raw(text)
    if not raw:
        return []
    repo, repo_path, ref = resolve_repo(raw)
    if not repo:
        return []
    tree, _, err = _repo_tree_at(repo_path, ref)
    if err:
        print("WARN %s: filesneighbors skipped (%s)" % (cid, err))
        return []
    have = toks + _tn_tokens(text, "TESTFILES")
    unaff, _nowhy = _tn_unaffected(text)
    out = []
    for marker, glob, req in rows:
        if marker not in tree:
            continue
        for t in [t for t in toks if fnmatch.fnmatch(t, glob)][:1]:
            for path in req:
                if _tn_covers(have, path) or path in unaff:
                    continue
                out.append(
                    "%s needs %s in FILES (%s --check rewrites/reads it)" % (t, path, marker)
                )
    return out


def cmd_testneighbors(a):
    rc = 0
    for b in a.brief:
        p = Path(b)
        if not p.is_file():
            print("ERROR testneighbors: no brief file %s" % b, file=sys.stderr)
            return 2
        text = p.read_text(errors="replace")
        pairs, warn = testneighbor_pairs(p.name.split(".")[0], text)
        if warn:
            print("WARN testneighbors skipped (%s)" % warn)
        for t, f in pairs[:25]:
            print("%s\t%s" % (t, f))
        print("# %d test neighbor(s)" % len(pairs))
    return rc


_EXTLANECI_ALLOW = re.compile(
    r"never|do not|don.t|not run|MAIN runs|no ci-local", re.I
)


def extlaneci_refusal(text):
    if not re.search(r"(?m)^LANE:\s*extlane", text):
        return ""
    head = "\n".join(l for l in text.splitlines() if l.startswith("MODEL:") or l.startswith("# "))
    if re.search(r"claude-", head):
        return ""
    for l in text.splitlines():
        if "ci-local" in l and not _EXTLANECI_ALLOW.search(l):
            return "extlane brief tells the card to run ci-local: %s" % l.strip()[:160]
    return ""




HOLD_LINE_RE = re.compile(r"^\s*\**HOLD:\**\s*(.*)$")
HOLD_CARD_RE = re.compile(
    r"\b(?:[A-Z][A-Z0-9]*\d[A-Z0-9]*-[A-Z0-9][A-Z0-9.-]*|[A-Z]{2,6}-\d+[A-Z0-9-]*)\b"
)
HOLD_FILE_RE = re.compile(
    r"(?:^|[\s(\['\"`])"
    r"(?:/[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+"
    r"|(?:state|private|docs|bin|src|apps|plan|spec)/[A-Za-z0-9_./-]+"
    r"|[A-Za-z0-9_.-]+/[A-Za-z0-9_./-]+\.[A-Za-z0-9]{1,8})"
    r"(?=[\s)\]'\"`,;:]|$|\.(?:[\s)\]'\"`,;:]|$))"
)
HOLD_DATE_RE = re.compile(
    r"\b20\d{2}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12]\d|3[01])\b"
    r"|(?<![A-Za-z0-9.-])(?:0[1-9]|[12]\d|3[01])\.(?:0[1-9]|1[0-2])(?:\.(?:20)?\d{2})?(?!\.\d|[A-Za-z0-9-])"
)
HOLD_QID_RE = re.compile(r"\bQ-[A-Z0-9][A-Z0-9_-]*\b")


def hold_reason_kind(reason):
    qids = HOLD_QID_RE.findall(reason)
    file_matches = list(HOLD_FILE_RE.finditer(reason))
    files = [m.group(0).lstrip(" \t(['\"`").rstrip(".,;:") for m in file_matches]
    file_spans = [(m.start(), m.end()) for m in file_matches]
    cards = [
        m.group(0).rstrip(".")
        for m in HOLD_CARD_RE.finditer(reason)
        if not m.group(0).startswith("Q-")
        and reason[m.end() : m.end() + 1] not in ("#", "/")
        and (m.start() == 0 or reason[m.start() - 1] != "/")
        and not any(s <= m.start() and m.end() <= e for s, e in file_spans)
    ]
    dates = HOLD_DATE_RE.findall(reason)
    return {"cards": cards, "files": files, "dates": dates, "qids": qids}


def hold_reason_refusals(text):
    out = []
    for n, ln in enumerate(text.splitlines(), 1):
        m = HOLD_LINE_RE.match(ln)
        if not m:
            continue
        reason = m.group(1).strip().rstrip("*").strip()
        kind = hold_reason_kind(reason)
        if not (kind["cards"] or kind["files"] or kind["dates"] or kind["qids"]):
            out.append(
                "HOLD on line %d has no checkable reason (need a card id, file path, date, or Q-... owner question id): %s"
                % (n, reason[:80] or "(empty)")
            )
    return out


def hold_line_warns(text):
    out = []
    for n, ln in enumerate(text.splitlines(), 1):
        if n != 2 and re.match(r"\s*\**HOLD:\s*\S", ln):
            out.append(
                "HOLDLINE line %d is a HOLD but not line 2 (dep-launch rewrites line 2; a satisfied dependency wait is released, other holds stay binding): %s"
                % (n, ln.strip()[:60])
            )
    return out


def policyfile_refusal(cid, text):
    import fnmatch

    if card_repo(text) != "exampledb":
        return ""
    fs = card_files(text)
    policy = "scripts/verify-policy.json"
    if any(fnmatch.fnmatch(policy, f) or policy.startswith(f.rstrip("/") + "/") for f in fs):
        return ""
    src = [f for f in fs if f.startswith("src/") and f.endswith((".zig", "**"))]
    if not src:
        return ""
    _, path, ref = resolve_repo(_card_repo_raw(text))
    m = re.search(r"(?m)^BASE:\s*(\S+)", text) or re.search(
        r"(?m)^WORKTREE:.*\bbase[ =:]+([\w./-]+)", text
    )
    if m:
        ref = m.group(1).rstrip(".")
    tree, _, err = _repo_tree_at(path, ref)
    if err:
        print("WARN %s: policy-file check skipped (%s)" % (cid, " ".join(err.split())))
        return ""
    said = " ".join(re.findall(r"(?m)^\s*(?:FILES|NEW|TESTFILES):(.*)$", text))
    new = []
    for f in src:
        if any(c in f for c in "*?["):
            if re.search(re.escape(f) + r"[`'\"]?[ \t]*\(new\)", said):
                new.append(f)
        elif f not in tree:
            new.append(f)
    if not new:
        return ""
    return (
        "new source file %s: add %s to FILES and `python3 scripts/check_boundaries.py` to TEST"
        % (" ".join(new), policy)
    )


DONE_COMMON = ("program", "closed", "shopapp", "web", "card")
_DONE_WARNED = set()


def done_match(text):
    if str(_HERE) not in sys.path:
        sys.path.insert(0, str(_HERE))
    import donelib

    low = text.lower()
    hit = None
    for key, pats in donelib.entries():
        common = [w for w in DONE_COMMON if any(p.search(w) for p in pats)]
        if common and key not in _DONE_WARNED and any(p.search(low) for p in pats):
            _DONE_WARNED.add(key)
            print("WARN DONE item %s: common keyword %s not counted" % (key, ", ".join(common)))
        if not hit and any(
            p.search(low) for p in pats if not any(p.search(w) for w in DONE_COMMON)
        ):
            hit = key
    return hit


def briefcheck_one(cid, path, text, sibs, trees=None):
    out = []
    sl = selfland_refusal(cid, text, brief_cwd(text))
    if sl:
        out.append(("SELFLAND", sl))
    rest = cid.split("-", 1)[-1]
    if not re.search(r"^J|[-_]J|^(TF|INT)[0-9]*(-|$)|-(TF|INT)[0-9]*(-|$)", rest):
        first = text.splitlines()[0] if text else ""
        k = done_match("%s %s" % (cid, first))
        if k:
            ro = re.search(r"(?m)^REOPEN: (private/orders/\S+)", text)
            if not (ro and (D / ro.group(1)).exists()):
                out.append(
                    (
                        "DONE",
                        "matches DONE item %s: add `REOPEN: private/orders/<existing file>`" % k,
                    )
                )
    ag = extlaneci_refusal(text)
    if ag:
        out.append(("EXTLANECI", ag))
    if not os.environ.get("DUP_OK"):
        card = parse_card(str(path))
        card["id"] = cid
        rk = repo_of(card)
        if rk in _DUP_REPOS:
            try:
                asof = parse_asof(None)
                hits = dupcheck(
                    card, rk, asof, fetch=True, exclude=set(sibs) | round_siblings(card, asof)
                )
            except Exception as e:
                print("WARN %s dupcheck error: %s" % (cid, str(e)[:160]))
                hits = []
            if hits:
                s_, o_, d_ = hits[0]
                out.append(("DUP", "original=%s %s: %s" % (o_, s_, d_)))
    fr = files_refusal(cid, text)
    if fr:
        out.append(("FILES", fr.split(": ", 1)[-1]))
    if (
        not os.environ.get("FILESEXIST_OK")
        and not re.search(r"(?mi)^ROLE:[ \t]*(cutter|orchestrator)", text)
        and "CUT" not in cid
    ):
        if trees is None:
            trees = {}
        for reason in check_files(cid, text, trees, strict=False):
            out.append(("FILES", reason))
    pol = (
        ""
        if re.search(r"(?mi)^ROLE:[ \t]*(cutter|orchestrator)", text) or "CUT" in cid
        else policyfile_refusal(cid, text)
    )
    if pol:
        out.append(("POLICY-FILE", pol))
    if (
        not os.environ.get("TESTNEIGHBOR_OK")
        and not re.search(r"(?mi)^ROLE:[ \t]*(cutter|orchestrator)", text)
        and "CUT" not in cid
    ):
        for reason in testneighbor_refusals(cid, text):
            out.append(("TESTNEIGHBOR", reason))
    if (
        not os.environ.get("FILESNEIGHBOR_OK")
        and not re.search(r"(?mi)^ROLE:[ \t]*(cutter|orchestrator)", text)
        and "CUT" not in cid
    ):
        for reason in filesneighbor_refusals(cid, text):
            out.append(("FILESNEIGHBOR", reason))
    sr = services_refusal(cid, text)
    if sr:
        out.append(("SERVICES", sr.split(": ", 1)[-1]))
    rr = runner_refusal(cid, text)
    if rr:
        out.append(("RUNNER", rr.split(": ", 1)[-1]))
    if not os.environ.get("DATASAFE_OK"):
        miss = datasafe_missing(text)
        if miss:
            out.append(
                (
                    "DATASAFE",
                    "data-touching card lacks `DATASAFE: P1..P4` (missing %s)" % " ".join(miss),
                )
            )
    if not os.environ.get("TESTARGS_OK"):
        ta = testargs_refusal(text)
        if ta:
            out.append(("TESTARGS", ta))
    tcn = testcount_refusal(text)
    if tcn:
        out.append(("TEST", tcn))
    tsx = testsyntax_refusal(text)
    if tsx:
        out.append(("TEST", tsx))
    pgx = pgtest_refusal(text)
    if pgx:
        out.append(("PGTEST", pgx))
    sux = suite_refusal(cid, text)
    if sux:
        out.append(("SUITE", sux.removeprefix("WHY:SUITE ")))
    fpf = fullpar_filter_refusal(text)
    if fpf:
        out.append(("FULLPAR-FILTER", fpf))
    tln = testline_refusal(text)
    if tln:
        out.append(("TESTLINE", "TEST must be a runnable shell command: %s" % tln))
    if not os.environ.get("TESTCMD_OK"):
        tcr = testcmd_refusal(text)
        if tcr:
            out.append(("TESTCMD", tcr))
    if not os.environ.get("TESTSCRIPT_OK"):
        tsr = testscript_refusal(text)
        if tsr:
            out.append(("TESTCMD", tsr))
    for tl in re.findall(r"(?m)^TEST:[ \t]*(.*)$", text):
        if "`" not in tl and "->" in tl:
            print(
                "WARN %s: TEST line has '->' without backticks: put the command in backticks" % cid
            )
            break
    if re.search(r"(?m)^(?:OUT|FILES|ACCEPT|RESULT):.*?/opt/mdaai/work/tmp/", text):
        print(
            "WARN %s: output in scratch /opt/mdaai/work/tmp/<x>: scratch is not kept; use OUT: state/out/%s/ or /opt/mdaai/work/artifacts/%s/"
            % (cid, cid, cid)
        )
    if not os.environ.get("HOLDREASON_OK"):
        for reason in hold_reason_refusals(text):
            out.append(("WAITREASON", reason))
    cl = cutter_lastline_refusal(cid, text)
    if cl:
        out.append(("CUTLINE", cl))
    if (
        not os.environ.get("TESTFILES_OK")
        and not re.search(r"(?mi)^ROLE:[ \t]*(cutter|orchestrator)", text)
        and "CUT" not in cid
    ):
        rc, o = _run_py("testfiles_gate.py", "check", str(path), "--id", cid)
        if rc == 9:
            first = next((l for l in o.splitlines() if l.startswith("REFUSED")), o[:200])
            out.append(("TESTFILES", re.sub(r"^REFUSED \S+ WHY:TESTFILES\s*", "", first)))
        elif rc != 0:
            print("WARN %s testfiles gate error: %s" % (cid, o[:160]))
    return out


def cmd_briefcheck(a):
    items = []
    briefs = list(a.brief)
    round_ids = {x.strip() for x in (a.round or "").split(",") if x.strip()}
    if a.all:
        d = Path(a.all)
        if not d.is_dir():
            print("ERROR briefcheck: no brief dir %s" % a.all, file=sys.stderr)
            return 2
        have = {str(Path(b).resolve()) for b in briefs}
        if round_ids:
            for cid in sorted(round_ids):
                if "/" in cid or "\\" in cid or cid in (".", ".."):
                    continue
                for cand in (d / ("%s.brief.md" % cid), d / ("%s.md" % cid)):
                    if cand.is_file():
                        rp = str(cand.resolve())
                        if rp not in have:
                            briefs.append(str(cand))
                            have.add(rp)
                        break
        else:
            rp_d = d.resolve()
            if rp_d == (D / "state/workers").resolve() or rp_d.parts[-2:] == ("state", "workers"):
                print(
                    "ERROR briefcheck: --all %s requires --round <ids> (shared state/workers dir)"
                    % a.all,
                    file=sys.stderr,
                )
                return 2
            briefs += [str(x) for x in sorted(d.glob("*.md")) if str(x.resolve()) not in have]
    if not briefs:
        print("ERROR briefcheck: no briefs (give brief files or --all <dir>)", file=sys.stderr)
        return 2
    for b in briefs:
        p = Path(b)
        if not p.is_file():
            print("ERROR briefcheck: no brief file %s" % b, file=sys.stderr)
            return 2
        items.append((p.name.split(".")[0], p, p.read_text(errors="replace")))
    sibs = round_ids | {i[0] for i in items}
    refused = {}
    trees = {}
    skip_round = bool(os.environ.get("ROUND_OK"))
    for cid, p, t in items:
        for w_ in hold_line_warns(t):
            print("WARN %s %s" % (cid, w_))
        for why, reason in briefcheck_one(cid, p, t, sibs, trees=trees):
            refused.setdefault(cid, []).append((why, reason))
        if not skip_round:
            for rp in rounds_of(cid):
                ov, sz = roundcheck(round_cards([str(rp)]))
                mine = lambda l, c=cid: re.search(r"(^|\s)%s\s" % re.escape(c), l)
                refused.setdefault(cid, []).extend(("OVERLAP", l) for l in ov if mine(l))
                refused.setdefault(cid, []).extend(("SIZE", l) for l in sz if mine(l))
    if (
        len(items) > 1 and not skip_round
    ):
        ov, sz = roundcheck(round_cards([str(p) for _, p, _ in items]))
        for cid, _, _ in items:
            mine = lambda l, c=cid: re.search(r"(^|\s)%s\s" % re.escape(c), l)
            refused.setdefault(cid, []).extend(("OVERLAP", l) for l in ov if mine(l))
            refused.setdefault(cid, []).extend(("SIZE", l) for l in sz if mine(l))
    if not os.environ.get(
        "DUP_OK"
    ):
        seen = []
        for cid, p, _t in items:
            card = parse_card(str(p))
            card["id"] = cid
            rk = repo_of(card)
            if rk in _DUP_REPOS:
                for oid, oc, ork in seen:
                    if ork != rk:
                        continue
                    ok, det = similar(
                        card["title"], card["files"], oc["title"], oc["files"], strict=True
                    )
                    if ok:
                        refused.setdefault(cid, []).append(
                            ("DUP", "original=%s SIBLING: %s" % (oid, det))
                        )
                        break
                seen.append((cid, card, rk))
    refused = {k: v for k, v in refused.items() if v}
    rc = 0
    for cid, _, _ in items:
        if cid in refused:
            rc = 9
            for why, reason in refused[cid]:
                print("REFUSED %s WHY:%s %s" % (cid, why, " ".join(reason.split())[:300]))
        else:
            print("OK %s" % cid)
    return rc


def main(argv):
    ap = argparse.ArgumentParser(prog="cutgate.py")
    sp = ap.add_subparsers(dest="cmd", required=True)
    sp.add_parser("model")
    m = sp.add_parser("modelcheck")
    m.add_argument("id")
    m.add_argument("model")
    m.add_argument("brief", nargs="?")
    d = sp.add_parser("dupcheck")
    d.add_argument("card")
    d.add_argument("--repo")
    d.add_argument("--asof")
    d.add_argument("--id")
    d.add_argument("--no-fetch", action="store_true")
    d.add_argument("--json", action="store_true")
    sp.add_parser("replay")
    tc = sp.add_parser("trigger-check")
    tc.add_argument(
        "--project", action="append", help="refuse unless the trigger names this project"
    )
    ts = sp.add_parser("trigger-set")
    ts.add_argument("order")
    ts.add_argument("hours", type=float)
    ts.add_argument(
        "projects", nargs="?", default="", help="comma list of the projects the owner named"
    )
    rc = sp.add_parser("roundcheck")
    rc.add_argument(
        "round",
        nargs="+",
        help="a round's LAUNCH.tsv, or brief .md files (one lane each unless LANE:)",
    )
    rc.add_argument("--max-files", type=int, default=MAX_CARD_FILES)
    dsp = sp.add_parser("datasafe")
    dsp.add_argument("brief")
    lc = sp.add_parser("launchcheck")
    lc.add_argument("id")
    tg = sp.add_parser("treeguard")
    tg.add_argument("repo")
    tg.add_argument("id")
    sp.add_parser("trigger-clear")
    fc = sp.add_parser("filescheck")
    fc.add_argument("brief", nargs="+")
    fd = sp.add_parser("fieldcheck")
    fd.add_argument("brief", nargs="+")
    fd.add_argument("--launch", help="LAUNCH.tsv for launch order")
    pc = sp.add_parser("prefixcheck")
    pc.add_argument("brief", nargs="+")
    tn = sp.add_parser("testneighbors")
    tn.add_argument("brief", nargs="+")
    bc = sp.add_parser("briefcheck")
    bc.add_argument("brief", nargs="*")
    bc.add_argument(
        "--all",
        default="",
        help="check *.md briefs in this dir in one process (only --round card ids when --round is given)",
    )
    bc.add_argument(
        "--round", default="", help="comma list of the sibling card ids of this cut round"
    )
    sf = sp.add_parser("selfland")
    sf.add_argument("id")
    sf.add_argument("brief")
    sf.add_argument("cwd", nargs="?", default="")
    shc = sp.add_parser("sharecheck")
    shc.add_argument("round", nargs="+")
    oc = sp.add_parser("overlapcheck")
    oc.add_argument("launch")
    a = ap.parse_args(argv)
    if a.cmd == "model":
        print(cutter_model())
        return 0
    return {
        "modelcheck": cmd_modelcheck,
        "dupcheck": cmd_dupcheck,
        "replay": cmd_replay,
        "trigger-check": cmd_trigger_check,
        "trigger-set": cmd_trigger_set,
        "trigger-clear": cmd_trigger_clear,
        "roundcheck": cmd_roundcheck,
        "launchcheck": cmd_launchcheck,
        "treeguard": cmd_treeguard,
        "datasafe": cmd_datasafe,
        "filescheck": cmd_filescheck,
        "fieldcheck": cmd_fieldcheck,
        "prefixcheck": cmd_prefixcheck,
        "overlapcheck": cmd_overlapcheck,
        "sharecheck": cmd_sharecheck,
        "briefcheck": cmd_briefcheck,
        "testneighbors": cmd_testneighbors,
        "selfland": cmd_selfland,
    }[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
