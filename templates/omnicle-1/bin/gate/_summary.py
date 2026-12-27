#!/usr/bin/env python3
# _summary.py: makes a Python gate always end with one clear PASS or FAIL line.
# Imported by gate programs; it also covers early exits and crashes.
# Without it, a gate that died halfway can look as if it passed.
"""Final stdout verdict for Python gates, including early exits and exceptions."""

import sys
import subprocess


def command(argv):
    result = subprocess.run(argv, capture_output=True, text=True)
    sys.stdout.write(result.stdout)
    sys.stderr.write(result.stderr)
    sys.exit(result.returncode)


class _Stream:
    def __init__(self, stream, summary, stderr=False):
        self.stream, self.summary, self.stderr = stream, summary, stderr
        self.pending = ""

    def write(self, text):
        self.pending += text
        while "\n" in self.pending:
            line, self.pending = self.pending.split("\n", 1)
            self.record(line)
        return self.stream.write(text)

    def record(self, line):
        if line.strip() and (
            self.stderr or line.startswith(("REFUSED ", "FAIL ", "BLOCKED ", "refused:"))
        ):
            if not self.summary.error:
                self.summary.error = (
                    line.split(";", 1)[0].strip() if line.startswith("REFUSED ") else line.strip()
                )

    def __getattr__(self, name):
        return getattr(self.stream, name)


class summary:
    def __enter__(self):
        self.error, self.counts = "", "checks=1"
        self.stdout, self.stderr = sys.stdout, sys.stderr
        sys.stdout = _Stream(sys.stdout, self)
        sys.stderr = _Stream(sys.stderr, self, stderr=True)
        return self

    def __exit__(self, kind, error, traceback):
        sys.stdout.record(sys.stdout.pending)
        sys.stderr.record(sys.stderr.pending)
        sys.stdout, sys.stderr = self.stdout, self.stderr
        rc = error.code if isinstance(error, SystemExit) else 1 if kind else 0
        if rc or self.error:
            reason = self.error or (
                (str(error) or kind.__name__) if kind and kind is not SystemExit else f"exit {rc}"
            )
            print("FAIL " + " ".join(reason.split()), flush=True)
        else:
            print("PASS " + self.counts, flush=True)
        return False


if __name__ == "__main__":
    with summary() as verdict:
        verdict.counts = "checks=0"
        print(__doc__)
