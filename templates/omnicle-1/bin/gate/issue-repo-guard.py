#!/usr/bin/env python3
# issue-repo-guard.py: refuses to file an issue in the template's own tracker when it belongs to another project.
# Runs as a hook of the AI session before shell commands; issue-file also asks it.
# Without it, product bugs land in the wrong tracker and nobody working on them sees them.
import json, os, re, shlex, subprocess, sys

MDAAI = "example-org/MDAAI-HQ"
HERE = os.path.dirname(os.path.abspath(__file__))
MAP = os.path.join(HERE, "..", "..", "state", "ISSUE-REPOS.tsv")


def load_map(path=None):
    rows = []
    with open(path or os.environ.get("ISSUE_REPOS_TSV") or MAP, encoding="utf-8") as f:
        for i, line in enumerate(f):
            p = line.rstrip("\n").split("\t")
            if i == 0 or len(p) < 3:
                continue
            rows.append((p[0], p[1], [k.strip().lower() for k in p[2].split(",") if k.strip()]))
    return rows


def _kw_re(k):
    lead = r"(?<![a-z0-9])" if k[:1].isalnum() else ""
    trail = r"s?(?![a-z0-9])" if k[-1:].isalnum() else ""
    return lead + re.escape(k) + trail


def match_project(text, rows):
    t = text.lower()
    for proj, repo, kws in rows:
        if proj == "mdaai":
            continue
        for k in kws:
            if re.search(r"(?<![\w-])" + re.escape(k) + r"(?![\w-])", t):
                return proj, repo
    return None


def match_factory(title, rows):
    t = title.lower().strip()
    for proj, _repo, kws in rows:
        if proj != "mdaai":
            continue
        for k in kws:
            if k.startswith("[") and k.endswith("]"):
                w = re.escape(k[1:-1])
                if re.match(r"^(?:\[" + w + r"\]|" + w + r"\s*:)", t):
                    return k
            elif re.search(_kw_re(k), t):
                return k
    return None


def classify(title, body, rows):
    if title.strip():
        f = match_factory(title, rows)
        hit = match_project(title, rows)
        if f:
            return ("note" if hit else "allow"), *(hit or ("", "")), f"factory subject '{f}'"
        if hit:
            return "block", *hit, "title names the project, nothing factory-like"
        hit = match_project(body, rows)
        return ("warn", *hit, "project named only in the body") if hit else ("allow", "", "", "")
    hit = match_project(body, rows)
    return ("warn", *hit, "no title to judge") if hit else ("allow", "", "", "")


