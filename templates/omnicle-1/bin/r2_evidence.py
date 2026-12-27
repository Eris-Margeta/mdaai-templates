# r2_evidence.py: checks that a card is approved and that its recorded test evidence is genuine and matches.
# Called by card-lint; without an admission policy file the approval check is skipped.
# Without it, a card can start or pass on proof that belongs to other code or another run.
import hashlib
import fnmatch
import json
import math
import os
from pathlib import Path
import re
import shlex


def digest(value):
    return hashlib.sha256(value.encode() if isinstance(value, str) else value).hexdigest()


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate evidence key: " + key)
        result[key] = value
    return result


def parse_json(content):
    try:
        return json.loads(content, object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError) as e:
        raise ValueError("missing or malformed evidence") from e


def read_json(path):
    try:
        return parse_json(Path(path).read_bytes())
    except OSError as e:
        raise ValueError("missing or malformed evidence") from e


def local_path(root, path):
    root = Path(root).resolve()
    path = Path(path)
    if path.is_absolute() or ".." in path.parts:
        raise ValueError("evidence path must be relative")
    resolved = (root / path).resolve()
    if not resolved.is_relative_to(root) or resolved == root:
        raise ValueError("evidence path escapes trusted root")
    return resolved


def _load_receipt(root, path, *, kind, subject, base, candidate, profile_digest, command_argv):
    receipt = read_json(local_path(root, path))
    expected = dict(
        schema=1,
        kind=kind,
        subject=subject,
        base=base,
        candidate=candidate,
        profile_digest=profile_digest,
        command_argv=command_argv,
    )
    if any(receipt.get(k) != v for k, v in expected.items()):
        raise ValueError("receipt identity mismatch")
    if (
        not isinstance(command_argv, list)
        or not command_argv
        or not all(isinstance(a, str) and a for a in command_argv)
    ):
        raise ValueError("invalid command argv")
    if not re.fullmatch(r"[0-9a-f]{64}", profile_digest or "") or not re.fullmatch(
        r"(?:[0-9a-f]{40}|[0-9a-f]{64})", base or ""
    ):
        raise ValueError("invalid receipt digest or revision")
    if candidate is not None and not re.fullmatch(r"(?:[0-9a-f]{40}|[0-9a-f]{64})", candidate):
        raise ValueError("invalid candidate revision")
    start, end = receipt.get("started_at"), receipt.get("completed_at")
    if (
        any(type(t) not in (int, float) or not math.isfinite(t) for t in (start, end))
        or not 0 <= start < end
    ):
        raise ValueError("incomplete receipt timestamps")
    if type(receipt.get("exit_code")) is not int or receipt.get("skipped", 0) != 0:
        raise ValueError("invalid or skipped receipt")
    raw, seen = [], set()
    if not receipt.get("evidence"):
        raise ValueError("missing raw evidence")
    for item in receipt["evidence"]:
        path = local_path(root, item["path"])
        if path in seen:
            raise ValueError("duplicate raw evidence")
        seen.add(path)
        try:
            content = path.read_bytes()
        except OSError as e:
            raise ValueError("missing raw evidence") from e
        if digest(content) != item.get("sha256"):
            raise ValueError("raw evidence digest mismatch")
        raw.append(parse_json(content))
    return dict(receipt, raw=raw)


def load_receipt(root, path, *, kind, subject, base, candidate, profile_digest, command_argv):
    try:
        return _load_receipt(
            root,
            path,
            kind=kind,
            subject=subject,
            base=base,
            candidate=candidate,
            profile_digest=profile_digest,
            command_argv=command_argv,
        )
    except (KeyError, TypeError, IndexError, AttributeError) as e:
        raise ValueError("malformed receipt envelope") from e


def validate_check_pair(base_receipt, candidate_receipt):
    for key in (
        "schema",
        "kind",
        "subject",
        "base",
        "profile_digest",
        "command_argv",
        "check_digest",
        "environment_digest",
    ):
        if not base_receipt.get(key) or base_receipt.get(key) != candidate_receipt.get(key):
            raise ValueError("CHECK/environment mismatch")
    if base_receipt.get("candidate") is not None or not candidate_receipt.get("candidate"):
        raise ValueError("wrong CHECK revision sides")
    if (
        type(base_receipt.get("exit_code")) is not int
        or type(candidate_receipt.get("exit_code")) is not int
        or base_receipt["exit_code"] == 0
        or candidate_receipt["exit_code"] != 0
    ):
        raise ValueError("CHECK must fail on base and pass on candidate")
    if base_receipt.get("skipped", 0) or candidate_receipt.get("skipped", 0):
        raise ValueError("skipped CHECK")


def check_paths(repo, check, system_executables=()):
    if re.search(r"\$\(|`|\$\{?(?!PWD\b)[A-Za-z_]", check):
        raise ValueError("CHECK has unverifiable dynamic paths")
    try:
        lexer = shlex.shlex(
            check.replace("${PWD}", str(repo)).replace("$PWD", str(repo)),
            posix=True,
            punctuation_chars=";&|<>()",
        )
        lexer.whitespace_split = True
        tokens = list(lexer)
    except ValueError as e:
        raise ValueError("CHECK shell syntax") from e
    command_position = True
    for token in tokens:
        if token in (";", "&&", "||", "|", "&", "(", ")"):
            command_position = True
            continue
        executable = command_position and token in system_executables
        if token not in (">", ">>", "<", "<<", "2>") and "=" not in token:
            command_position = False
        for value in token.split("="):
            value = value.strip(";|&<>()")
            if executable and value == token:
                continue
            if "/" in value or value in (".", "..", "~") or (Path(repo) / value).is_symlink():
                if value.startswith("-") and not value.startswith("../"):
                    value = value.lstrip("-")
                p = Path(value)
                if (
                    "~" in value
                    or ".." in p.parts
                    or not (Path(repo) / p).resolve().is_relative_to(Path(repo).resolve())
                ):
                    raise ValueError("CHECK paths must be worktree-local")


