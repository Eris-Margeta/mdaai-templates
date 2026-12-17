# FACTORY: each rule of AGENTS.md with its guard

Every rule is enforced by a guard (a script or hook that refuses and prints the legal path) or has a MISSING line.
The main session cuts cards for MISSING lines when there is room. Update this file in the same step as a new guard.

| # | Rule (AGENTS.md section) | Guard or MISSING |
|---|---|---|
| F1 | Owner orders filed verbatim before work starts (2) | MISSING: message-capture hook that stores every owner message verbatim |
| F2 | Corrections obeyed first; start prompt begins with CORRECTIONS (2) | MISSING: start-prompt generator that puts CORRECTIONS first |
| F3 | Every card has ORDER, TIER, FILES, ACCEPT, TEST, RESULT (4) | GUARD: tools/guards/check-card.sh |
| F4 | Parallel cards have non-overlapping FILES (4) | MISSING: launcher overlap check |
| F5 | Result is one DID/DIDNT line; launcher reruns TEST after DID (5) | MISSING: launcher wrapper |
| F6 | Workers never land their own work; judge before land; one fix round (6) | MISSING: landing script that requires a GOOD verdict for the exact version |
| F7 | Mistakes recorded with Guard or MISSING (7) | MISSING: doctor script that checks every MISTAKES entry has one |
| F8 | Slow steps in background; no fixed timeouts (8) | MISSING: hook that blocks known slow commands in the foreground |
| F9 | Raw data immutable, checksum manifest (9) | GUARD: tools/guards/check-raw-immutable.sh |
| F10 | Data-touching cards carry DATASAFE P1..P4 (9) | GUARD: tools/guards/check-card.sh (refuses a data card without DATASAFE) |
| F11 | No private facts in public text (10) | GUARD: tools/privacy-scan.sh <denylist> |
| F12 | Issues in the owning tracker with category + priority (11) | MISSING: issue-filing helper that refuses a missing category/priority |
| F13 | Registry updated with every machine/service/folder change (13) | MISSING: registry diff check at handover |
| F14 | Handover at the context budget, never compaction (3) | MISSING: context meter + handover gate |
| F15 | Placeholders filled before a file is in force (17) | GUARD: tools/guards/check-placeholders.sh |
| F16 | The scaffold keeps its shape (STRUCTURE.md) | GUARD: tools/guards/check-structure.sh |
