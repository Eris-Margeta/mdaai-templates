# NIGHT MODE: how the setup works while the owner is away

Night mode begins at the start of the quiet hours in `setup.toml` (`[quiet]`), once the day's clean-ups are done, and ends with the morning report. The limits come from `[budget]` (workers at night, heavy jobs, money). Each rule names its guard; MISSING means no program holds it yet.

- N1 Before the night starts: land or park what is finished, remove merged worktrees and branches, empty scratch, and write the plan for the night where the morning will find it. Guard: `bin/main-ops/wt-inventory`, `bin/main-ops/gc`.
- N2 Use what you have: every machine and every seat the night budget allows does real work from the queue. A free seat with waiting work is a fault. Guard: `bin/main-ops/idle-demand`, `bin/main-ops/watchdog`.
- N3 Nobody wakes the owner. A decision that can be undone is taken with the recommended choice and written down; one that cannot be undone, or needs an approval from `[approve]`, waits for the morning while other work goes on. Guard: `bin/gate/bell-guard.py`, else MISSING.
- N4 CI only when it is needed: cut cards so that CI runs once for a batch, never twice on the same input, and so that a slow run does not hold up the next card. Guard: `bin/main-ops/ci-local` (result cache), `bin/main-ops/ci-queue`, `bin/gate/tree-reuse-guard.py`.
- N5 Land as you go: every finished card is checked, judged and landed during the night. The morning does not start with a pile of unjudged work. Guard: `bin/main-ops/autoland`, `bin/main-ops/judge-unjudged`.
- N6 Keep order while working: a card is done only when it is merged and its worktree and branch are gone. Guard: `bin/main-ops/wt-reap`, `bin/main-ops/prune-card-remote`.
- N7 The night is the window for work that disturbs: clean-ups, restarts and maintenance of machines. Production changes still need their approval. Guard: MISSING.
- N8 Time counts at night too: slow loops found are fixed or reported as `SPEEDUP:` lines. Guard: `htim speedup`.
- N9 A session that runs long shows signs of life and commits work in progress; MAIN hands over before its context is full, also at night. Guard: `bin/main-ops/progress-gate`, `bin/main-ops/handover-gate`.
- N10 Morning: one report of this night only: what landed (with commits), what failed (with output), what waits for the owner (with a recommended choice), what was decided alone, and what the night cost. Guard: `bin/main-ops/board`, `bin/main-ops/live-work`, else MISSING.
