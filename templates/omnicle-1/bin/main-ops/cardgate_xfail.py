#!/usr/bin/env python3
# cardgate_xfail.py: runs a test command and passes it only if every failure is one listed as expected.
# Called by the card gate (cardgate_lane.py) when a card declares known failures.
# Without it, a known failure blocks every card, or hides a new failure next to it.
import fnmatch, json, os, re, shlex, subprocess, sys, tempfile

ANSI = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
RECAP = re.compile(r"^\d+ tests? failed:$")
TIME = re.compile(r" \[[0-9.]+m?s\]$")


def split_top(cmd):
    segs, cur, depth, q, i = [], "", 0, "", 0
    while i < len(cmd):
        c = cmd[i]
        if q:
            cur += c
            if c == "\\" and q == '"' and i + 1 < len(cmd):
                cur += cmd[i + 1]
                i += 1
            elif c == q:
                q = ""
        elif c == "\\" and i + 1 < len(cmd):
            cur += c + cmd[i + 1]
            i += 1
        elif c in "'\"`":
            q = c
            cur += c
        elif c in "({":
            depth += 1
            cur += c
        elif c in ")}":
            depth -= 1
            cur += c
        elif depth <= 0 and cmd.startswith(" && ", i):
            segs.append(cur)
            cur = ""
            i += 3
        else:
            cur += c
        i += 1
    segs.append(cur)
    return [s.strip() for s in segs if s.strip()]


def norm(p):
    return p[2:] if p.startswith("./") else p


def file_match(pat, hdr):
    pat, hdr = norm(pat), norm(hdr)
    return (
        fnmatch.fnmatch(hdr, pat)
        or hdr.endswith("/" + pat)
        or pat.endswith("/" + hdr)
        or pat == hdr
    )


SUMMARY = re.compile(r"^\s*(\d+) (pass|fail|error)s?$")


def parse(text):
    fails, cur, pend, unh, post, summ = [], "", None, None, False, {}
    for raw in text.splitlines():
        l = ANSI.sub("", raw).rstrip("\r")
        if RECAP.match(l):
            post = True
            continue
        m = SUMMARY.match(l)
        if m and (post or "Ran " in text):
            summ[m.group(2)] = int(m.group(1))
            continue
        if post:
            continue
        if re.match(r"^\S.*:$", l) and not l.startswith(("(", "error")) and ("/" in l or "." in l):
            cur = l[:-1]
        elif l.startswith("(fail) "):
            fails.append((cur, TIME.sub("", l[7:])))
            pend = None
        elif l.startswith("(pass) "):
            if pend or unh:
                return fails, unh or pend
        elif l.startswith("# Unhandled error"):
            unh = unh or "%s (%s)" % (l, cur)
        elif l.startswith("error: ") and pend is None:
            pend = l
    if unh:
        return fails, unh
    if summ.get("error", 0) > 0:
        return fails, "bun summary: %d error" % summ["error"]
    if "fail" in summ and summ["fail"] != len(fails):
        return fails, "bun summary: %d fail != %d parsed fails" % (summ["fail"], len(fails))
    return fails, pend


SKIP_WORDS = ("env", "exec", "command", "time")
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")


def first_word_missing(seg, env):
    try:
        toks = shlex.split(seg)
    except ValueError:
        return False
    i = 0
    while i < len(toks) and (ASSIGN.match(toks[i]) or toks[i] in SKIP_WORDS):
        i += 1
    if i >= len(toks):
        return False
    w = toks[i]
    if "/" in w:
        return not (os.path.isfile(w) and os.access(w, os.X_OK))
    r = subprocess.run(["bash", "-c", 'type -t "$1"', "_", w], env=env, capture_output=True)
    return r.returncode != 0


