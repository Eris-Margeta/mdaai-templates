#!/usr/bin/env python3
# ledger-report.py: sums up usage records per model: attempts, finished and landed work, and tokens.
# Run by hand.
# Without it, the choice of a model for a kind of task rests on a guess.
"""Read attributed JSONL, card LEDGER.json, Claude Markdown or usage SQLite ledgers."""

import argparse
from collections import defaultdict
import datetime
import json, os
from pathlib import Path
import re
import sqlite3
from zoneinfo import ZoneInfo


def rows(path):
    path = Path(path)
    if path.suffix in (".sqlite", ".db"):
        with sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True) as db:
            db.row_factory = sqlite3.Row
            for record in db.execute("SELECT * FROM usage"):
                r = dict(record)
                if r.get("attribution"):
                    value = json.loads(r["attribution"])
                    value["landed"] = r.get("landed") == 1
                    yield value
        return
    text = path.read_text()
    if path.suffix == ".md":
        for match in re.finditer(r"<!-- attribution (.*?) -->", text):
            yield json.loads(match[1])
    elif path.suffix == ".json":
        data = json.loads(text)
        for r in data if isinstance(data, list) else data.get("rows", [data]):
            attempts = r.get("attempts") or [r]
            for index, a in enumerate(attempts):
                yield dict(
                    a,
                    landed=(
                        a.get("landed") is True
                        or (r.get("landed") is True and index == len(attempts) - 1)
                    ),
                )
    else:
        for line in text.splitlines():
            if line.strip():
                yield json.loads(line)


def aggregate(records):
    groups = defaultdict(
        lambda: dict(attempts=0, DID=0, landed=0, tokens=0, cached=0, own_blockers=0)
    )
    for r in records:
        g = groups[(r.get("provider") or "unknown", r.get("served_model") or "unknown")]
        s = r.get("size") or {}
        g["tokens"] += sum(s.get(k) or 0 for k in ("input_tokens", "output_tokens"))
        g["cached"] += s.get("cached_tokens") or 0
        if r.get("outcome") == "own-blocker":
            g["own_blockers"] += 1
            continue
        g["attempts"] += 1
        g["DID"] += r.get("outcome") == "DID"
        g["landed"] += r.get("landed") is True
    return groups


def display_ts(value):
    return (
        datetime.datetime.fromisoformat(value.replace("Z", "+00:00"))
        .astimezone(ZoneInfo(os.environ.get("TZ") or "UTC"))
        .isoformat()
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("ledgers", nargs="*", type=Path)
    parser.add_argument("--ledger", action="append", type=Path, default=[])
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    paths = args.ledgers + args.ledger
    if not paths:
        root = Path(__file__).resolve().parents[1]
        paths = [
            root / "state/usage/attribution.jsonl",
            root / "state/usage/ledger.sqlite",
            root / "state/FABLE-CONSULT-LEDGER.md",
        ]
        paths += sorted(root.glob("lanes/*/w-*/LEDGER.json"))
        paths = [p for p in paths if p.exists()]
    records = [r for p in dict.fromkeys(paths) for r in rows(p) if "outcome" in r and "size" in r]
    groups = aggregate(records)

    def line(provider, model, g):
        rate = g["landed"] / g["attempts"] if g["attempts"] else 0
        return (
            f"{provider}/{model} attempts={g['attempts']} DID={g['DID']} landed={g['landed']} "
            f"landed-per-attempt={rate:.3f} tokens={g['tokens']} cached={g['cached']} own-blocker={g['own_blockers']}"
        )

    if args.summary:
        print(
            " | ".join(line(*key, g) for key, g in sorted(groups.items()))
            or "attempts=0 DID=0 landed=0 landed-per-attempt=0.000 tokens=0"
        )
    else:
        for key, g in sorted(groups.items()):
            print(line(*key, g))
        dates = [r["ts"] for r in records if isinstance(r.get("ts"), str)]
        if dates:
            print("local time: " + display_ts(min(dates)) + " .. " + display_ts(max(dates)))


if __name__ == "__main__":
    main()