def covered(path, scope):
    return any(
        root in (".", "./")
        or path == root.rstrip("/")
        or path.startswith(root.rstrip("/") + "/")
        or glob_match(Path(path).parts, Path(root).parts)
        for root in scope
    )


def glob_match(parts, pattern):
    if not pattern:
        return not parts
    if pattern[0] == "**":
        return any(glob_match(parts[i:], pattern[1:]) for i in range(len(parts) + 1))
    return bool(
        parts and fnmatch.fnmatchcase(parts[0], pattern[0]) and glob_match(parts[1:], pattern[1:])
    )


def admission(data, repo, *, root=None):
    explicit = root or os.environ.get("R2_ADMISSION_ROOT")
    root = Path(explicit or Path(__file__).resolve().parents[1] / "state/r2/admission")
    if not explicit and not (root / "policy.json").is_file():
        return None
    policy = read_json(local_path(root, "policy.json"))
    queue = read_json(local_path(root, "approved.json"))
    cid = data.get("ID", "")
    matches = [item for item in queue if item.get("id") == cid]
    if len(matches) != 1:
        raise ValueError("approved queue requires exactly one card binding")
    item = matches[0]
    scope = data.get("scope", [])
    title = data.get("TITLE", "")
    if (
        not title
        or len(title) > 72
        or "\n" in title
        or re.match(r"(CONTEXT|CHANGE|CHECK)\b", title, re.I)
    ):
        raise ValueError("short explicit TITLE required")
    if (
        item.get("repo") != data.get("REPO")
        or item.get("goal_digest") != digest(data.get("DO", ""))
        or item.get("scope") != scope
        or item.get("title") != title
    ):
        raise ValueError("approved queue binding mismatch")
    own_set = item.get("own_set")
    if not isinstance(own_set, list) or not own_set:
        raise ValueError("missing approved own-set")
    if any(
        not isinstance(path, str)
        or path.startswith("/")
        or ".." in Path(path).parts
        or not covered(path, scope)
        for path in own_set
    ):
        raise ValueError("own-set omitted from CHANGE")
    check = data.get("CHECK", "")
    if not check:
        raise ValueError("missing CHECK")
    check_paths(repo, check, policy.get("system_executables", []))
    subject = {"card": cid, "repo": data["REPO"]}
    base, profile = item["base"], item["profile_digest"]
    if data.get("base") is not None and data["base"] != base:
        raise ValueError("approved base mismatch")
    facts = load_receipt(
        root,
        item["preflight"],
        kind="admission",
        subject=subject,
        base=base,
        candidate=None,
        profile_digest=profile,
        command_argv=["bash", "-c", check],
    )
    if facts.get("issuer") != policy.get("preflight_issuer") or not policy.get("preflight_issuer"):
        raise ValueError("untrusted preflight issuer")
    if facts.get("check_digest") != digest(check) or facts.get("environment_digest") != item.get(
        "environment_digest"
    ):
        raise ValueError("CHECK/environment mismatch")
    if facts["exit_code"] == 0:
        raise ValueError("CHECK must fail on base")
    raw = facts["raw"][0]
    if (
        raw.get("sandbox_profile") != profile
        or raw.get("environment_digest") != item["environment_digest"]
    ):
        raise ValueError("sandbox environment mismatch")
    if not isinstance(item.get("required_tools"), list) or not isinstance(
        raw.get("available_tools"), list
    ):
        raise ValueError("missing CHECK prerequisites inventory")
    if not set(item["required_tools"]).issubset(raw["available_tools"]):
        raise ValueError("CHECK prerequisites unavailable")
    if item.get("missing_tool") and raw.get("missing_tool") != {
        "tool": item["missing_tool"],
        "method": "isolated-path",
        "observed_absent": True,
    }:
        raise ValueError("missing-tool simulation must be hermetic")
    if item.get("target") is not None:
        baseline = raw.get("baseline")
        if type(baseline) not in (float, int) or not math.isfinite(baseline):
            raise ValueError("missing measured baseline")
        if type(item["target"]) not in (float, int) or not math.isfinite(item["target"]):
            raise ValueError("invalid numeric target")
        if baseline > item["target"] and (
            not item.get("feasibility_approval")
            or raw.get("feasibility_approval") != item["feasibility_approval"]
        ):
            raise ValueError("numeric target lacks approved feasibility evidence")
    inspection = raw.get("inspection", {})
    if not isinstance(inspection.get("repository"), list) or not isinstance(
        inspection.get("services"), list
    ):
        raise ValueError("repository/service inspection required")
    if (
        item.get("build_new")
        and inspection.get("existing_service")
        and (not item.get("extends_existing") or not covered(inspection["existing_service"], scope))
    ):
        raise ValueError("duplicate existing service requires extension scope")
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        "r2_readiness", Path(__file__).with_name("r2-launch-readiness.py")
    )
    readiness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(readiness)
    for kind, validator in (
        ("live_turn", readiness.live_turn),
        ("cache_ready", readiness.cache_ready),
    ):
        expected = dict(
            item["readiness"][kind],
            subject=subject,
            base=base,
            candidate=None,
            profile_digest=profile,
        )
        receipt = load_receipt(
            root,
            expected.pop("path"),
            kind=kind,
            **{
                k: expected[k]
                for k in ("subject", "base", "candidate", "profile_digest", "command_argv")
            },
        )
        validator(receipt, expected)
    return item