def main(argv):
    if len(argv) < 4 or argv[0] != "--expect-file" or argv[2] != "--":
        print("usage: cardgate_xfail.py --expect-file <json> -- <cmd>", file=sys.stderr)
        return 64
    entries = json.load(open(argv[1]))
    cmd = " ".join(argv[3:])
    segs = split_top(cmd)
    d = tempfile.mkdtemp(prefix="xfail.", dir=os.environ.get("TMPDIR") or "/tmp")
    script = "".join(
        '{ %s\n} >"%s/%d.out" 2>&1; echo $? >"%s/%d.rc"\n' % (s, d, i, d, i)
        for i, s in enumerate(segs)
    )
    env = dict(os.environ, PATH=os.path.expanduser("~/.bun/bin") + ":" + os.environ.get("PATH", ""))
    subprocess.run(["bash", "-c", script], env=env)
    res = []
    for i, s in enumerate(segs):
        try:
            rc = int(open("%s/%d.rc" % (d, i)).read().strip())
            out = open("%s/%d.out" % (d, i), errors="replace").read()
        except (OSError, ValueError):
            rc, out = 1, "segment did not run"
        res.append((s, rc, out))
    for f in os.listdir(d):
        os.unlink(os.path.join(d, f))
    os.rmdir(d)
    allout = "\n".join("$ %s (rc=%d)\n%s" % r for r in res)
    for s, rc, out in res:
        if rc in (126, 127) and first_word_missing(s, env):
            print(out + "\nxfail: segment rc=%d: %s" % (rc, s))
            return 127
    pe = [e for e in entries if "::" not in e]
    te = [e.split("::", 1) for e in entries if "::" in e and not e.startswith("output::")]
    oe = [e[8:] for e in entries if e.startswith("output::")]
    pe = [e for e in pe]
    why = None
    seen_files, seen_tests, seen_lines = set(), set(), set()
    bare_hits = []
    for s, rc, out in res:
        fails, stray = parse(out)
        if stray and (fails or "Unhandled error" in stray or stray.startswith("bun summary:")):
            why = why or "undeclared failure: %s" % stray
        for f, n in fails:
            ok = any(file_match(p, f) for p in pe) or any(
                file_match(p, f) and n == t for p, t in te
            )
            for p in pe:
                if file_match(p, f):
                    seen_files.add(p)
            for p, t in te:
                if file_match(p, f) and n == t:
                    seen_tests.add((p, t))
            if ok and any(file_match(p, f) for p in pe):
                bare_hits.append((f, n))
            if not ok:
                why = why or "undeclared failure: %s (%s)" % (n, f)
        if rc != 0 and not fails:
            lines = {ANSI.sub("", l).rstrip("\r") for l in out.splitlines()}
            hit = [o for o in oe if o in lines]
            seen_lines.update(hit)
            if not hit:
                last = [l for l in out.splitlines() if l.strip()][-1:] or [""]
                why = why or "undeclared failure: segment rc=%d `%s`: %s" % (
                    rc,
                    s[:80],
                    last[0][:200],
                )
    for p in pe:
        hits = {h for h in bare_hits if file_match(p, h[0])}
        if len(hits) > 1:
            print(
                "xfail WARN: bare-path %s excused %d fails in %d files; prefer path::<test name>"
                % (p, len(hits), len({h[0] for h in hits})),
                file=sys.stderr,
            )
    if not why:
        miss = [p for p in pe if p not in seen_files] + [
            "%s::%s" % tuple(x) for x in te if tuple(x) not in seen_tests
        ]
        miss += ["output::" + o for o in oe if o not in seen_lines]
        if miss:
            if all(rc == 0 for _, rc, _ in res):
                why = "passed: defect fixed, drop the EXPECT-FAIL: %s" % miss[0]
            else:
                why = "not observed: %s" % miss[0]
    if why:
        print("EXPECT-FAIL: " + why)
        print(allout[-6000:])
        return 1
    print(
        "EXPECT-FAIL ok: only the %d declared failure entr%s observed"
        % (len(entries), "y" if len(entries) == 1 else "ies")
    )
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
