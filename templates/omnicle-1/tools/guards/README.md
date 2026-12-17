# Guards

A guard refuses the wrong action, prints the legal path and exits non-zero. A guard counts only when
`test-guards.sh` proves it refuses a bad input and passes a good one.

| Guard | Rule (state/rules/FACTORY.md) | Status |
|---|---|---|
| `../privacy-scan.sh <denylist>` | F11 no private facts in public text | shipped |
| `check-card.sh <card>` | F3 card fields, F10 DATASAFE on data cards | shipped |
| `check-raw-immutable.sh <raw-dir>` | F9 raw data immutable | shipped |
| `check-placeholders.sh [--strict]` | F15 placeholders filled | shipped |
| `check-structure.sh` | F16 scaffold shape | shipped |
| launcher wrapper (reruns TEST after DID, refuses overlapping FILES) | F4, F5 | MISSING: build for your agent tool |
| landing script (GOOD verdict for the exact version, one land at a time) | F6 | MISSING |
| message-capture hook (owner messages stored verbatim) | F1 | MISSING: depends on your chat channel |
| context meter + handover gate | F14 | MISSING: depends on your agent tool's usage data |
| slow-step hook (background for known slow commands) | F8 | MISSING |
| doctor (every MISTAKES entry has Guard/MISSING; guards wired) | F7 | MISSING |

Run all: `bash tools/guards/test-guards.sh`.
