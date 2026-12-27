# holdlines.py: reads "waiting for another card" notes and tells if the awaited cards have landed.
# Used by the lander and card-ledger.
# Without it, a card can stay on hold long after the thing it waited for is merged.
import os
import re

ROOT = os.environ.get("MDAAI_ROOT", "/opt/mdaai/hq")


def set_root(root):
    global ROOT, _inbox_landed
    ROOT = str(root)
    _inbox_landed = None


HOLD_START = re.compile(r"^HOLD: dependency wait\b")
HOLD_RE = re.compile(r"^HOLD: dependency wait\b.*?:\s*(.*?)\s+not landed")
AFTER_NOTE_RE = re.compile(r"^\s*:\s*(.*?)\s+not landed")
ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]*")


FEED_START = "HOLD: FEED waits for "
FEED_RE = re.compile(
    r"HOLD: FEED waits for (?P<ids>[^\s,;]+(?:, ?[^\s,;]+)*)"
    r"(?: to land(?:, one after the other)?(?: \(owner order [0-9-]+\))?)?"
    r"(?:; the feeder removes this line and launches)?"
)


def is_wait_line(line):
    return bool(HOLD_START.match(line)) or line.startswith(FEED_START)


def feed_deps(line):
    m = FEED_RE.fullmatch(" ".join(line.split()))
    if not m:
        return []
    ids = [t.strip() for t in m["ids"].split(",")]
    return ids if all(is_card_id(t) for t in ids) else []


def parse_hold(line2):
    m = HOLD_START.match(line2)
    if not m:
        return None, None
    rest = line2[m.end() :]
    if rest.lstrip().startswith("("):
        i = rest.index("(")
        depth = 0
        for j in range(i, len(rest)):
            if rest[j] == "(":
                depth += 1
            elif rest[j] == ")":
                depth -= 1
                if depth == 0:
                    break
        else:
            return "bad", "unbalanced '(' in HOLD note"
        mm = AFTER_NOTE_RE.match(rest[j + 1 :])
    else:
        mm = HOLD_RE.match(line2)
    if not mm:
        return "bad", "no ': <IDs> not landed' after the HOLD note"
    return "ok", mm[1]


def read_ledger():
    led = {}
    try:
        with open(os.path.join(ROOT, "state/cards/LEDGER.tsv")) as f:
            for ln in f:
                if ln.startswith("#"):
                    continue
                c = ln.rstrip("\n").split("\t")
                if len(c) > 1:
                    led[c[0]] = (
                        c[1],
                        c[4] if len(c) > 4 else "",
                        " ".join(c[6:]) if len(c) > 6 else "",
                    )
    except OSError:
        pass
    return led


SUCC_RE = re.compile(
    r"(?:superseded by|continues as|continued as|continued in)\s+[`'\"]?([A-Za-z0-9][A-Za-z0-9_.-]*)",
    re.I,
)
REDIR_RE = re.compile(r"^autoland:redirect>\s*([A-Za-z0-9][A-Za-z0-9_.-]*)")


def _cid(t):
    t = t.rstrip(".-_")
    return t if is_card_id(t) else None


def successors(state, owner, evidence):
    out = []
    if state in ("SUPERSEDED", "ABANDONED"):
        out += [x for x in (_cid(m) for m in SUCC_RE.findall(evidence)) if x]
    m = REDIR_RE.match(owner)
    if m and _cid(m[1]):
        out.append(_cid(m[1]))
    return out


PARENT_RE = re.compile(r"^(.+)-(?:R|AF|ACI)[0-9]+$")
INBOX_LANDED_RE = re.compile(r"\bLANDED (\S+) .*?\blanded \1 [0-9a-f]{7,40}\b")
_inbox_landed = None


def inbox_landed():
    global _inbox_landed
    if _inbox_landed is None:
        _inbox_landed = set()
        try:
            with open(
                os.path.join(ROOT, "state/inbox/inbox.tsv"), encoding="utf-8", errors="replace"
            ) as f:
                for ln in f:
                    if "LANDED " in ln:
                        _inbox_landed.update(m.group(1) for m in INBOX_LANDED_RE.finditer(ln))
        except OSError:
            pass
    return _inbox_landed


def done_landed(d, led):
    m = PARENT_RE.match(d)
    if m and m[1] in led and led[m[1]][0] == "LANDED":
        return True
    return d in inbox_landed()


def resolve(d, led, seen=(), depth=0):
    if d in seen or depth > 8 or d not in led:
        return False, []
    state, owner, ev = led[d]
    if state == "LANDED" or (state == "DONE" and done_landed(d, led)):
        return True, []
    for s in successors(state, owner, ev):
        ok, via = resolve(s, led, seen + (d,), depth + 1)
        if ok:
            return True, [s] + via
    return False, []


def is_dead(d, led):
    r = led.get(d)
    return bool(r) and r[0] in ("SUPERSEDED", "ABANDONED") and not successors(*r)


def card_ids(text):
    return [t for t in ID_RE.findall(text) if "-" in t and re.search(r"\d", t)]


def is_card_id(t):
    return (
        bool(ID_RE.fullmatch(t))
        and "-" in t
        and bool(re.search(r"\d", t))
        and not t.upper().startswith("Q-")
    )


def non_card_tokens(text):
    toks = [t.strip(".") for t in re.split(r"[\s,+&;]+", text) if t.strip(".")]
    return [t for t in toks if t.lower() not in ("and",) and not is_card_id(t)]


def wait_satisfied(line, led=None):
    st, txt = parse_hold(line.strip())
    if st == "ok":
        deps = card_ids(txt)
        if non_card_tokens(txt):
            return False
    else:
        deps = feed_deps(line)
    if not deps:
        return False
    led = read_ledger() if led is None else led
    return all(resolve(d, led)[0] for d in deps)


def satisfied_wait_indices(lines, led=None):
    led = read_ledger() if led is None else led
    return [i for i, ln in enumerate(lines) if wait_satisfied(ln, led)]


def only_satisfied_holds(text):
    led = None
    seen = False
    for ln in text.splitlines():
        s = ln.strip().lstrip("*").strip()
        if not re.match(r"HOLD:\s*\S", s):
            continue
        seen = True
        led = read_ledger() if led is None else led
        if not wait_satisfied(s, led):
            return False
    return seen
