#!/usr/bin/env python3
# handover.py: moves finished to-do lines from the work queue into an archive file.
# Run by hand or from its own weekly timer; it only lists lines it is not sure about.
# Without it, the queue fills with done work and real open items are easy to miss.
"""holy gc for the handover notes. Stdlib only.

MOVES (never deletes) finished lines of state/main/QUEUE.md to state/main/QUEUE-ARCHIVE.md, weekly.
A to-do reads "<trigger> -> <action>". A closed card in the trigger only says the action is due, a passed date only
says it is late. A line moves only if it names nothing protected and either
  - every card in the action (right of the first "->") is LANDED, DONE or ABANDONED for more than 7 days, at least one
    is named there, the action asks for nothing beyond them, and no card elsewhere in the line is open; or
  - state/main/DONE.md holds the line's whole text (the explicit done mark).
Every other line that looks over is only listed, with the reason.
  handover.py                  dry run: prints MOVE and LIST lines, writes nothing
  handover.py --apply          move, verify, commit (mdaai-commit), one inbox line
  handover.py --back <text>    one archived line that contains <text> goes back to the queue
  handover.py --install        write and enable the Sunday 04:30 user timer
MDAAI_ROOT selects the tree (default: the tree this file is in).

It is NOT run by the daily gc engine (mode off, plan() is empty): the move is one all-or-nothing batch of lines,
the engine works candidate by candidate on paths.
"""

import collections
import contextlib
import datetime as dt
import fcntl
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

NAME = "handover"
DEFAULTS = {"mode": "off", "min_age_h": 168, "max_g": 1, "roots": {}}


def plan(ctx):
    return []


HERE = Path(__file__).resolve().parent
QUEUE = "state/main/QUEUE.md"
ARCHIVE = "state/main/QUEUE-ARCHIVE.md"
LEDGER = "state/cards/LEDGER.tsv"
DONE_MARKS = "state/main/DONE.md"
OUT = "state/out/gc-handover"
WEEK_CAP = 150
CARD_DAYS = 7
DATE_DAYS = 14
CLOSED = {"LANDED", "DONE", "ABANDONED", "SUPERSEDED"}
ACTED = {"LANDED", "DONE", "ABANDONED"}
ACTION_WORDS = set(
    "a all and autoland both card cards close closed did done it its join judge judged land landed merge merged "
    "the them then".split()
)
NEW_WORK = re.compile(r"\b(redo|re-?cut|re-?launch|continue)\b", re.I)

PROTECTED = [
    (name, re.compile(rx, re.I))
    for name, rx in (
        (
            "live-site",
            r"\b(live|prod|production|deploy\w*|www|dns|domains?|develop|web ?sites?|sites?)\b|\.(com|org|net)\b",
        ),
        (
            "money",
            r"€|\$\d|\b(eur|money|price\w*|pay\w*|paid|invoice\w*|bill\w*|cost\w*|budget\w*|"
            r"subscri\w*|stripe|bank\w*|tax\w*|quota)\b",
        ),
        (
            "security",
            r"\b(secur\w*|secrets?|keys?|tokens?|passwords?|auth\w*|cred\w*|vuln\w*|leak\w*|certs?|certificat\w*|"
            r"sudo|ssh)\b",
        ),
        (
            "standing-todo",
            r"\b(next|quiet (point|slot|hour)|guard|backlog|later|todo|from now on|every time|always|never)\b",
        ),
        (
            "data",
            r"\b(data\w*|back ?-?ups?|restore\w*|db|migrat\w*|delet\w*|wipe\w*|gdpr|bundles?|archiv\w*|loss|lost)\b",
        ),
        (
            "owner",
            r"\b(owner\w*|promis\w*|ask\w*|questions?|q\d+|q-\w+|waiting|client\w*|approv\w*)\b|\?",
        ),
    )
]
FULL_ID = re.compile(r"(?<![A-Za-z0-9])[A-Z]{1,3}\d{2,4}-[A-Z0-9]+(?:-[A-Z0-9]+)*(?![A-Za-z0-9])")
SHORT = re.compile(r"(?<![A-Za-z0-9_])[A-Z][A-Z0-9]*(?:-[A-Z0-9]+)*(?![A-Za-z0-9_])")
ISO = re.compile(r"(?<!\d)(20\d\d)-?(0[1-9]|1[0-2])-?(0[1-9]|[12]\d|3[01])(?!\d)")
DMY = re.compile(r"(?<![\d.])([0-3]\d)\.([01]\d)(?:\.(20\d\d)?)?(?![\d])")


