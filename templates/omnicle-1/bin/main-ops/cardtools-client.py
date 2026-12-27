#!/usr/bin/env python3
# cardtools-client.py: sends a build or test job for a work folder to a local service and relays the result.
# Called by ci-local-card and by the Android test command.
# Without it, a worker has no controlled way to run these heavy jobs through that service.
import json, os, re, socket, subprocess, sys, tempfile

MARK = b"CARDTOOLS-RC "
SOCK = os.environ.get("CARDTOOLS_SOCK", "/run/user/%d/mdaai-cardtools.sock" % os.getuid())


def git(wt, *a, env=None):
    r = subprocess.run(["git", "-C", wt] + list(a), capture_output=True, env=env)
    if r.returncode:
        sys.exit("git %s failed: %s" % (a[0], r.stderr.decode()[-300:]))
    return r.stdout


DEFAULT_EXTRA = (
    "contracts",
    "vendor/shared-stack",
    "PRODUCT_VERSION",
    "apps/phone/demo/assets",
    "spec/vectors",
)


def _tree(wt):
    head = git(wt, "rev-parse", "HEAD").decode().strip()
    with tempfile.TemporaryDirectory() as d:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(d, "index"))
        git(wt, "read-tree", head, env=env)
        git(wt, "add", "-A", env=env)
        return git(wt, "write-tree", env=env).decode().strip()


def ship_paths(wt, d, extra, tree=None):
    tree = tree or _tree(wt)
    out = [d] + list(extra)
    r = subprocess.run(
        ["git", "-C", wt, "show", "%s:%s/android-test.with" % (tree, d)], capture_output=True
    )
    if r.returncode == 0:
        for line in r.stdout.decode().splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("/") or ".." in line.split("/"):
                sys.stderr.write("android-test: rejected android-test.with path %r\n" % line)
                continue
            out.append(line.rstrip("/"))
    return out


def ship_tar(wt, paths=None, tree=None):
    tree = tree or _tree(wt)
    if paths:
        paths = [
            p
            for p in paths
            if subprocess.run(
                ["git", "-C", wt, "cat-file", "-e", "%s:%s" % (tree, p)], capture_output=True
            ).returncode
            == 0
        ]
    return git(wt, "archive", "--format=tar", tree, *(paths or []))


def talk(header, payload=b""):
    import time

    for n in range(6):
        rc, got = _talk(header, payload)
        if got or rc != 112:
            return rc
        sys.stderr.write(
            "card-tools: connection closed before the job started (socket full/restarting), retry %d/6\n"
            % (n + 1)
        )
        time.sleep(10 * (n + 1))
    sys.stderr.write(
        "card-tools: WHY: server closed %d connections with no reply (mdaai-cardtools.socket MaxConnections full); job NOT started\n"
        % 6
    )
    return 112


SHOTS_DIR = None


class ShotsFilter:

    def __init__(self):
        self.buf = b""
        self.cap = None
        self.parts = []

    def feed(self, b):
        self.buf += b
        *lines, self.buf = self.buf.split(b"\n")
        for l in lines:
            self.line(l + b"\n")

    def line(self, l):
        if self.cap is None:
            if l.startswith(b"ANDSHOTS-BEGIN "):
                self.cap = int(l.split()[1] or 0)
                self.parts = []
            else:
                sys.stdout.buffer.write(l)
                sys.stdout.buffer.flush()
        elif l.startswith(b"ANDSHOTS-END"):
            self.unpack()
            self.cap = None
        else:
            self.parts.append(l.strip())

    def unpack(self):
        import base64, io, tarfile, shutil

        n = 0
        if self.parts:
            shutil.rmtree(SHOTS_DIR, ignore_errors=True)
            os.makedirs(SHOTS_DIR, exist_ok=True)
            with tarfile.open(
                fileobj=io.BytesIO(base64.b64decode(b"".join(self.parts))), mode="r:"
            ) as tf:
                for m in tf.getmembers():
                    if (
                        m.isfile()
                        and not m.name.startswith(("/", ".."))
                        and ".." not in m.name.split("/")
                    ):
                        m.name = m.name.lstrip("./")
                        tf.extract(m, SHOTS_DIR)
                        n += 1
        sys.stdout.write("ANDEMU-SHOTS %d -> %s\n" % (n, SHOTS_DIR))
        sys.stdout.flush()

    def flush(self):
        if self.buf:
            self.line(self.buf)
            self.buf = b""


