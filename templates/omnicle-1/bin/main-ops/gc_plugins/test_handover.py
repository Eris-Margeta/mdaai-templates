# test_handover.py: tests the cleanup plugin that archives finished lines of the handover to-do list.
# Run by hand after changing that plugin.
# It guards against losing open or newly added to-dos while old ones are moved.
import datetime as dt
import fcntl
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import handover as H

NOW = dt.datetime(2030, 6, 25, 12).timestamp()
TODAY = dt.date(2030, 6, 25)
LED = {
    "W9999-CARD2172": ("LANDED", 20 * 86400),
    "W9999-CARD5781": ("DONE", 8 * 86400),
    "W9999-CARD4468": ("ABANDONED", 9 * 86400),
    "W9999-CARD2138": ("SUPERSEDED", 9 * 86400),
    "W9999-CARD2397": ("LANDED", 2 * 86400),
    "W9999-CARD6727": ("LAUNCHED", 600),
    "W9999-CARD7184": ("ABANDONED-UNMERGED", 20 * 86400),
    "W9999-CARD3384": ("SUPERSEDED", 20 * 86400),
    "W9999-CARD3384-AF1": ("LAUNCHED", 600),
    "W9999-TASK70": ("ABANDONED", 20 * 86400),
}
HEADER = "# QUEUE (header)\n"
DONE1 = "- W9999-CARD2172 DID -> judge W9999-CARD2172\n"
DONE2 = "- W9999-CARD5781 done -> close W9999-CARD4468 + W9999-CARD5781\n"
LIVE = "- W9999-CARD6727 DID -> join\n"
MONEY = "- W9999-CARD2172 DID -> send the invoice\n"


def git(r, *a):
    return subprocess.run(
        ["git", "-C", str(r), *a], capture_output=True, text=True, check=True
    ).stdout


def snap(r):
    return (r / H.QUEUE).read_text(), (r / H.ARCHIVE).read_text()


def inbox(r):
    return (r / "state/inbox/inbox.tsv").read_text()


class Base(unittest.TestCase):
    def make(self, queue=HEADER + DONE1 + LIVE + DONE2 + MONEY):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        r = Path(tmp.name)
        for d in ("state/main", "state/cards", "state/out"):
            (r / d).mkdir(parents=True)
        (r / H.QUEUE).write_text(queue)
        (r / H.ARCHIVE).write_text("# archive\n- older line\n  ^ L1: x\n")
        rows = "".join(
            f"{i}\t{s}\t{f'{a // 86400}d00h' if a >= 86400 else '10m'}\t-\n"
            for i, (s, a) in LED.items()
        )
        (r / H.LEDGER).write_text("# card-ledger\nid\tstate\tage\tlane\n" + rows)
        (r / ".gitignore").write_text(
            "state/out/\nstate/inbox/\nstate/main/.handover.lock\nstate/main/.note.lock\nstate/main/.NOW.lock\n"
        )
        git(r, "init", "-q")
        git(r, "config", "user.name", "t")
        git(r, "config", "user.email", "t@localhost")
        git(r, "config", "core.hooksPath", "/dev/null")
        git(r, "add", "-A")
        git(r, "commit", "-qm", "start")
        env = mock.patch.dict(os.environ, {"MDAAI_ROOT": str(r), "HANDOVER_GC_NOW": str(NOW)})
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("GC_INBOX", None)
        return r


REAL = {
    11: "- tonight Nightlane night lane -> redo the rejected cards AB11 AB12 AB13 AB14 AB15 (fresh cards from their intent, judged)\n",
    16: "- W9999-CARD3899-R2 DID -> launch examplelib card (opus): a failing test (NL-AB rejected) root cause+fix AND the land lock (NL-AB21): lock timeout/holder alarm\n",
    32: "- tomorrow 07.06 08:00 -> run the report + push it to the example repo; record the result in REPORT.md\n",
    102: "- 15.06 12:00 shopapp cut trigger -> AB20 recut: split the page test (#1) + verify #2; land the AB20 parts with a green test\n",
}
REAL_LED = {
    i: ("LANDED", 30 * 86400)
    for i in (
        "W9999-AB11 W9999-AB12 W9999-AB13 W9999-AB14 W9999-AB15 W9999-CARD3899-R2 W9999-NL-AB W9999-NL-AB21 "
        "W9999-AB20"
    ).split()
}