class Abort(Exception):
    pass


class LeaveState(Abort):
    pass


def root():
    return Path(os.environ.get("MDAAI_ROOT") or HERE.parents[2])


def now():
    return float(os.environ.get("HANDOVER_GC_NOW") or time.time())


def ledger(r):
    out = {}
    for line in (r / LEDGER).read_text(encoding="utf-8").splitlines():
        f = line.split("\t")
        if len(f) < 3 or line.startswith("#") or f[0] == "id":
            continue
        m = re.fullmatch(r"(?:(\d+)d(\d+)h|(\d+)h(\d+)m|(\d+)m)", f[2])
        secs = None
        if m:
            d, dh, h, hm, mi = (int(x or 0) for x in m.groups())
            secs = d * 86400 + (dh + h) * 3600 + (hm + mi) * 60
        out[f[0]] = (f[1], secs)
    if not out:
        raise Abort("ledger is empty")
    return out


def named_cards(text, led):
    suffix = collections.defaultdict(list)
    for i in led:
        if "-" in i:
            suffix[i.split("-", 1)[1]].append(i)
    ids, unknown, strong = set(), set(), False

    def add(card):
        ids.add(card)
        ids.update(i for i in led if i.startswith(card + "-"))

    for c in FULL_ID.findall(text):
        strong = True
        if c in led:
            add(c)
        else:
            unknown.add(c)
    for c in SHORT.findall(FULL_ID.sub(" ", text)):
        digit = any(ch.isdigit() for ch in c)
        if c in led:
            add(c)
            strong = True
        elif len(c) >= 3 and c in suffix:
            for i in suffix[c]:
                add(i)
            strong = strong or (digit and len(c) >= 4)
        elif digit:
            unknown.add(c)
    return ids, unknown, strong


def dates(text, today):
    out = []
    for y, m, d in ISO.findall(text):
        with contextlib.suppress(ValueError):
            out.append(dt.date(int(y), int(m), int(d)))
    for d, m, y in DMY.findall(ISO.sub(" ", text)):
        with contextlib.suppress(ValueError):
            day = dt.date(int(y) if y else today.year, int(m), int(d))
            if not y and (day - today).days > 65:
                day = day.replace(year=today.year - 1)
            elif not y and (today - day).days > 300:
                day = day.replace(year=today.year + 1)
            out.append(day)
    return out


def over(text, led, today):
    ids, unknown, strong = named_cards(text, led)
    open_cards = unknown | {i for i in ids if led[i][0] not in CLOSED}
    if open_cards:
        return None
    if ids and strong and all((led[i][1] or 0) > CARD_DAYS * 86400 for i in ids):
        return "every card it names is closed for more than %d days: %s" % (
            CARD_DAYS,
            ", ".join(f"{i} {led[i][0]}" for i in sorted(ids)),
        )
    found = dates(text, today)
    if found and (today - max(found)).days >= DATE_DAYS:
        return "its date %s passed %d days ago and it names no open card" % (
            max(found).isoformat(),
            (today - max(found)).days,
        )
    return None


def split_items(text):
    out = []
    for n, line in enumerate(text.splitlines(keepends=True), 1):
        if out and out[-1][2] and line[:1] in " \t" and line.strip():
            out[-1] = (out[-1][0], out[-1][1] + line, True)
        else:
            out.append((n, line, line.startswith("- ")))
    return out


def action_gap(action, led):
    ids, unknown, strong = named_cards(action, led)
    if not (ids or unknown) or not (strong or unknown):
        return "the action names no card"
    open_cards = sorted(unknown | {i for i in ids if led[i][0] not in ACTED})
    if open_cards:
        return "the action names cards not landed, done or abandoned: " + ", ".join(open_cards)
    if not all((led[i][1] or 0) > CARD_DAYS * 86400 for i in ids):
        return "a card of the action is closed for %d days or less" % CARD_DAYS

    def drop(m):
        c = m.group()
        return (
            " "
            if c in led
            or (len(c) >= 4 and any(ch.isdigit() for ch in c) and named_cards(c, led)[0])
            else c
        )

    rest = SHORT.sub(drop, FULL_ID.sub(drop, action))
    extra = [w for w in re.findall(r"#?\w+", rest) if w.lower() not in ACTION_WORDS]
    if extra:
        new = NEW_WORK.search(rest)
        return (
            "the action asks for new work (%s)" % new.group()
            if new
            else "the action asks for more than its cards: " + " ".join(extra[:6])
        )
    return None