def _talk(header, payload=b""):
    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(SOCK)
    except OSError as e:
        sys.stderr.write(
            "card-tools socket %s unreachable (%s): ask MAIN to start mdaai-cardtools.socket\n"
            % (SOCK, e)
        )
        return 111, True
    try:
        s.sendall(json.dumps(header).encode() + b"\n" + payload)
        s.shutdown(socket.SHUT_WR)
    except OSError:
        pass
    tail = b""
    got = False
    flt = ShotsFilter() if SHOTS_DIR else None
    wr = flt.feed if flt else (lambda b: (sys.stdout.buffer.write(b), sys.stdout.buffer.flush()))
    while True:
        try:
            b = s.recv(65536)
        except (
            ConnectionResetError
        ):
            b = b""
        if not b:
            break
        got = True
        tail += b
        if len(tail) > 256:
            wr(tail[:-256])
            tail = tail[-256:]
    i = tail.rfind(MARK)
    if i < 0:
        wr(tail)
        if flt:
            flt.flush()
        sys.stderr.write(
            "card-tools: connection ended without a result line%s\n"
            % ("" if got else " (no reply at all: refused before start)")
        )
        return 112, got
    wr(tail[:i])
    if flt:
        flt.flush()
    try:
        return int(tail[i + len(MARK) :].split()[0]), True
    except (ValueError, IndexError):
        return 112, True


def toplevel(p):
    return git(p, "rev-parse", "--show-toplevel").decode().strip()


def workflow_excludes(wt):
    import shlex

    path = os.path.join(wt, ".github", "workflows", "android.yml")
    if not os.path.isfile(path):
        return [], path
    cmds, cur = [], ""
    for line in open(path, errors="replace").read().splitlines():
        if line.lstrip().startswith("#"):
            continue
        cont = line.rstrip().endswith("\\")
        cur += " " + (line.rstrip()[:-1] if cont else line)
        if not cont:
            cmds.append(cur)
            cur = ""
    cmds.append(cur)
    flags = []
    for c in cmds:
        if not re.search(r"\bconnected\w*AndroidTest\b", c):
            continue
        try:
            toks = shlex.split(c, comments=False)
        except ValueError:
            toks = c.split()
        flags += [t for t in toks if t.startswith("-Pandroid.testInstrumentationRunnerArguments.")]
    return flags, path


def ui_args(wt, d, tests, module):
    import fnmatch
    import re

    base = d.rstrip("/") + "/"
    files = [
        f
        for f in git(wt, "ls-files", "--cached", "--others", "--exclude-standard", "--", d)
        .decode()
        .splitlines()
        if "/src/androidTest/" in f
        and re.search(r"\.(kt|java)$", f)
        and "build" not in f[len(base) :].split("/src/androidTest/")[0].split("/")
        and os.path.exists(os.path.join(wt, f))
    ]
    fq, mods = [], set()
    for c in [x for x in (tests or "").split(",") if x]:
        simple = c.rsplit(".", 1)[-1]
        hits = sorted(
            f
            for f in files
            if fnmatch.fnmatchcase(os.path.splitext(os.path.basename(f))[0], simple)
        )
        if hits:
            f = hits[0]
            mods.add(":" + f[len(base) :].split("/src/androidTest/")[0].replace("/", ":"))
            m = re.search(
                r"^package\s+([\w.]+)", open(os.path.join(wt, f), errors="replace").read(), re.M
            )
            stem = os.path.splitext(os.path.basename(f))[0]
            name = stem if any(ch in simple for ch in "*?[") else c
            fq.append((m.group(1) + "." if m and "." not in name else "") + name)
        elif "." in c:
            fq.append(c)
        else:
            sys.exit(
                "android-test --ui: no androidTest class named %s under %s (all modules)" % (c, d)
            )
    if module:
        mods = {module}
    if len(mods) > 1:
        sys.exit(
            "android-test --ui: classes are in several modules %s; run once per module or pass --module"
            % sorted(mods)
        )
    mod = (mods or {":app"}).pop()
    return (
        [mod + ":connectedDebugAndroidTest"]
        + (["-Pandroid.testInstrumentationRunnerArguments.class=" + ",".join(fq)] if fq else [])
        + ["--console=plain"]
    )