class ActionRule(unittest.TestCase):
    def test_real_lines_are_listed(self):
        for n, reason in (
            (11, "new work (redo)"),
            (16, "trigger only"),
            (32, "trigger only"),
            (102, "new work (recut)"),
        ):
            with self.subTest(line=n):
                moves, listed = H.classify(REAL[n], REAL_LED, TODAY)
                self.assertEqual(moves, [])
                self.assertEqual(len(listed), 1)
                self.assertIn(reason, listed[0][2])

    def test_move_needs_all_of_the_action(self):
        for line in (
            "- W9999-CARD6727 DID -> judge W9999-CARD2172",
            "- W9999-CARD2172 DID -> join",
            "- W9999-CARD2172 DID -> judge W9999-CARD2138",
            "- W9999-CARD2172 DID -> judge W9999-CARD2397",
            "- W9999-CARD2172 DID -> judge W9999-CARD6727",
            "- W9999-CARD2172 DID -> land W9999-CARD2172 and write the report",
            "- W9999-CARD2172 DID -> land W9999-CARD2172, verify #321",
            "- W9999-CARD2172 DID -> relaunch W9999-CARD2172",
            "- W9999-CARD2172 DID -> re-cut W9999-CARD2172",
            "- W9999-CARD2172 DID -> continue W9999-CARD2172",
            "- W9999-CARD2172 DID -> judge W9999-CARD2172\n  then tell the helpers",
            "- W9999-CARD2172 done",
            "- on 01.06 -> run the thing",
        ):
            with self.subTest(line=line):
                moves, listed = H.classify(line + "\n", LED, TODAY)
                self.assertEqual(moves, [])
                self.assertEqual(len(listed), 1)
        for line in ("- W9999-CARD6727 DID -> join", "- when the disk is free -> x"):
            with self.subTest(line=line):
                self.assertEqual(H.classify(line + "\n", LED, TODAY), ([], []))
        self.assertEqual(len(H.classify(DONE1 + DONE2, LED, TODAY)[0]), 2)

    def test_done_mark(self):
        line = "- tomorrow 07.06 -> run the report and record it\n"
        done = "- 08.06 | STAMPS | tomorrow 07.06 -> run the report and record it | evidence\n"
        self.assertEqual(len(H.classify(line, LED, TODAY, done)[0]), 1)
        self.assertEqual(H.classify(line, LED, TODAY, "- run the report\n")[0], [])
        money = "- tomorrow 07.06 -> send the invoice and record it\n"
        self.assertEqual(H.classify(money, LED, TODAY, money[2:])[0], [])


