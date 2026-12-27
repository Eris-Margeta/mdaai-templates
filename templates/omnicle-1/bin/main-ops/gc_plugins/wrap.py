# wrap.py: sums up what the other cleanup jobs did and lists worktrees with unsaved work.
# A plugin of the gc cleanup tool; on one weekday it also prunes old remote branch refs.
# Without it, a cleanup that skips or fails every day can go unnoticed.
import os
import re
import subprocess
import tempfile
import time

NAME = "wrap"
DEFAULTS = {
    "mode": "dry",
    "min_age_h": 24,
    "max_g": 1,
    "repos": ["/opt/mdaai/hq"],
    "roots": {"host-main": ["/opt/mdaai/hq/state/out"], "host-b": ["/var/tmp"]},
}
UNPUSHED_RE = re.compile(
    r"UNRECONCILED|commits not on|archive push failed|WIP commit failed|unlanded"
)


def _lines(path, since):
    out = []
    with open(path, errors="replace") as f:
        for ln in f:
            m = re.match(r"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d) (.*)", ln.rstrip("\n"))
            if not m:
                continue
            try:
                t = time.mktime(time.strptime(m.group(1), "%Y-%m-%dT%H:%M:%S"))
            except ValueError:
                continue
            if t >= since:
                out.append((t, m.group(2)))
    return out


def _wt_reap(ctx, since):
    p = os.path.join(ctx.roots[0], "wt-reap.log")
    rows = [x for x in _lines(p, since) if not x[1].startswith("DRY ")]
    runs = [x for x in rows if x[1].startswith("DONE ")]
    reaped = sum(int(m.group(1)) for m in (re.match(r"DONE reaped=(\d+)", x[1]) for x in runs) if m)
    skips = {}
    for t, s in rows:
        m = re.match(r"SKIP (\S+) (.*)", s)
        if m:
            skips[m.group(1)] = (t, m.group(2))
    unp = {c: v for c, v in skips.items() if UNPUSHED_RE.search(v[1])}
    ld = os.environ.get("GC_LOG_DIR") or os.path.join(ctx.roots[0], "gc")
    os.makedirs(ld, exist_ok=True)
    with open(os.path.join(ld, ctx.machine + ".wt-reap-unpushed.tsv"), "w") as f:
        f.write("card\treason\tMB\tts\n")
        for c, (t, why) in sorted(unp.items()):
            f.write(
                "%s\t%s\t-\t%s\n"
                % (c, why[:160], time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(t)))
            )
    return "runs=%d reaped=%d skipped=%d refused_unpushed=%d (list: %s.wt-reap-unpushed.tsv)" % (
        len(runs),
        reaped,
        len(skips),
        len(unp),
        ctx.machine,
    )


def _scratch(ctx, since):
    p = os.path.join(ctx.roots[0], "scratch-reap.log")
    rows = _lines(p, since)
    runs = [
        m
        for m in (
            re.match(r"RUN (?:dry )?deleted=(\d+) freed=(\d+)M kept_git=(\d+)", x[1]) for x in rows
        )
        if m
    ]
    return "runs=%d deleted=%d freed=%dM kept_git(last)=%s" % (
        len(runs),
        sum(int(m.group(1)) for m in runs),
        sum(int(m.group(2)) for m in runs),
        runs[-1].group(3) if runs else "?",
    )


def _journal(args, pat):
    r = subprocess.run(
        ["journalctl"] + args + ["--since", "-24h", "--no-pager", "-o", "cat"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    if r.returncode != 0:
        raise RuntimeError("journalctl rc=%d %s" % (r.returncode, r.stderr.strip()[:80]))
    return [m for m in (re.search(pat, ln) for ln in r.stdout.splitlines()) if m], r.stdout


def _nightlane(ctx, since):
    ms, _ = _journal(["--user", "-u", "mdaai-nightlane-gc"], r"OK nightlane-gc removed=(\d+)")
    return "runs=%d removed=%d" % (len(ms), sum(int(m.group(1)) for m in ms))


def _h2(ctx, since):
    ms, txt = _journal(["-u", "host-b-cache-cap"], r"(?i)(freed|cap|trim)\S*[ =:]+\S+")
    if not txt.strip():
        return "unknown (no journal lines in 24h)"
    ls = [x for x in txt.splitlines() if x.strip()]
    real = [x for x in ls if not re.match(r"(Starting|Finished|Started|Consumed|.*\.service: )", x)]
    runs = len([x for x in ls if x.startswith("Finished ")])
    bad = len([x for x in ls if re.search(r"(?i)failed|error", x)])
    return "runs=%d failed=%d last=%s" % (runs, bad, (real or ls)[-1][:100])


def _prune(ctx, repo):
    tool = os.environ.get("WRAP_PRUNE_TOOL") or os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "git-prune-remote"
    )
    out = os.environ.get("WRAP_PRUNE_OUT") or tempfile.mkdtemp(prefix="wrap-prune.")
    r = subprocess.run(
        [tool, repo, "origin", "--dry-run"],
        capture_output=True,
        text=True,
        timeout=300,
        env=dict(os.environ, OUT=out),
    )
    m = re.search(
        r"remote-branches=(\d+) merged/archived-old=(\d+) to-archive=(\d+) protected-kept=(\d+)",
        r.stdout,
    )
    if r.returncode != 0 or not m:
        raise RuntimeError("rc=%d %s" % (r.returncode, (r.stderr or r.stdout).strip()[-100:]))
    return "remote-branches=%s prunable=%s to-archive=%s protected=%s" % m.groups()


def _row(ctx, label, fn, *a):
    try:
        ctx.keep("REPORT", "wrap:" + label, fn(*a))
    except FileNotFoundError as e:
        ctx.keep("REPORT", "wrap:" + label, "unknown (missing %s)" % (e.filename or e))
    except Exception as e:
        ctx.keep("REPORT", "wrap:" + label, "unknown (%s)" % (str(e)[:120] or type(e).__name__))


def plan(ctx):
    since = ctx.now - float(ctx.cfg.get("min_age_h", 24)) * 3600
    if ctx.machine == "host-main":
        _row(ctx, "wt-reap", _wt_reap, ctx, since)
        _row(ctx, "scratch-reap", _scratch, ctx, since)
        _row(ctx, "nightlane-gc", _nightlane, ctx, since)
        wd = (
            int(os.environ["WRAP_TODAY"])
            if os.environ.get("WRAP_TODAY")
            else time.localtime(ctx.now).tm_wday
        )
        if wd == 0:
            for repo in ctx.cfg.get("repos") or []:
                _row(ctx, "git-prune-remote:" + os.path.basename(repo), _prune, ctx, repo)
    elif ctx.machine == "host-b":
        _row(ctx, "host-b-cache-cap", _h2, ctx, since)
    return []