def main():
    op, a = sys.argv[1], sys.argv[2:]
    if op == "android":
        d, t, extra, full, ui, tests, module = (
            "apps/phone/android",
            1800,
            list(DEFAULT_EXTRA),
            False,
            False,
            None,
            None,
        )
        avd = None
        logcat = None
        show = False
        mbt = False
        no_wf_excludes = False
        qa = False
        while a and a[0].startswith("/") and os.path.isdir(a[0]):
            os.chdir(a[0])
            print(
                "android-test: using worktree %s (path arg is not a gradle arg)" % a[0],
                file=sys.stderr,
            )
            a = a[1:]
        while a and (
            a[0]
            in (
                "--full-tree",
                "--no-workflow-excludes",
                "--ui",
                "--staging-showcase",
                "--staging-mbt",
                "--staging-qa",
            )
            or (
                a[0] in ("--dir", "--timeout", "--with", "--tests", "--module", "--avd", "--logcat")
                and len(a) > 1
            )
        ):
            if a[0] == "--no-workflow-excludes":
                no_wf_excludes = True
                a = a[1:]
                continue
            if a[0] == "--full-tree":
                full = True
                a = a[1:]
                continue
            if (
                a[0] == "--staging-showcase"
            ):
                show = True
                a = a[1:]
                continue
            if (
                a[0] == "--staging-mbt"
            ):
                mbt = True
                a = a[1:]
                continue
            if (
                a[0] == "--staging-qa"
            ):
                qa = True
                a = a[1:]
                continue
            if a[0] == "--ui":
                ui = True
                t = max(t, 2700)
                a = a[1:]
                continue
            if a[0] == "--dir":
                d = a[1]
            elif a[0] == "--with":
                extra.append(a[1])
            elif a[0] == "--tests":
                tests = a[1]
            elif a[0] == "--module":
                module = a[1]
            elif a[0] == "--avd":
                avd = a[1]
            elif a[0] == "--logcat":
                logcat = [x for x in a[1].split(",") if x] if a[1] else []
            else:
                t = int(a[1])
            a = a[2:]
        for x in [x for x in a if x.startswith("/") and os.path.isdir(x)]:
            os.chdir(x)
            a.remove(x)
            print(
                "android-test: using worktree %s (path arg is not a gradle arg)" % x,
                file=sys.stderr,
            )
        for x in [x for x in a if x in ("./gradlew", "gradlew") or x.endswith("/gradlew")]:
            a.remove(x)
            print(
                "android-test: dropped %r (the gradle wrapper is implied; pass tasks only)" % x,
                file=sys.stderr,
            )
        if logcat is not None:
            if not ui:
                print("android-test: --logcat needs --ui", file=sys.stderr)
                sys.exit(2)
            if not 1 <= len(logcat) <= 8 or not all(
                re.fullmatch(r"[A-Za-z0-9_]{1,32}", x) for x in logcat
            ):
                print(
                    "android-test: --logcat takes 1..8 comma-separated tags matching [A-Za-z0-9_]{1,32}",
                    file=sys.stderr,
                )
                sys.exit(2)
        wt = toplevel(os.getcwd())
        if ui:
            a = ui_args(wt, d, tests, module) + a
        elif tests or module:
            sys.exit(
                "android-test: --tests/--module are for --ui (for unit tests put `--tests X` after the gradle task)"
            )
        if not a:
            sys.exit(
                "usage: android-test [--dir REL] [--with PATH] [--full-tree] [--timeout S] [--ui [--tests C] [--module :m]] <gradle tasks/flags...>"
            )
        if ui:
            global SHOTS_DIR
            SHOTS_DIR = os.path.join(wt, d, "build", "ui-shots")
        if (
            not no_wf_excludes
            and not (mbt or qa or show)
            and any(re.search(r"connected\w*AndroidTest$", x) for x in a)
        ):
            wf, wfp = workflow_excludes(wt)
            have = {x.split("=", 1)[0] for x in a}
            a += [x for x in wf if x.split("=", 1)[0] not in have]
            print("EXCLUDES: %d from %s" % (len(wf), os.path.relpath(wfp, wt)), file=sys.stderr)
        if os.environ.get("ANDTEST_PRINT_ARGS"):
            print("GRADLE-ARGS: " + json.dumps(a))
            return 0
        tree = _tree(wt)
        tar = ship_tar(wt, None if full else ship_paths(wt, d, extra, tree), tree)
        sys.stderr.write(
            "android-test: shipping %.1f MB of %s\n" % (len(tar) / 1e6, os.path.basename(wt))
        )
        return talk(
            {
                "op": "android",
                "id": os.path.basename(wt),
                "dir": d,
                "timeout": t,
                "args": a,
                "size": len(tar),
                **({"ui": True} if ui else {}),
                **({"avd": avd} if avd else {}),
                **({"logcat": logcat} if logcat else {}),
                **({"staging_showcase": True} if show else {}),
                **({"staging_mbt": True} if mbt else {}),
                **({"staging_qa": True} if qa else {}),
            },
            tar,
        )
    if op == "ci-local":
        wt = toplevel(a.pop(0)) if a and not a[0].startswith("-") else toplevel(os.getcwd())
        return talk({"op": "ci-local", "worktree": wt, "args": a})
    sys.exit("unknown op")


if __name__ == "__main__":
    sys.exit(main())