class Rules(unittest.TestCase):
    def test_over(self):
        for line in (
            "- W9999-CARD2172 DID -> x",
            "- W9999-CARD5781 DID -> x",
            "- W9999-CARD4468 then x",
            "- W9999-CARD2138 then x",
            "- TASK70 DID -> x",
            "- on 11.06. run the thing",
            "- on 2030-06-01 run the thing",
            "- W9999-CARD2397 after 01.06 -> x",
        ):
            with self.subTest(line=line):
                self.assertTrue(H.over(line, LED, TODAY))

    def test_not_over(self):
        for line in (
            "- W9999-CARD2397 DID -> x",
            "- W9999-CARD6727 DID -> x",
            "- W9999-CARD2172 + W9999-CARD6727 -> x",
            "- W9999-CARD7184 -> x",
            "- W9999-CARD3384 -> x",
            "- W9999-CARD2180 DID -> x",
            "- W9999-CARD2172 then TOK6 -> x",
            "- on 12.06. run the thing",
            "- on 02.07 run the thing",
            "- from 01.06, again on 30.06",
            "- W9999-CARD6727 since 01.06",
            "- when the disk is free -> x",
        ):
            with self.subTest(line=line):
                self.assertIsNone(H.over(line, LED, TODAY))

    def test_protected_is_listed_never_moved(self):
        for word, kind in (
            ("deploy to the live site", "live-site"),
            ("check www.example.com", "live-site"),
            ("the price is 5 USD", "money"),
            ("rotate the API key", "security"),
            ("restore the backup", "data"),
            ("owner promised it", "owner"),
            ("is it right?", "owner"),
            ("next quiet point fix it", "standing-todo"),
            ("guard candidate", "standing-todo"),
        ):
            with self.subTest(word=word):
                moves, listed = H.classify(f"- W9999-CARD2172 DID -> {word}\n", LED, TODAY)
                self.assertEqual(moves, [])
                self.assertIn(kind, listed[0][3])

    def test_loads_as_a_gc_plugin(self):
        self.assertEqual((H.NAME, H.DEFAULTS["mode"], H.plan(None)), ("handover", "off", []))
        self.assertIn("Sun *-*-* 04:30", H.units()["mdaai-gc-handover.timer"])

    def test_daily_gc_engine_accepts_the_plugin(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, GC_ROOT_OVERRIDE=tmp, MDAAI_ROOT=str(HERE.parents[2]))
            p = subprocess.run(
                [str(HERE.parent / "gc"), "--machine", "host-main", "--only", "handover"],
                env=env,
                capture_output=True,
                text=True,
            )
        self.assertEqual(p.returncode, 0, p.stdout)
        self.assertNotIn("ERROR", p.stdout)


