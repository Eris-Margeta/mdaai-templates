#!/usr/bin/env python3
# shared-wt-guard.py: refuses a worker's edit or command that touches files of another card.
# Runs as a hook of a worker's AI session before edits and shell commands, for shared trees.
# Without it, one worker can overwrite or undo the work of another in the same folder.
import importlib.machinery
import importlib.util
import json
import os
import re
import shlex
import subprocess
import sys

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
SC = os.path.join(HERE, "../main-ops/shared-commit")
READ = set(
    "status diff log show rev-parse rev-list ls-files ls-tree cat-file blame annotate grep merge-base describe shortlog for-each-ref "
    "show-ref name-rev diff-tree diff-index diff-files fetch format-patch archive check-ignore check-attr version help whatchanged "
    "count-objects hash-object merge-tree var cherry range-diff ls-remote".split()
)
OWN = {"add", "restore", "rm", "mv", "reset", "checkout"}
BUILD = re.compile(
    r"^(gradlew?|xcodebuild)\b|^(cargo|go) (build|test|check|clippy|run|nextest)\b|^make\b|^(npm|pnpm|yarn|bun)( run)? build\b"
)
QUIET = {"echo", "printf", "grep", "rg", "man", "which", "type"}
SEP = set(";&|()\n")


def load_sc():
    ld = importlib.machinery.SourceFileLoader("shared_commit", SC)
    m = importlib.util.module_from_spec(importlib.util.spec_from_loader("shared_commit", ld))
    ld.exec_module(m)
    return m


class Refuse(Exception):
    pass