def norm_repo(url):
    m = re.search(r"github\.com[:/]+([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def cwd_repo(cwd):

    def git(*a):
        return subprocess.run(
            ["git", "-C", cwd, *a], capture_output=True, text=True, timeout=5
        ).stdout

    try:
        remotes = {}
        for line in git("remote", "-v").splitlines():
            p = line.split()
            if len(p) >= 2 and p[0] not in remotes:
                r = norm_repo(p[1])
                if r:
                    remotes[p[0]] = r
        if not remotes:
            return ""
        for line in git("config", "--get-regexp", r"^remote\..*\.gh-resolved$").splitlines():
            k, _, v = line.partition(" ")
            name = k[len("remote.") : -len(".gh-resolved")]
            v = v.strip()
            if v == "base" and name in remotes:
                return remotes[name]
            if re.match(r"^[^/\s]+/[^/\s]+$", v):
                return v
        rank = {"upstream": 0, "github": 1, "origin": 2}
        return remotes[sorted(remotes, key=lambda n: (rank.get(n, 3), list(remotes).index(n)))[0]]
    except Exception:
        return ""


def read_file(p, cwd):
    try:
        p = os.path.join(cwd, p) if not os.path.isabs(p) else p
        with open(p, encoding="utf-8", errors="replace") as f:
            return f.read(20000)
    except Exception:
        return ""


def segments(cmd):
    try:
        lx = shlex.shlex(cmd, posix=True, punctuation_chars=";|&\n")
        lx.whitespace = " \t\r"
        lx.whitespace_split = True
        out, cur = [], []
        for tok in lx:
            if tok and set(tok) <= set(";|&\n"):
                out.append(cur)
                cur = []
            else:
                cur.append(tok)
        return out + [cur]
    except ValueError:
        out = []
        for seg in re.split(r"(?:&&|\|\||[;|\n])", cmd):
            try:
                out.append(shlex.split(seg))
            except ValueError:
                out.append(seg.split())
        return out


def analyse(cmd, cwd):
    found = []
    for toks in segments(cmd):
        env = {}
        while toks and re.match(r"^[A-Za-z_]\w*=", toks[0]):
            k, v = toks.pop(0).split("=", 1)
            env[k] = v
        if len(toks) < 2 or os.path.basename(toks[0]) != "gh":
            continue
        a = toks[1:]
        repo, title, text = "", [], []
        if a[:2] == ["issue", "create"]:
            rest = a[2:]
            i = 0
            while i < len(rest):
                t = rest[i]
                nxt = rest[i + 1] if i + 1 < len(rest) else ""
                if t in ("-R", "--repo"):
                    repo = nxt
                    i += 1
                elif t.startswith("--repo="):
                    repo = t[7:]
                elif t in ("-t", "--title", "-b", "--body"):
                    (title if t in ("-t", "--title") else text).append(nxt)
                    i += 1
                elif t.startswith("--title=") or t.startswith("--body="):
                    (title if t.startswith("--title=") else text).append(t.split("=", 1)[1])
                elif t in ("-F", "--body-file"):
                    text.append(read_file(nxt, cwd))
                    i += 1
                elif t.startswith("--body-file="):
                    text.append(read_file(t[12:], cwd))
                i += 1
        elif a[0] == "api":
            rest = a[1:]
            ep = next((t for t in rest if re.search(r"repos/[^/]+/[^/]+/issues/?$", t)), None)
            if not ep:
                continue
            method = "GET"
            post = False
            i = 0
            while i < len(rest):
                t = rest[i]
                nxt = rest[i + 1] if i + 1 < len(rest) else ""
                if t in ("-X", "--method"):
                    method = nxt.upper()
                    i += 1
                elif t in ("-f", "-F", "--field", "--raw-field"):
                    post = True
                    if re.match(r"^(title|body)=", nxt):
                        v = nxt.split("=", 1)[1]
                        (title if nxt.startswith("title=") else text).append(
                            read_file(v[1:], cwd)
                            if t in ("-F", "--field") and v.startswith("@")
                            else v
                        )
                    i += 1
                elif t == "--input":
                    post = True
                    raw = read_file(nxt, cwd)
                    try:
                        j = json.loads(raw)
                        title.append(str(j.get("title") or ""))
                        text.append(str(j.get("body") or ""))
                    except Exception:
                        text.append(raw)
                    i += 1
                i += 1
            if method != "POST" and not post:
                continue
            m = re.search(r"repos/([^/]+/[^/]+)/issues", ep)
            repo = m.group(1)
        else:
            continue
        found.append((repo, " ".join(title), " ".join(text), env))
    return found


def main():
    if sys.argv[1:2] == ["--classify"]:
        rows = load_map()
        for line in sys.stdin:
            t = line.rstrip("\n")
            if t and not t.startswith("#"):
                v, p, _r, _w = classify(t, "", rows)
                print(f"{v}\t{p}\t{t}")
        return 0
    if sys.argv[1:2] == ["--verdict"]:
        v, p, r, w = classify(
            os.environ.get("ISSUE_TITLE", ""), os.environ.get("ISSUE_BODY", ""), load_map()
        )
        print(f"{v}\t{p}\t{r}\t{w}")
        return 0
    try:
        d = json.load(sys.stdin)
        if d.get("tool_name", "Bash") != "Bash":
            return 0
        ti = d.get("tool_input") or {}
        cmd = ti.get("command") or ""
        if "gh " not in cmd:
            return 0
        cwd = ti.get("cwd") or d.get("cwd") or os.getcwd()
        rows = None
        for repo, title, body, env in analyse(cmd, cwd):
            repo = repo or os.environ.get("GH_REPO") or env.get("GH_REPO") or cwd_repo(cwd)
            repo = norm_repo("github.com/" + repo) if repo.count("/") == 1 else repo
            if repo.lower() != MDAAI.lower():
                continue
            rows = rows if rows is not None else load_map()
            verdict, proj, prepo, why = classify(title, body, rows)
            if verdict == "allow":
                continue
            if verdict in ("note", "warn"):
                lvl = "NOTE" if verdict == "note" else "WARN"
                print(
                    f"{lvl} issue-repo-guard: allowed into MDAAI-HQ ({why}); if this is {proj}'s own product "
                    f"problem, file it in {prepo}: bin/main-ops/issue-file {proj} ...",
                    file=sys.stderr,
                )
                continue
            ok = env.get("ISSUE_REPO_OK") or os.environ.get("ISSUE_REPO_OK") or ""
            if len(ok) >= 10:
                print(f"NOTE issue-repo-guard: ISSUE_REPO_OK accepted ({ok})", file=sys.stderr)
                continue
            print(
                f"REFUSED WHY:ISSUE-REPO {proj} -> file it in {prepo}: "
                f"bin/main-ops/issue-file {proj} --title ... --body ... "
                f"(already filed in MDAAI-HQ: gh issue transfer <N> {prepo})",
                file=sys.stderr,
            )
            return 2
        return 0
    except Exception as e:
        print(f"WARN issue-repo-guard internal error, allowing: {e!r}", file=sys.stderr)
        return 0


if __name__ == "__main__":
    sys.exit(main())