class Move(Base):
    def test_apply_moves_commits_reports(self):
        r = self.make()
        q0, a0 = snap(r)
        self.assertEqual(H.run(True), 0)
        q, a = snap(r)
        self.assertEqual(q, HEADER + LIVE + MONEY)
        self.assertTrue(a.startswith(a0) and DONE1 in a and DONE2 in a)
        added = H.re.sub(r"(?m)^  \^ L.*\n", "", a[len(a0) :])
        self.assertEqual(H.items(q0), H.items(q) + H.items(added))
        self.assertEqual(git(r, "status", "--porcelain"), "")
        self.assertIn("moved 2, listed 1", inbox(r))
        self.assertIn("pack size", inbox(r))
        self.assertEqual(len(inbox(r).splitlines()), 1)

    def test_dry_run_writes_nothing(self):
        r = self.make()
        before = snap(r)
        self.assertEqual(H.run(False), 0)
        self.assertEqual(snap(r), before)
        self.assertFalse((r / "state/inbox").exists() or (r / H.OUT).exists())

    def test_crash_between_the_writes(self):
        for point in ("after-archive", "after-queue"):
            with self.subTest(point=point):
                r = self.make()
                a0 = snap(r)[1]
                env = dict(os.environ, HANDOVER_GC_CRASH=point)
                p = subprocess.run([sys.executable, str(HERE / "handover.py"), "--apply"], env=env)
                self.assertEqual(p.returncode, 9)
                self.assertIn(DONE1, snap(r)[1])
                self.assertEqual(H.run(True), 0)
                q, a = snap(r)
                self.assertEqual(q, HEADER + LIVE + MONEY)
                self.assertEqual(a.count(DONE1), 1)
                self.assertTrue(a.startswith(a0))
                self.assertFalse((r / H.OUT / "journal.json").exists())
                self.assertEqual(git(r, "status", "--porcelain"), "")

    def assert_put_back(self, r, before):
        self.assertEqual(snap(r), before)
        self.assertIn("failed, nothing moved", inbox(r))
        self.assertNotIn("\tDID\t", inbox(r))

    def test_failed_queue_write_puts_everything_back(self):
        r = self.make()
        before = snap(r)
        real = H.write

        def bad(p, text):
            if p.name == "QUEUE.md" and text == HEADER + LIVE + MONEY:
                raise OSError("disk full")
            real(p, text)

        with mock.patch.object(H, "write", bad):
            self.assertEqual(H.run(True), 1)
        self.assert_put_back(r, before)

    def test_refused_commit_puts_everything_back(self):
        r = self.make()
        before = snap(r)
        hook = r / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nexit 1\n")
        hook.chmod(0o755)
        git(r, "config", "core.hooksPath", str(hook.parent))
        self.assertEqual(H.run(True), 1)
        self.assert_put_back(r, before)

    def test_weekly_cap(self):
        for count, moved in ((150, True), (151, False)):
            with self.subTest(count=count):
                r = self.make(
                    HEADER
                    + "".join(
                        f"- W9999-CARD2172 DID -> judge W9999-CARD2172 {'the ' * (i % 3)}{'and ' * (i // 3)}\n"
                        for i in range(count)
                    )
                )
                before = snap(r)
                H.run(True)
                self.assertEqual(snap(r) != before, moved)
                if not moved:
                    self.assertIn("nothing moved: 151", inbox(r))

    def test_weekly_cap_counts_earlier_runs(self):
        r = self.make(
            HEADER
            + "".join(
                f"- W9999-CARD2172 DID -> judge W9999-CARD2172 {'the ' * (i % 3)}{'and ' * (i // 3)}\n"
                for i in range(100)
            )
        )
        H.run(True)
        (r / H.QUEUE).write_text(
            HEADER + "".join(f"- W9999-CARD2172 DID -> land W9999-CARD2172 {'and ' * i}\n" for i in range(51))
        )
        before = snap(r)
        self.assertEqual(H.run(True), 1)
        self.assertEqual(snap(r), before)

    def test_holds_back_during_a_handover(self):
        for how in ("open-handover", "lock"):
            with self.subTest(how=how):
                r = self.make()
                before = snap(r)
                with open(r / "state/main/.handover.lock", "a") as lock:
                    if how == "lock":
                        fcntl.flock(lock, fcntl.LOCK_EX)
                    else:
                        (r / "state/main/handover.json").write_text('{"old": "x"}')
                    self.assertEqual(H.run(True), 0)
                self.assertEqual(snap(r), before)
                self.assertIn("nothing moved", inbox(r))

    def set_precommit_hook(self, r, body):
        hook = r / ".git/hooks/pre-commit"
        hook.write_text("#!/bin/sh\nset -e\n" + body + "\n")
        hook.chmod(0o755)
        git(r, "config", "core.hooksPath", str(hook.parent))

    def test_concurrent_todo_during_passing_commit_survives(self):
        r = self.make()
        note_bin = HERE.parent / "note"
        added = "W9999-CARD0523 DID -> keep me after commit"
        self.set_precommit_hook(r, f'{sys.executable} "{note_bin}" --todo "{added}"')
        self.assertEqual(H.run(True), 0)
        q, a = snap(r)
        self.assertEqual(q, HEADER + LIVE + MONEY + f"- {added}\n")
        self.assertIn(DONE1, a)
        self.assertIn(DONE2, a)
        self.assertEqual(git(r, "show", f"HEAD:{H.QUEUE}"), HEADER + LIVE + MONEY)
        self.assertEqual(git(r, "show", f"HEAD:{H.ARCHIVE}"), a)
        self.assertIn("\tDID\t", inbox(r))
        self.assertNotIn("ALARM", inbox(r))
        self.assertFalse((r / H.OUT / "journal.json").exists())

    def test_concurrent_todo_before_staging_during_passing_commit_survives(self):
        r = self.make()
        note_bin = HERE.parent / "note"
        added = "W9999-CARD4628 DID -> keep before stage"
        real_commit = H.commit

        def commit_with_waiting_todo(repo, msg):
            if "moved to QUEUE-ARCHIVE.md" in msg:
                p = subprocess.run(
                    [sys.executable, str(note_bin), "--todo", added],
                    env=dict(os.environ, MDAAI_ROOT=str(r)),
                    capture_output=True,
                    text=True,
                    check=True,
                )
                self.assertIn("TODO", p.stdout)
            return real_commit(repo, msg)

        with mock.patch.object(H, "commit", commit_with_waiting_todo):
            self.assertEqual(H.run(True), 0)
        q, a = snap(r)
        self.assertEqual(q, HEADER + LIVE + MONEY + f"- {added}\n")
        self.assertEqual(git(r, "show", f"HEAD:{H.QUEUE}"), q)
        self.assertEqual(git(r, "show", f"HEAD:{H.ARCHIVE}"), a)
        self.assertIn(DONE1, a)
        self.assertIn(DONE2, a)
        self.assertIn("\tDID\t", inbox(r))

    def test_concurrent_edit_during_first_precommit_reindexes_safely(self):
        r = self.make()
        note_bin = HERE.parent / "note"
        (r / H.QUEUE).write_text((r / H.QUEUE).read_text() + "- existing uncommitted -> keep\n")
        marker = r / "state/out/precommit-once"
        self.set_precommit_hook(
            r,
            f'if [ ! -f "{marker}" ]; then\n'
            f'  touch "{marker}"\n'
            f'  {sys.executable} "{note_bin}" --done "W9999-CARD6727"\n'
            f'  {sys.executable} "{note_bin}" --todo "W9999-CARD0203 DID -> added during precommit"\n'
            "fi",
        )
        self.assertEqual(H.run(True), 0)
        q, a = snap(r)
        self.assertNotIn(LIVE, q)
        self.assertIn("- existing uncommitted -> keep\n", q)
        self.assertIn("- W9999-CARD0203 DID -> added during precommit\n", q)
        self.assertNotIn(DONE1, q)
        self.assertNotIn(DONE2, q)
        self.assertIn(DONE1, a)
        self.assertIn(DONE2, a)
        self.assertIn("\tDID\t", inbox(r))

    def test_concurrent_todo_during_refused_commit_survives(self):
        r = self.make()
        old_q, old_a = snap(r)
        note_bin = HERE.parent / "note"
        added = "W9999-CARD0523 DID -> keep me after refuse"
        self.set_precommit_hook(r, f'{sys.executable} "{note_bin}" --todo "{added}"\nexit 1')
        self.assertEqual(H.run(True), 1)
        q, a = snap(r)
        self.assertEqual(q, old_q + f"- {added}\n")
        self.assertEqual(a, old_a)
        self.assertIn("failed, nothing moved", inbox(r))
        self.assertNotIn("\tDID\t", inbox(r))
        self.assertFalse((r / H.OUT / "journal.json").exists())

    def test_concurrent_non_append_edit_during_refused_commit_leaves_files_untouched(self):
        r = self.make()
        note_bin = HERE.parent / "note"
        added = "W9999-CARD0523 DID -> keep alongside done"
        self.set_precommit_hook(
            r,
            f'{sys.executable} "{note_bin}" --done "W9999-CARD6727"\n'
            f'{sys.executable} "{note_bin}" --todo "{added}"\n'
            "exit 1",
        )
        self.assertEqual(H.run(True), 1)
        q, a = snap(r)
        self.assertIn(f"- {added}\n", q)
        self.assertNotIn(LIVE, q)
        self.assertIn(DONE1, a)
        self.assertIn(DONE2, a)
        kept = list((r / H.OUT).glob("interrupted-*"))
        self.assertEqual(len(kept), 1)
        for name in ("journal.json", "queue.before", "archive.before"):
            self.assertTrue((kept[0] / name).exists())
        self.assertIn("failed, files left untouched", inbox(r))
        self.assertNotIn("nothing moved", inbox(r))
        self.assertNotIn("\tDID\t", inbox(r))

    def test_note_lock_serializes_queue_edit_with_apply(self):
        r = self.make()
        added = "- W9999-CARD9584 DID -> written under note lock\n"
        rc = []
        t = threading.Thread(target=lambda: rc.append(H.run(True)))
        try:
            with open(r / "state/main/.note.lock", "a") as lk:
                fcntl.flock(lk, fcntl.LOCK_EX)
                t.start()
                time.sleep(0.15)
                self.assertTrue(t.is_alive())
                (r / H.QUEUE).write_text((r / H.QUEUE).read_text() + added)
        finally:
            if t.is_alive():
                t.join(timeout=30)
        self.assertEqual(rc, [0])
        q, a = snap(r)
        self.assertEqual(q, HEADER + LIVE + MONEY + added)
        self.assertIn(DONE1, a)
        self.assertIn(DONE2, a)


