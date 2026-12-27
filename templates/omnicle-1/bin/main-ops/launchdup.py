#!/usr/bin/env python3
# launchdup.py: compares a new brief with earlier ones and flags work that looks already taken.
# The worker launcher calls it before a worker starts.
# Without it, two workers can be paid to do the same job.
import argparse, importlib.util, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("MDAAI_STATE_DIR", "/opt/mdaai/hq/state")
LEDGER = os.environ.get("LAUNCHDUP_LEDGER", STATE + "/cards/LEDGER.tsv")
WORKERS = os.environ.get("LAUNCHDUP_WORKERS", STATE + "/workers")
OUT = os.environ.get("LAUNCHDUP_OUT", STATE + "/out")
JACCARD = 0.40
TITLE_Q = 0.30
TITLE_ISSUE = (
    0.50
)
TITLE_ISSUE_CUT = 0.30
FRESH_H = 24.0
LIVE = {"CUT", "HOLD", "LAUNCHED", "DID-UNLANDED"}
RECENT = {"LANDED", "DONE"}
DEAD = {"ABANDONED", "DIDNT", "SUPERSEDED"}

_spec = importlib.util.spec_from_file_location("cutgate", os.path.join(HERE, "cutgate.py"))
cg = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cg)


def age_h(s):
    m = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?", (s or "").strip())
    if not m or not any(m.groups()):
        return 1e9
    d, h, mi = (int(x or 0) for x in m.groups())
    return d * 24 + h + mi / 60


def title_of(text):
    for line in (text or "").splitlines():
        if line.startswith("#"):
            t = line.lstrip("# ").strip()
            t = re.sub(r"^\S+\s+\([^)]*\)\s*", "", t)
            return t
    return ""


def is_round(i):
    return cg.base_id(i) != i


def is_cutter(i, text):
    return "CUT" in (i or "") or bool(
        re.search(r"^ROLE:\s*(card )?cutter", text or "", re.M | re.I)
    )


def iss_cut(i):
    m = re.fullmatch(r"ISS(\d+)[A-Z]?-CUT", i or "")
    return int(m.group(1)) if m else None


def is_judge(i):
    return bool(re.match(r"^J\d", i or ""))


def qids(text):
    return set(re.findall(r"\bQ-[A-Z][A-Z0-9]+\b", text or ""))


def jac(a, b):
    return len(a & b) / len(a | b) if a and b else 0.0


def read(p, n=60000):
    try:
        with open(p, errors="replace") as f:
            return f.read(n)
    except OSError:
        return ""


def corpus():
    c, states = {}, {}
    try:
        rows = [l.rstrip("\n").split("\t") for l in open(LEDGER, errors="replace")]
    except OSError as e:
        raise RuntimeError("ledger unreadable: %s" % e)
    for r in rows[1:]:
        if len(r) < 3:
            continue
        i, st, age = r[0], r[1], r[2]
        states[i] = st
        if st in LIVE or (st in RECENT and age_h(age) < FRESH_H):
            c[i] = [st, read("%s/%s.brief.md" % (WORKERS, i))]
    now = time.time()
    try:
        names = os.listdir(OUT)
    except OSError:
        names = []
    for n in names:
        d = os.path.join(OUT, n)
        if not n.startswith("W") or not os.path.isdir(d):
            continue
        if now - os.path.getmtime(d) > FRESH_H * 3600:
            continue
        txt = read("%s/%s.brief.md" % (WORKERS, n))
        if not txt:
            for f in ("brief.md", "PLAN.md", "README.md", "OWNER.md"):
                txt = read(os.path.join(d, f))
                if txt:
                    break
        if not txt:
            txt = " ".join(sorted(os.listdir(d)))
        if (
            states.get(n) in DEAD
        ):
            continue
        if n in c:
            if not c[n][1]:
                c[n][1] = txt
        else:
            c[n] = ["OUTDIR", txt]
    return c, states


def parents(text):
    out = set()
    for line in (text or "").splitlines():
        if line.startswith("INPUTS"):
            out |= set(re.findall(r"\b[WJ]\d{4}-[A-Z0-9]+(?:-[A-Z0-9]+)*\b", line))
    return out


def files_set(text):
    for line in (text or "").splitlines():
        if line.startswith("FILES:"):
            v = {x for x in re.split(r"[\s,]+", line[6:].strip()) if x}
            return v if v and v != {"none"} else set()
    return set()


def output_ids(text):
    out = set()
    for line in (text or "").splitlines():
        if line.startswith("OUTPUT"):
            out |= set(re.findall(r"state/out/(W\d{4}-[A-Z0-9]+(?:-[A-Z0-9]+)*)", line))
    return out


def check(brief, my):
    text = read(brief)
    if is_judge(my) or is_round(my):
        return None
    c, states = corpus()
    mybase = cg.base_id(my)
    mt = title_of(text)
    ms, mi, mq = cg.stems(mt), cg.issue_refs(text), qids(text)
    par = {p for p in parents(text) if states.get(p) in DEAD or states.get(cg.base_id(p)) in DEAD}
    best = None
    warn = None
    myfiles, myout = files_set(text), output_ids(text)
    my_cut = is_cutter(my, text)
    for oid, (st, otext) in sorted(c.items()):
        if oid == my or is_judge(oid) or is_round(oid) or cg.base_id(oid) == mybase or oid in par:
            continue
        if not my_cut and is_cutter(oid, otext):
            continue
        if iss_cut(my) is not None and iss_cut(oid) is not None:
            if iss_cut(my) != iss_cut(oid):
                continue
            if best is None or best[2] < 1.0:
                best = (oid, "same issue cutter #%d" % iss_cut(my), 1.0, st)
            continue
        ot = title_of(otext)
        os_ = cg.stems(ot)
        j = jac(ms, os_)
        sig = None
        shared_i = mi & cg.issue_refs(otext)
        shared_q = mq & qids(otext)
        need_i = TITLE_ISSUE_CUT if is_cutter(my, text) != is_cutter(oid, otext) else TITLE_ISSUE
        if shared_i and j >= need_i:
            sig = "issue #%s + title %.2f" % (min(shared_i), j)
        elif shared_q and j >= TITLE_Q:
            sig = "question %s + title %.2f" % (",".join(sorted(shared_q)), j)
        elif oid in myout and oid != my:
            sig = "OUTPUT names existing state/out/%s/" % oid
            j = max(j, 1.0)
        elif myfiles and myfiles == files_set(otext) and (parents(text) & parents(otext)):
            sig = "same FILES + same parent %s" % ",".join(sorted(parents(text) & parents(otext)))
            j = max(j, 0.9)
        elif j >= JACCARD:
            if warn is None or j > warn[2]:
                warn = (oid, "title jaccard %.2f, no hard evidence" % j, j, st)
        if sig and (best is None or j > best[2]):
            best = (oid, sig, j, st)
    if not best and warn:
        print(
            "WARN launchdup %s similar to %s (%s, %s): not refused"
            % (my, warn[0], warn[3], warn[1]),
            file=sys.stderr,
        )
    return best


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["check"])
    ap.add_argument("brief")
    ap.add_argument("--id", required=True)
    a = ap.parse_args()
    try:
        r = check(a.brief, a.id)
    except Exception as e:
        print("launchdup error: %s" % e)
        return 2
    if r:
        print("REFUSED %s WHY:DUP %s (%s, %s)" % (a.id, r[0], r[3], r[1]))
        return 3
    return 0


if __name__ == "__main__":
    sys.exit(main())
