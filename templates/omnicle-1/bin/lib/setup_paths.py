#!/usr/bin/env python3
# setup_paths.py: reads setup.toml and gives the folders, time zone and machine names to other programs.
# Used by gc and by setup_paths.sh, which shell programs load.
# Without it, each program could assume its own paths and work in the wrong place.
import os
import re
import sys

DEFAULT_HQ = "/opt/mdaai/hq"
DEFAULT_WORK = "/opt/mdaai/work"
DEFAULT_TZ = os.environ.get("TZ") or "UTC"
DEFAULT_MAIN = "host-main"
DEFAULT_BUILDERS = []
DEFAULT_MAC = ""
NAME_OK = re.compile(
    r"[A-Za-z0-9][A-Za-z0-9._-]*\Z"
)


class SetupError(Exception):
    pass


def candidates():
    own = os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__))))
    out = [own]
    try:
        with open(os.path.join(own, ".git")) as f:
            link = f.read().strip()
    except OSError:
        link = ""
    if link.startswith("gitdir: ") and "/.git/worktrees/" in link:
        out.append(link[len("gitdir: ") :].rsplit("/.git/worktrees/", 1)[0])
    out.append(DEFAULT_HQ)
    return out


def _folder(cfg, key, default, path):
    v = cfg.get("paths", {}).get(key) or default
    v = os.path.expanduser(v)
    if not os.path.isabs(v):
        raise SetupError("%s: [paths] %s = %r is not an absolute path" % (path, key, v))
    return os.path.normpath(v)


def read(path):
    try:
        import tomllib
    except ImportError:
        raise SetupError("%s needs Python 3.11 or newer to be read" % path) from None
    import zoneinfo

    try:
        with open(path, "rb") as f:
            cfg = tomllib.load(f)
        m = cfg.get("machines", {})
        tz = cfg.get("language", {}).get("timezone") or "UTC"
        zoneinfo.ZoneInfo(tz)
        out = {
            "hq": _folder(cfg, "hq", os.path.dirname(path), path),
            "work": _folder(cfg, "work", "~/mdaai-work", path),
            "secrets": _folder(cfg, "secrets", "~/.secrets", path),
            "tz": tz,
            "main": m.get("main") or DEFAULT_MAIN,
            "builders": m.get("builders") or [],
            "mac": m.get("mac") or "",
            "file": path,
        }
    except SetupError:
        raise
    except Exception as e:
        raise SetupError("%s cannot be used: %s: %s" % (path, type(e).__name__, e)) from None
    if not isinstance(out["builders"], list):
        raise SetupError("%s: [machines] builders is not a list" % path)
    names = [out["main"]] + out["builders"] + ([out["mac"]] if out["mac"] else [])
    for n in names:
        if not isinstance(n, str) or not NAME_OK.match(n):
            raise SetupError("%s: [machines] %r is not a machine name" % (path, n))
    if len(set(names)) != len(names):
        raise SetupError("%s: [machines] names one machine twice" % path)
    return out


def load():
    for d in candidates():
        p = os.path.join(d, "setup.toml")
        if os.path.lexists(p):
            return read(p)
    return {
        "hq": DEFAULT_HQ,
        "work": DEFAULT_WORK,
        "secrets": os.path.expanduser("~/.secrets"),
        "tz": DEFAULT_TZ,
        "main": DEFAULT_MAIN,
        "builders": list(DEFAULT_BUILDERS),
        "mac": DEFAULT_MAC,
        "file": "",
    }


def main(argv):
    if argv != ["sh"]:
        sys.stderr.write("usage: setup_paths.py sh\n")
        return 2
    import shlex

    try:
        s = load()
    except SetupError as e:
        sys.stderr.write("setup_paths: %s\n" % e)
        return 2
    for k in ("hq", "work", "tz", "file"):
        print("SETUP_%s=%s" % (k.upper(), shlex.quote(s[k])))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