class Guard:
    def __init__(self, sc, cid, cwd):
        self.sc, self.cid, self.cwd = sc, cid, cwd

    def reg(self, d):
        tree, _ = self.sc.tree_of(d)
        r = self.sc.load(tree) if tree else None
        return r if self.sc.is_open(r) else None

    def write(self, path, cwd=None):
        p = os.path.expanduser(os.path.expandvars(path))
        p = os.path.normpath(os.path.join(cwd or self.cwd, p))
        real = os.path.join(os.path.realpath(os.path.dirname(p)), os.path.basename(p))
        reg = self.reg(real) or self.reg(p)
        if not reg:
            return
        rel = os.path.relpath(real, os.path.realpath(reg["path"]))
        if rel == ".git" or rel.startswith(".git/"):
            raise Refuse("never write the git directory of a shared tree")
        me = reg["cards"].get(self.cid) or {"mode": "read", "files": []}
        if rel != "." and me["mode"] == "write" and self.sc.owns(me["files"], rel):
            return
        if rel != ".":
            ig = subprocess.run(
                ["git", "-C", reg["path"], "check-ignore", "-q", "--", rel], capture_output=True
            )
            if ig.returncode == 0:
                return
        if me["mode"] != "write":
            raise Refuse("%s only reads in tree %s: no write to %s" % (self.cid, reg["tree"], rel))
        for o, v in self.sc.live(reg, self.cid, True).items():
            if rel == "." or any(self.sc.meet(f, rel) for f in v["files"]):
                raise Refuse("%s belongs to %s (tree %s)" % (rel, o, reg["tree"]))
        if self.sc.GENERATED.search(rel):
            raise Refuse(
                "generated file %s has no owner in tree %s: shared-commit --claim %s %s (one owner per tree)"
                % (rel, reg["tree"], self.cid, rel)
            )
        raise Refuse("%s is not claimed: first shared-commit --claim %s %s" % (rel, self.cid, rel))

    def bash(self, cmd, depth=0):
        if depth > 4:
            raise Refuse("command nested too deeply to check")
        cmd = self.heredocs(cmd, depth)
        try:
            lx = shlex.shlex(
                cmd.replace("\\\n", " ").replace("\n", " ; "),
                posix=True,
                punctuation_chars=";&|()<>",
            )
            lx.whitespace_split, lx.commenters = True, ""
            toks = list(lx)
        except ValueError:
            if self.reg(self.cwd) and re.search(r"\bgit\b", cmd):
                raise Refuse("cannot parse this command; split it")
            return
        seg = []
        cwd0 = self.cwd
        for t in [*toks, ";"]:
            if t and set(t) <= SEP:
                self.segment(seg, depth)
                seg = []
            else:
                seg.append(t)
        self.cwd = cwd0

    def heredocs(self, cmd, depth):
        out, lines, i = [], cmd.split("\n"), 0
        while i < len(lines):
            l = lines[i]
            out.append(l)
            i += 1
            for m in re.finditer(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1", l):
                body = []
                while i < len(lines) and lines[i].strip() != m.group(2):
                    body.append(lines[i])
                    i += 1
                i += 1
                if re.search(r"(^|[\s;&|/])(ba|z|da)?sh\b", l[: m.start()]):
                    self.bash("\n".join(body), depth + 1)
        return "\n".join(out)

    def segment(self, seg, depth):
        words, i = [], 0
        while i < len(seg):
            t = seg[i]
            if t and set(t) <= set("<>&|") and (">" in t or "<" in t):
                nxt = seg[i + 1] if i + 1 < len(seg) else ""
                if (
                    ">" in t
                    and nxt
                    and not nxt.startswith("&")
                    and not nxt.isdigit()
                    and nxt != "-"
                ):
                    self.write(nxt)
                i += 2
                continue
            words.append(t)
            i += 1
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words.pop(0)
        for w in words:
            for s in re.findall(r"\$\((.*)\)|`([^`]*)`", w, re.S):
                self.bash(s[0] or s[1], depth + 1)
        if not words:
            return
        name = os.path.basename(words[0])
        if name in ("cd", "pushd"):
            d = (
                os.path.expanduser(os.path.expandvars(words[1]))
                if len(words) > 1
                else os.path.expanduser("~")
            )
            self.cwd = os.path.normpath(os.path.join(self.cwd, d))
            return
        if name in QUIET:
            return
        for j, w in enumerate(words):
            b = os.path.basename(w)
            if b == "shared-commit":
                if "--build" not in words[j:]:
                    return
                k = words.index("--", j) if "--" in words[j:] else len(words)
                return self.inner(words[k + 1 :], depth)
            if b in ("bash", "sh", "zsh", "dash", "eval", "-c") and len(words) > j + 1:
                for s in words[j + 1 :]:
                    if " " in s:
                        self.bash(s, depth + 1)
        for j, w in enumerate(words):
            if os.path.basename(w) == "git":
                self.git(words[j + 1 :], any(x == "xargs" for x in words[:j]))
                return
        if self.reg(self.cwd):
            for j, w in enumerate(words):
                if BUILD.search(" ".join([os.path.basename(w), *words[j + 1 : j + 3]])) and (
                    j == 0 or words[j - 1] in ("--", "exec", "time", "env", "nice")
                ):
                    raise Refuse(
                        "builds take turns in a shared tree: shared-commit --build %s <tool> -- %s"
                        % (self.cid, " ".join(words[j:])[:80])
                    )
        self.inner(words, depth)

    def inner(self, words, depth):
        while words and (
            os.path.basename(words[0])
            in ("sudo", "env", "command", "nice", "time", "exec", "nohup")
            or re.match(r"^[A-Za-z_]\w*=", words[0])
        ):
            words = words[1:]
        if not words:
            return
        name, args = (
            os.path.basename(words[0]),
            [w for w in words[1:] if not w.startswith("-") or w == "-"],
        )
        t = []
        if name in ("rm", "rmdir", "tee", "touch", "truncate", "mv", "mkdir", "unlink"):
            t = args if name != "mkdir" else []
        elif name in ("cp", "install", "rsync", "ln") and len(args) > 1:
            t = args[-1:]
        elif name in ("sed", "perl") and any(
            re.match(r"^-[a-zA-Z]*i|^--in-place", w) for w in words[1:]
        ):
            t = [a for a in args if os.path.exists(os.path.join(self.cwd, a))]
        elif name == "patch" and self.reg(self.cwd):
            raise Refuse("patch can touch any file: use Edit/Write on your own files")
        for p in t:
            d = os.path.join(self.cwd, os.path.expanduser(p))
            if name in ("cp", "install", "rsync", "ln") and os.path.isdir(d):
                for s in args[:-1]:
                    self.write(os.path.join(d, os.path.basename(s.rstrip("/"))))
            else:
                self.write(p.split("*")[0] or "." if "*" in p else p)

    def git(self, a, via_xargs):
        d = self.cwd
        while a and a[0].startswith("-"):
            if a[0] in ("-C", "--work-tree", "--git-dir", "-c", "--namespace", "--exec-path"):
                v = a[1] if len(a) > 1 else ""
                if a[0] in ("-C", "--work-tree", "--git-dir"):
                    d = os.path.normpath(os.path.join(d, os.path.expanduser(os.path.expandvars(v))))
                a = a[2:]
            else:
                m = re.match(r"^--(?:work-tree|git-dir)=(.*)", a[0])
                if m:
                    d = os.path.normpath(os.path.join(d, m.group(1)))
                a = a[1:]
        reg = self.reg(d) or (self.reg(self.cwd) if "$" in d else None)
        if not reg or not a:
            return
        sub, args = a[0], a[1:]
        opts = [x for x in args if x.startswith("-") and x != "--"]
        pos = [x for x in args if not x.startswith("-")]
        if sub in READ:
            for x in args:
                if x.startswith("--output="):
                    self.write(x[9:], d)
            return
        first = pos[0] if pos else ""
        if (
            (sub == "stash" and first in ("list", "show"))
            or (sub == "worktree" and first == "list")
            or (sub == "reflog" and first in ("", "show"))
            or (sub == "remote" and first in ("", "show", "get-url"))
            or (sub == "config" and any(o.startswith(("--get", "--list", "-l")) for o in opts))
            or (
                sub == "symbolic-ref"
                and len(pos) == 1
                and not opts
                or sub == "symbolic-ref"
                and set(opts) <= {"-q", "--short"}
                and len(pos) == 1
            )
            or (
                sub == "branch"
                and (
                    not args
                    or set(opts)
                    & {
                        "--show-current",
                        "--list",
                        "-a",
                        "-r",
                        "-v",
                        "-vv",
                        "--contains",
                        "--merged",
                    }
                )
                and not re.search(r"(^| )-[dDmMfcCu]", " ".join(opts))
            )
            or (
                sub == "apply"
                and set(opts) & {"--check", "--stat", "--numstat"}
                and "--apply" not in opts
            )
        ):
            return
        t = reg["tree"]
        if sub == "commit":
            raise Refuse(
                'commit only your own files: shared-commit %s "<message>" (tree %s is shared)'
                % (self.cid, t)
            )
        if sub not in OWN:
            raise Refuse(
                "git %s changes the whole tree; %s is shared by %s"
                % (sub, t, " ".join(reg["cards"]))
            )
        if via_xargs or any(o.startswith("--pathspec-from-file") for o in opts):
            raise Refuse("name the paths of git %s directly in a shared tree" % sub)
        if sub == "add" and (
            set(opts) & {"--all", "--update", "--no-ignore-removal"}
            or any(re.match(r"^-[a-zA-Z]*[Au]", o) for o in opts)
        ):
            raise Refuse("git add -A/-u takes the files of other cards; add your own paths")
        if sub in ("checkout", "reset"):
            if "--" not in args or set(opts) & {
                "--hard",
                "--merge",
                "--keep",
                "--soft",
                "--mixed",
                "-b",
                "-B",
                "--orphan",
                "--detach",
            }:
                raise Refuse(
                    "git %s without `-- <own paths>` moves the branch or files of other cards" % sub
                )
            pos = args[args.index("--") + 1 :]
        if sub == "restore":
            keep, skip = [], False
            for x in args:
                if skip:
                    skip = False
                elif x in ("-s", "--source"):
                    skip = True
                elif not x.startswith("-"):
                    keep.append(x)
            pos = keep
        if not pos:
            raise Refuse("git %s without paths covers the whole tree" % sub)
        for p in pos:
            if re.search(r"[*?]|^:|\$|`", p):
                raise Refuse("git %s: write the path out, no globs or variables (%s)" % (sub, p))
            self.own(reg, p, d, sub)

    def own(self, reg, p, d, sub):
        me = reg["cards"].get(self.cid) or {"mode": "read", "files": []}
        rel = os.path.relpath(
            os.path.realpath(os.path.join(d, os.path.expanduser(p))), os.path.realpath(reg["path"])
        )
        if me["mode"] != "write" or rel == "." or not self.sc.owns(me["files"], rel):
            raise Refuse(
                "git %s %s: not a path of %s (own: %s)"
                % (sub, p, self.cid, " ".join(me["files"])[:200] or "none, read only")
            )


def main():
    cid = os.environ.get("MDAAI_WORKER_ID")
    if not cid:
        return 0
    inp = json.load(sys.stdin)
    sc = load_sc()
    if not any(sc.is_open(r) for r in sc.regs()):
        return 0
    ti = inp.get("tool_input") or {}
    g = Guard(sc, cid, inp.get("cwd") or os.getcwd())
    try:
        if inp.get("tool_name") == "Bash":
            g.bash(ti.get("command") or "")
        else:
            p = ti.get("file_path") or ti.get("notebook_path")
            if p:
                g.write(p)
    except Refuse as e:
        print("REFUSED WHY:SHARED-WT %s" % e, file=sys.stderr)
        return 2
    except Exception as e:
        if g.reg(inp.get("cwd") or os.getcwd()):
            print(
                "REFUSED WHY:SHARED-WT guard error %s: %s" % (type(e).__name__, str(e)[:200]),
                file=sys.stderr,
            )
            return 2
        print("WARN shared-wt-guard: %s" % str(e)[:200], file=sys.stderr)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (ValueError, OSError) as e:
        print("WARN shared-wt-guard: %s" % str(e)[:200], file=sys.stderr)
        sys.exit(0)
