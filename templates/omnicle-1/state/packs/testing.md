# pack testing
pull when: writing or running tests, CI, builds, simulators or devices, a red result, a release check

Guard at the end of each line; MISSING = no program holds it yet.

- T1 Everything that is delivered works and passes. A red CI is repaired within a day and nothing is published on red. Guard: `bin/main-ops/ci-local`, `bin/main-ops/land-card.sh`.
- T2 A test is never made weaker, skipped or removed to get green. Guard: `bin/main-ops/judge-card.sh`, else MISSING.
- T3 Tests enter and leave every screen and every public command on a real build, not only the easy path. Guard: MISSING.
- T4 Test on the real target: the right simulator, device, runtime or database. When it is missing, say so and stop. Guard: MISSING.
- T5 Tests that need a database get one through the project's own runner; "no database" is not a machine fault to report. Guard: MISSING.
- T6 One failing test is repeated alone with a filter until it passes; then the whole suite runs once. Guard: `bin/gate/tree-reuse-guard.py`.
- T7 The heavy check runs once for one tree; every later gate uses that result as long as the tree is the same. Guard: `bin/main-ops/treecache`, `bin/gate/tree-reuse-guard.py`.
- T8 In an edit loop use hot reload; a full build is for proof, for release, and for changes hot reload cannot carry. Guard: `bin/gate/hot-loop-guard.py`, `bin/main-ops/hotbuild_class.py`.
- T9 Quick checks first, slow builds after; a slow build is stopped when a quick check has failed. Guard: `bin/main-ops/ci-local`.
- T10 The full local check passes before every push. Guard: `ops/git-hooks`, `bin/gate/full-chain`.
- T11 A change to platform code needs a real build on that platform before it lands. Guard: `bin/main-ops/place-run`, else MISSING.
- T12 A release build waits until all checks are green on one and the same commit. Guard: `bin/main-ops/ship`, else MISSING.
- T13 Done means built, tested, committed and landed. Guard: `bin/main-ops/land-guard`, `bin/main-ops/done-add`.
- T14 A script ends with the verdict of its tests; a clean-up step may not decide its exit code. Guard: MISSING.
- T15 A copy of a repository made for a test leaves out links that point back into the original. Guard: MISSING.
- T16 A test environment is removed after it passed; shared base installs and warm caches stay during the work and are cleaned at the end of the period. Guard: `bin/main-ops/artifact-sweep`, `bin/main-ops/gc`.
- T17 A new backend is proven with full request traces and with generated edge cases, not with a few hand-made calls. Guard: MISSING.
- T18 State, payment, sync, cache and protocol logic gets a model and mutants, not only examples. Guard: MISSING.
- T19 Dependencies are scanned for known faults; each finding becomes a card. Guard: MISSING.
- T20 The code follows the design standard of its project all the time; a refactor is due before each production release, not after. Guard: MISSING.
- T21 One toolchain per language in a project, and one formatter that runs at commit. Guard: `ops/git-hooks`.
- T22 Testers get one build, checked by its hash, and sign in the normal way; no special links or codes. Guard: MISSING.
- T23 Every report from a tester and every fault becomes an issue in the tracker of its project, with platform and build; the issue is updated when the fix lands. Guard: `bin/main-ops/issue-file`, `bin/gate/issue-repo-guard.py`, `bin/main-ops/issue-close-landed`.
- T24 An item stays open until the one who asked confirms it; building it does not close it. Guard: MISSING.