def plain(text):
    return " ".join(text.split())


def judge(chunk, led, today, done=""):
    text = plain(chunk.removeprefix("- "))
    if len(text) >= 20 and text in done:
        return "MOVE", DONE_MARKS + " names this line as done"
    trigger, arrow, action = chunk.partition("->")
    whole = over(chunk, led, today)
    if not arrow:
        return ("LIST", "no '->', so no action is proven done; " + whole) if whole else None
    gap = action_gap(action, led)
    ids, unknown, _ = named_cards(chunk, led)
    open_cards = sorted(unknown | {i for i in ids if led[i][0] not in CLOSED})
    if gap is None:
        if open_cards:
            return "LIST", "the action is done but the line names open cards: " + ", ".join(
                open_cards
            )
        return "MOVE", "every card of the action is closed for more than %d days: %s" % (
            CARD_DAYS,
            ", ".join(f"{i} {led[i][0]}" for i in sorted(named_cards(action, led)[0])),
        )
    fired = over(trigger, led, today)
    if fired:
        return "LIST", f"trigger only ({fired}); {gap}"
    return ("LIST", f"{gap}; {whole}") if whole else None


def classify(text, led, today, done=""):
    moves, listed = [], []
    done = plain(done)
    for n, chunk, item in split_items(text):
        verdict = judge(chunk, led, today, done) if item else None
        if not verdict:
            continue
        what, why = verdict
        kinds = [k for k, rx in PROTECTED if rx.search(chunk)]
        if what == "MOVE" and not kinds:
            moves.append((n, chunk, why))
        else:
            listed.append((n, chunk, why, kinds or ["not-proven"]))
    return moves, listed


def plan_lines(r, today):
    return plan_from_text(r, read(r / QUEUE), today)


def read(p):
    return p.read_bytes().decode("utf-8")


