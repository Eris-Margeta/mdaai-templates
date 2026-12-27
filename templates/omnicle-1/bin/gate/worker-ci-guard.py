#!/usr/bin/env python3
# worker-ci-guard.py: refuses a worker's attempt to start the full or smoke test pipeline.
# Runs as a hook of the AI session before a shell command; single jobs are allowed.
# Without it, many workers run the same slow pipeline that the landing step runs anyway.
import json, os, re, shlex, sys

SEP = {";", "&&", "||", "|", "&", "\n", "(", ")"}
WRAPPERS = {
    "bg",
    "htim",
    "heavy-lock",
    "step-time",
    "timeout",
    "nice",
    "ionice",
    "env",
    "exec",
    "command",
    "nohup",
    "time",
    "sudo",
    "systemd-run",
    "npx",
    "python3",
    "python",
    "q",
    "wait-active",
    "flock",
    "stdbuf",
}
ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
MSG = (
    "WORKER-CI-GUARD (bundled CI): workers never run ci-local smoke/full; "
    "autoland owns CI; run your filtered test (cargo test -p <crate>, vitest <file>, ci-local --jobs <job>). "
    "Brief-ordered exception: CI_LOCAL_WORKER_OK=<reason> ci-local ...\n"
)


def segments(cmd):
    lex = shlex.shlex(cmd, posix=True, punctuation_chars=";&|()")
    lex.whitespace_split = True
    lex.commenters = ""
    out, cur = [], []
    for t in lex:
        if t in SEP or set(t) <= set(";&|()"):
            if cur:
                out.append(cur)
            cur = []
        else:
            cur.append(t)
    if cur:
        out.append(cur)
    return out


def refused(cmd):
    for seg in segments(cmd.replace("\n", " ; ")):
        i, ok = 0, False
        while i < len(seg) and ASSIGN.match(seg[i]):
            k, v = seg[i].split("=", 1)
            ok = ok or (k == "CI_LOCAL_WORKER_OK" and v.strip() != "")
            i += 1
        if i >= len(seg) or ok:
            continue
        head = os.path.basename(seg[i])
        if head != "ci-local" and head not in WRAPPERS:
            continue
        for j in range(i, len(seg)):
            if os.path.basename(seg[j]) != "ci-local":
                continue
            rest = seg[j + 1 :]
            if any(a == "--jobs" or a.startswith("--jobs=") for a in rest):
                break
            if any(
                ASSIGN.match(a) and a.startswith("CI_LOCAL_WORKER_OK=") and a[19:] for a in seg[i:j]
            ):
                break
            return " ".join(seg)
    return None


def main():
    if not os.environ.get("MDAAI_WORKER_ID"):
        return 0
    if os.environ.get("CI_LOCAL_WORKER_OK", "").strip():
        return 0
    data = json.load(sys.stdin)
    if data.get("tool_name", "Bash") != "Bash":
        return 0
    bad = refused((data.get("tool_input") or {}).get("command", "") or "")
    if bad:
        sys.stderr.write(MSG + "refused: %s\n" % bad[:200])
        return 2
    return 0


if __name__ == "__main__":
    try:
        rc = main()
    except Exception as e:
        sys.stderr.write(
            "WARN worker-ci-guard crashed (%s: %s): allowing\n" % (type(e).__name__, e)
        )
        rc = 0
    sys.exit(rc)