class WayBack(Base):
    def test_one_command_brings_a_line_back(self):
        r = self.make()
        H.run(True)
        (r / H.QUEUE).write_text((r / H.QUEUE).read_text() + "- added later\n")
        archive = snap(r)[1]
        self.assertEqual(H.back("judge W9999-CARD2172"), 0)
        q, a = snap(r)
        self.assertTrue(q.endswith("- added later\n" + DONE1))
        self.assertEqual(a, archive)
        self.assertEqual(H.back("judge W9999-CARD2172"), 1)
        self.assertEqual(H.back("no such line"), 1)

    def test_back_keeps_lines_added_during_commits(self):
        r = self.make()
        self.assertEqual(H.run(True), 0)
        note_bin = HERE.parent / "note"
        (r / H.QUEUE).write_text((r / H.QUEUE).read_text() + "- existing uncommitted -> keep\n")
        count_file = r / "state/out/hook-count"
        hook = r / ".git/hooks/pre-commit"
        hook.write_text(
            "#!/bin/sh\nset -e\n"
            f'n=$(cat "{count_file}" 2>/dev/null || echo 0)\n'
            "n=$((n + 1))\n"
            f'echo "$n" > "{count_file}"\n'
            f'{sys.executable} "{note_bin}" --todo "W9999-CARD2819$n DID -> added during back commit $n"\n'
        )
        hook.chmod(0o755)
        git(r, "config", "core.hooksPath", str(hook.parent))
        self.assertEqual(H.back("judge W9999-CARD2172"), 0)
        q, _ = snap(r)
        self.assertIn("- existing uncommitted -> keep\n", q)
        self.assertIn("- W9999-CARD28191 DID -> added during back commit 1\n", q)
        self.assertIn(DONE1, q)
        self.assertIn("- W9999-CARD28192 DID -> added during back commit 2\n", q)
        committed_q = git(r, "show", f"HEAD:{H.QUEUE}")
        self.assertIn("- W9999-CARD28191 DID -> added during back commit 1\n", committed_q)
        self.assertIn(DONE1, committed_q)

    def test_back_refuses_if_line_readded_during_first_commit(self):
        r = self.make()
        self.assertEqual(H.run(True), 0)
        note_bin = HERE.parent / "note"
        (r / H.QUEUE).write_text((r / H.QUEUE).read_text() + "- existing uncommitted -> keep\n")
        hook = r / ".git/hooks/pre-commit"
        hook.write_text(
            "#!/bin/sh\nset -e\n"
            f'{sys.executable} "{note_bin}" --todo "W9999-CARD2172 DID -> judge W9999-CARD2172"\n'
        )
        hook.chmod(0o755)
        git(r, "config", "core.hooksPath", str(hook.parent))
        self.assertEqual(H.back("judge W9999-CARD2172"), 1)
        q, _ = snap(r)
        self.assertEqual(q.count(DONE1), 1)

    def test_git_revert_keeps_the_uncommitted_edit(self):
        r = self.make()
        (r / H.QUEUE).write_text(snap(r)[0] + "- fresh, not committed\n")
        before = snap(r)
        H.run(True)
        git(r, "revert", "--no-edit", "HEAD")
        self.assertEqual(snap(r), before)


if __name__ == "__main__":
    unittest.main()
