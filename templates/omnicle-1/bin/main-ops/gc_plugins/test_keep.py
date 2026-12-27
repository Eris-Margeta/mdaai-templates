# test_keep.py: tests the cleanup rules that decide which files must be kept and which may be removed.
# Run by hand after changing those rules.
# Without it, a small change can make the cleanup delete files that are still in use.
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from gc_plugins import keep as K


class FileMtime(unittest.TestCase):
    def test_single_file(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
            f = os.path.join(d, "a.log")
            open(f, "w").write("x")
            old = time.time() - 30 * 3600
            os.utime(f, (old, old))
            self.assertAlmostEqual(
                K.newest_mtime(f, time.time() - 3600), old, delta=1
            )
            os.utime(f, None)
            self.assertGreater(K.newest_mtime(f, time.time() - 3600), time.time() - 60)


class _C(object):
    def __init__(self, path):
        self.path, self.meta = path, {}


class Runtime(unittest.TestCase):
    def test_runtime_keep(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
            d = os.path.realpath(d)
            root, home = os.path.join(d, "root"), os.path.join(d, "home")
            os.makedirs(os.path.join(root, "bin", "main-ops"))
            os.makedirs(home)
            used = os.path.join(d, "opt", "work", "tool", "packages", "cli", "dist")
            other = os.path.join(d, "opt", "work", "other", "dist")
            for p in (used, other):
                os.makedirs(p)
            with open(os.path.join(root, "bin", "main-ops", "wrap"), "w") as f:
                f.write('#!/bin/sh\nexec node %s/index.js "$@"\n' % used)
            k = K.Keeper({}, home=home)
            k._rt_root, k._rt_home = root, home
            r = k.c_runtime(_C(used), {})
            self.assertEqual(r[0], "RUNTIME")
            self.assertIsNone(k.c_runtime(_C(other), {}))

    def test_unit_and_hook(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
            d = os.path.realpath(d)
            root, home = os.path.join(d, "root"), os.path.join(d, "home")
            ud = os.path.join(home, ".config", "systemd", "user")
            os.makedirs(ud)
            os.makedirs(os.path.join(root, ".claude"))
            a, b = os.path.join(d, "srv", "a", "build"), os.path.join(d, "srv", "b", "build")
            os.makedirs(a)
            os.makedirs(b)
            open(os.path.join(ud, "x.service"), "w").write("[Service]\nExecStart=%s/run\n" % a)
            open(os.path.join(root, ".claude", "settings.json"), "w").write(
                '{"c": "%s/hook.sh"}' % b
            )
            rp = K.runtime_paths(root, home)
            self.assertIn(a + "/run", rp)
            self.assertIn(b + "/hook.sh", rp)


class InUse(unittest.TestCase):

    def _active(self, path):
        return K.Keeper({"blob": ""}).c_active(_C(path), {})

    def _sleeper(self, *args, **kw):
        code = "import time; print('up', flush=True); time.sleep(60)"
        p = subprocess.Popen(
            [sys.executable, "-c", code] + list(args), cwd="/", stdout=subprocess.PIPE, **kw
        )
        p.stdout.readline()
        return p

    def _stop(self, p):
        p.kill()
        p.wait()
        p.stdout.close()

    def test_open_file_from_elsewhere(self):
        with tempfile.TemporaryDirectory() as d:
            unit = os.path.join(os.path.realpath(d), "o" + os.path.basename(d))
            os.mkdir(unit)
            self.assertIsNone(self._active(unit))
            with open(os.path.join(unit, "run.log"), "w") as f:
                p = self._sleeper(stderr=f)
            try:
                self.assertEqual(self._active(unit), ("ACTIVE", "open file"))
            finally:
                self._stop(p)
            self.assertIsNone(self._active(unit))

    def test_own_arguments_are_not_use(self):
        with tempfile.TemporaryDirectory() as d:
            unit = os.path.join(os.path.realpath(d), "a" + os.path.basename(d))
            os.mkdir(unit)
            launcher = self._sleeper("gc", "--root", unit, "--apply")
            old = sys.argv
            try:
                self.assertEqual(self._active(unit), ("ACTIVE", "cmdline"))
                sys.argv = ["gc", "--root", unit, "--apply"]
                self.assertIsNone(self._active(unit))
                other = self._sleeper(unit + "/x")
                try:
                    self.assertEqual(self._active(unit), ("ACTIVE", "cmdline"))
                finally:
                    self._stop(other)
            finally:
                sys.argv = old
                self._stop(launcher)


class LandTrash(unittest.TestCase):
    def test_plan_lists_dirs_not_symlinks(self):
        from gc_plugins import landtrash as L

        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
            old, young = os.path.join(d, "A.1"), os.path.join(d, "B.2")
            os.makedirs(old)
            os.makedirs(young)
            os.symlink(old, os.path.join(d, "link"))
            ctx = type("X", (), {"roots": [d], "keep": lambda self, *a: None})()
            self.assertEqual([c.path for c in L.plan(ctx)], [old, young])

    def test_aged_deleted_young_kept(self):
        from gc_plugins import landtrash as L

        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
            old, young = os.path.join(d, "A.1"), os.path.join(d, "B.2")
            for p in (old, young):
                os.makedirs(os.path.join(p, "target"))
                open(os.path.join(p, "target", "f"), "w").write("x")
            t = time.time() - 30 * 3600
            for r, ds, fs in os.walk(old, topdown=False):
                for n in fs + ds:
                    os.utime(os.path.join(r, n), (t, t))
                os.utime(r, (t, t))
            k = K.Keeper({}, home=d)
            cfg = {"min_age_h": L.DEFAULTS["min_age_h"]}
            self.assertIsNone(k.c_young(_C(old), cfg))
            self.assertEqual(k.c_young(_C(young), cfg)[0], "YOUNG")

    def test_purge_uses_systemd_run(self):
        import subprocess

        src = open(
            os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "land-card.sh")
        ).read()
        i = src.index("    purge() {")
        body = src[i : src.index("    # Read-only prewarm", i)]
        with tempfile.TemporaryDirectory(dir=os.environ.get("TMPDIR")) as d:
            stubs, trash = os.path.join(d, "bin"), os.path.join(d, "t", "A.1")
            os.makedirs(stubs)
            os.makedirs(trash)
            log = os.path.join(d, "calls")
            open(os.path.join(stubs, "systemd-run"), "w").write(
                '#!/bin/sh\necho "$@" >> %s\n' % log
            )
            os.chmod(os.path.join(stubs, "systemd-run"), 0o755)
            script = "ID=W1\nTRASH=%s\n%s\npurge\n" % (trash, body)
            env = dict(os.environ, PATH=stubs + ":" + os.environ["PATH"])
            subprocess.check_call(["bash", "-c", script], env=env)
            c = open(log).read()
            self.assertIn("--user", c)
            self.assertIn("mdaai-trash-W1-", c)
            self.assertTrue(os.path.isdir(trash))


if __name__ == "__main__":
    unittest.main()