def write(p, text):
    tmp = p.with_name(f".{p.name}.{os.getpid()}")
    with open(tmp, "wb") as f:
        f.write(text.encode("utf-8"))
        f.flush()
        os.fsync(f.fileno())
    if p.exists():
        os.chmod(tmp, p.stat().st_mode & 0o7777)
    os.replace(tmp, p)
    fd = os.open(p.parent, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def items(text):
    return collections.Counter(c.rstrip("\n") for _, c, item in split_items(text) if item)


def crash(point):
    if os.environ.get("HANDOVER_GC_CRASH") == point:
        os._exit(9)


def commit(r, message):
    p = subprocess.run(
        [str(HERE.parent / "mdaai-commit"), message, "--", QUEUE, ARCHIVE],
        env=dict(os.environ, MDAAI_REPO=str(r)),
        capture_output=True,
        text=True,
    )
    if p.returncode == 4:
        return False
    if p.returncode:
        raise Abort("mdaai-commit rc %d: %s" % (p.returncode, " ".join(p.stderr.split())[-300:]))
    return True


def head(r):
    p = subprocess.run(
        ["git", "-C", str(r), "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    )
    return p.stdout.strip()


def git_show(r, rev, path):
    p = subprocess.run(
        ["git", "-C", str(r), "show", f"{rev}:{path}"],
        capture_output=True,
        check=True,
    )
    return p.stdout.decode("utf-8")


@contextlib.contextmanager
def no_handover(r):
    with open(r / "state/main/.handover.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield "the handover lock is taken"
            return
        yield (
            "a handover is under way (state/main/handover.json)"
            if (r / "state/main/handover.json").exists()
            else None
        )


@contextlib.contextmanager
def note_lock(r):
    p = r / "state/main/.note.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        yield


def keep_interrupted(r):
    out = r / OUT
    base = f"interrupted-{int(now())}"
    keep = out / base
    i = 1
    while keep.exists():
        keep = out / f"{base}-{i}"
        i += 1
    keep.mkdir(parents=True)
    for n in ("journal.json", "queue.before", "archive.before"):
        src = out / n
        if src.exists():
            os.replace(src, keep / n)
    return keep


def recover(r):
    journal = r / OUT / "journal.json"
    if not journal.exists():
        return None
    j = json.loads(journal.read_text())
    old_q, old_a = read(r / OUT / "queue.before"), read(r / OUT / "archive.before")
    need_commit = False
    with note_lock(r):
        queue, archive = read(r / QUEUE), read(r / ARCHIVE)
        if queue == old_q and archive in (old_a, old_a + j["block"]):
            if archive != old_a:
                write(r / ARCHIVE, old_a)
            journal.unlink()
            return "an interrupted run was undone"
        if queue == j["queue_after"] and archive == old_a + j["block"]:
            need_commit = True
        else:
            keep = keep_interrupted(r)
            return (
                "an interrupted run was found, the files changed since, nothing touched: check "
                + str(keep.relative_to(r))
            )
    if need_commit:
        try:
            commit(r, "holy gc: handover notes, commit of an interrupted run")
        except Abort as err:
            raise LeaveState(f"could not commit an interrupted run: {err}") from err
        if git_show(r, "HEAD", ARCHIVE) != old_a + j["block"]:
            keep = keep_interrupted(r)
            raise LeaveState(
                "interrupted run commit landed, but archive in HEAD differs; "
                f"files left untouched, check {keep.relative_to(r)}"
            )
        journal.unlink()
        return "an interrupted run was complete and is now committed"
    return None


def rollback(r, out, q, a, old_q, old_a, new_q, new_a, queue_written, err):
    cur_q, cur_a = read(q), read(a)
    if not queue_written:
        if cur_a == new_a:
            write(a, old_a)
            if read(a) != old_a:
                keep = keep_interrupted(r)
                raise LeaveState(
                    f"{err}; archive restore check failed, check {keep.relative_to(r)}"
                ) from err
        elif cur_a != old_a:
            keep = keep_interrupted(r)
            raise LeaveState(
                f"{err}; {ARCHIVE} changed concurrently, files left untouched, check {keep.relative_to(r)}"
            ) from err
        (out / "journal.json").unlink(missing_ok=True)
        return
    if cur_q == new_q and cur_a == new_a:
        write(q, old_q)
        if read(q) != old_q:
            keep = keep_interrupted(r)
            raise LeaveState(
                f"{err}; queue restore check failed, archive kept, check {keep.relative_to(r)}"
            ) from err
        write(a, old_a)
        (out / "journal.json").unlink(missing_ok=True)
        return
    clean_append = (
        cur_a == new_a
        and cur_q.startswith(new_q)
        and (not new_q or new_q.endswith("\n") or cur_q[len(new_q) :].startswith("\n"))
    )
    if clean_append:
        extra = cur_q[len(new_q) :]
        sep = (
            "\n"
            if old_q and not old_q.endswith("\n") and extra and not extra.startswith("\n")
            else ""
        )
        restored_q = old_q + sep + extra
        write(q, restored_q)
        if read(q) != restored_q:
            keep = keep_interrupted(r)
            raise LeaveState(
                f"{err}; queue restore check failed, archive kept, check {keep.relative_to(r)}"
            ) from err
        write(a, old_a)
        (out / "journal.json").unlink(missing_ok=True)
        return
    keep = keep_interrupted(r)
    raise LeaveState(
        f"{err}; files changed concurrently, left untouched (check {keep.relative_to(r)})"
    ) from err


def plan_from_text(r, queue_text, today):
    done = read(r / DONE_MARKS) if (r / DONE_MARKS).exists() else ""
    return classify(queue_text, ledger(r), today, done)


def move(r, today, stamp, week=0):
    q, a = r / QUEUE, r / ARCHIVE
    out = r / OUT
    queue_written = False
    journal_written = False
    committed = False
    old_q = old_a = new_q = new_a = ""
    moves, listed = [], []
    try:
        with note_lock(r):
            old_q, old_a = read(q), read(a)
            moves, listed = plan_from_text(r, old_q, today)
            if not moves:
                return "-", moves, listed, False
            if week + len(moves) > WEEK_CAP:
                return "-", moves, listed, True
            gone = {n for n, _, _ in moves}
            new_q = "".join(c for n, c, _ in split_items(old_q) if n not in gone)
            block = "" if old_a.endswith("\n") or not old_a else "\n"
            block += f"## cut {stamp} by holy gc (handover)\n"
            for n, chunk, why in moves:
                block += chunk.rstrip("\n") + f"\n  ^ L{n}: {why}\n"
            new_a = old_a + block
            write(out / "queue.before", old_q)
            write(out / "archive.before", old_a)
            write(out / "journal.json", json.dumps({"block": block, "queue_after": new_q}))
            journal_written = True
            write(a, new_a)
            if read(a) != new_a:
                raise Abort("the archive did not read back as written")
            crash("after-archive")
            if read(q) != old_q:
                raise Abort("the queue changed while the archive was written")
            write(q, new_q)
            queue_written = True
            crash("after-queue")
            added = read(a)[len(old_a) :]
            moved = collections.Counter(c.rstrip("\n") for _, c, _ in moves)
            in_archive = items(re.sub(r"(?m)^  \^ L\d+: .*\n", "", added))
            if in_archive != moved or items(old_q) != items(read(q)) + in_archive:
                raise Abort("line count before differs from queue + archive after")
        committed = commit(
            r, f"holy gc: {len(moves)} finished handover lines moved to QUEUE-ARCHIVE.md"
        )
        if not committed:
            raise Abort("mdaai-commit found nothing to commit")
    except BaseException as err:
        if not committed and journal_written:
            with note_lock(r):
                rollback(r, out, q, a, old_q, old_a, new_q, new_a, queue_written, err)
        raise
    sha = head(r)
    try:
        committed_a = git_show(r, "HEAD", ARCHIVE)
    except Exception as err:
        keep = keep_interrupted(r)
        raise LeaveState(
            f"commit {sha[:9]} landed, but {ARCHIVE} could not be read from HEAD; "
            f"files left untouched, check {keep.relative_to(r)}"
        ) from err
    if committed_a != new_a:
        keep = keep_interrupted(r)
        raise LeaveState(
            f"commit {sha[:9]} landed, but {ARCHIVE} in HEAD differs; "
            f"files left untouched, check {keep.relative_to(r)}"
        )
    (out / "journal.json").unlink(missing_ok=True)
    return sha, moves, listed, False


def pack_size(r):
    tool = r / "bin/main-ops/handover-pack"
    if tool.exists():
        with contextlib.suppress(OSError, subprocess.SubprocessError):
            p = subprocess.run(
                [sys.executable, str(tool), "size", "--next"],
                env=dict(os.environ, MDAAI_ROOT=str(r)),
                capture_output=True,
                text=True,
                timeout=120,
            )
            m = re.search(r"PACK SIZE ([\d.]+ KB)", p.stdout)
            if m:
                return "pack " + m.group(1)
    return "pack size unknown, queue %.1f KB" % ((r / QUEUE).stat().st_size / 1000)


def inbox(r, status, text):
    p = Path(os.environ.get("GC_INBOX") or r / "state/inbox/inbox.tsv")
    p.parent.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.fromtimestamp(now()).strftime("%Y-%m-%d %H:%M:%S")
    with open(p.parent / ".bg.lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(p, "a", encoding="utf-8") as f:
            f.write(f"{ts}\thelper\tGC-handover\t{status}\t-\t{text}\t{OUT}/last.txt\n")


def moved_this_week(r):
    p = r / OUT / "moves.tsv"
    if not p.exists():
        return 0
    rows = (line.split("\t") for line in p.read_text().splitlines())
    return sum(int(f[1]) for f in rows if now() - float(f[0]) < 6.5 * 86400)


def report(moves, listed):
    lines = [f"MOVE L{n}: {why}\n  {chunk.rstrip()}" for n, chunk, why in moves]
    lines += [
        f"LIST L{n} [{','.join(kinds)}]: {why}\n  {chunk.rstrip()}"
        for n, chunk, why, kinds in listed
    ]
    return "".join(x + "\n" for x in lines)


def run(apply_):
    r = root()
    today = dt.date.fromtimestamp(now())
    if not apply_:
        moves, listed = plan_lines(r, today)
        sys.stdout.write(report(moves, listed))
        cap = (
            "" if len(moves) <= WEEK_CAP else f" (over {WEEK_CAP}: an apply run would move nothing)"
        )
        print(f"DRY would move {len(moves)}{cap}, list {len(listed)}, {pack_size(r)}")
        return 0
    (r / OUT).mkdir(parents=True, exist_ok=True)
    with no_handover(r) as busy:
        if busy:
            inbox(r, "DIDNT", f"nothing moved: {busy}; next run in a week")
            print(f"HELD {busy}")
            return 0
        try:
            note = recover(r)
            if note:
                inbox(r, "ALARM", note)
            with note_lock(r):
                moves, listed = plan_lines(r, today)
            write(r / OUT / "last.txt", report(moves, listed))
            week = moved_this_week(r)
            if week + len(moves) > WEEK_CAP:
                text = (
                    f"nothing moved: {len(moves)} lines are over and {week} moved this week, limit {WEEK_CAP}; "
                    f"listed {len(listed)}, {pack_size(r)}"
                )
                inbox(r, "ALARM", text)
                print(text)
                return 1
            sha = "-"
            if moves:
                commit(r, "holy gc: handover notes as they were before the weekly trim")
                sha, moves, listed, over_cap = move(r, today, today.isoformat(), week)
                write(r / OUT / "last.txt", report(moves, listed))
                if over_cap:
                    text = (
                        f"nothing moved: {len(moves)} lines are over and {week} moved this week, limit {WEEK_CAP}; "
                        f"listed {len(listed)}, {pack_size(r)}"
                    )
                    inbox(r, "ALARM", text)
                    print(text)
                    return 1
                if sha != "-":
                    with open(r / OUT / "moves.tsv", "a") as f:
                        f.write(f"{now():.0f}\t{len(moves)}\t{sha}\n")
            text = f"moved {len(moves)}, listed {len(listed)}, {pack_size(r)}, commit {sha[:9]}"
            if moves:
                text += "; a line back: handover.py --back '<text>'"
            inbox(r, "DID", text)
            print(text)
            return 0
        except LeaveState as e:
            text = f"failed, files left untouched: {' '.join(str(e).split())[:300]}"
            inbox(r, "ALARM", text)
            print(text)
            return 1
        except Exception as e:
            text = f"failed, nothing moved: {' '.join(str(e).split())[:300]}"
            inbox(r, "ALARM", text)
            print(text)
            return 1


def back(needle):
    r = root()
    with no_handover(r) as busy:
        if busy:
            print(f"REFUSE {busy}")
            return 1
        with note_lock(r):
            queue = read(r / QUEUE)
            found = sorted(c for c in items(read(r / ARCHIVE)) if needle in c)
            found = list(dict.fromkeys(re.sub(r"\n  \^ L\d+: .*", "", c) for c in found))
            found = [c for c in found if c not in items(queue)]
            if len(found) != 1:
                print(
                    f"REFUSE {len(found)} archived lines match and are not in the queue (need exactly 1)"
                )
                for c in found[:20]:
                    print(c)
                return 1
            target = found[0]
        try:
            commit(r, "holy gc: handover notes before a line goes back")
        except Abort as e:
            print(f"FAILED before restoring line: {' '.join(str(e).split())[:300]}")
            return 1
        with note_lock(r):
            queue = read(r / QUEUE)
            if target in items(queue):
                print("REFUSE 0 archived lines match and are not in the queue (need exactly 1)")
                return 1
            sep = "" if queue.endswith("\n") or not queue else "\n"
            new_q = queue + sep + target + "\n"
            write(r / QUEUE, new_q)
            if read(r / QUEUE) != new_q:
                print("FAILED queue did not read back as written")
                return 1
        try:
            commit(r, "holy gc: one handover line back from QUEUE-ARCHIVE.md")
        except Abort as e:
            print(
                f"FAILED commit after writing line to {QUEUE} (line kept in queue, uncommitted): "
                f"{' '.join(str(e).split())[:300]}"
            )
            return 1
        print("BACK " + target)
        return 0


def units():
    tool = root() / "bin/main-ops/gc_plugins/handover.py"
    return {
        "mdaai-gc-handover.service": "[Unit]\nDescription=MDAAI-HQ holy gc: weekly trim of the handover notes\n\n"
        f"[Service]\nType=oneshot\nExecStart=/usr/bin/python3 -I {tool} --apply\nNice=19\n",
        "mdaai-gc-handover.timer": "[Unit]\nDescription=MDAAI-HQ weekly trim of the handover notes\n\n"
        "[Timer]\nOnCalendar=Sun *-*-* 04:30\nPersistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n",
    }


def install():
    d = Path.home() / ".config/systemd/user"
    d.mkdir(parents=True, exist_ok=True)
    for name, text in units().items():
        write(d / name, text)
    subprocess.run(["systemctl", "--user", "daemon-reload"], check=True)
    subprocess.run(
        ["systemctl", "--user", "enable", "--now", "mdaai-gc-handover.timer"], check=True
    )
    print("installed mdaai-gc-handover.timer")
    return 0


def main(argv):
    if argv == []:
        return run(False)
    if argv == ["--apply"]:
        return run(True)
    if len(argv) == 2 and argv[0] == "--back" and argv[1].strip():
        return back(argv[1])
    if argv == ["--install"]:
        return install()
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
