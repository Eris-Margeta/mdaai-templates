# pack models-budgets
pull when: choosing a model or effort, a usage limit, spending, a paid interface, sandboxes for cheaper models

Which model does what is in `setup.toml` `[models]`; limits are in `[budget]`. Guard at the end; MISSING = no program holds it yet.

- B1 Choose the cheapest model and the lowest effort that can do the task; write the reason when you go higher. Guard: `bin/main-ops/judge_tier.py`, `state/rules/JUDGE-TIERS.tsv`.
- B2 The most expensive model runs only when the owner asked for it for that task, with a grant line for the card and a count. Guard: `bin/main-ops/fablegate.py`.
- B3 Scripts and loops never call the most expensive model directly; they go through the worker launcher, which checks the grant. Guard: `bin/main-ops/claude-worker.sh`, `bin/main-ops/fablegate.py`.
- B4 Planning and cutting need a model that can plan; that floor is held by code. Guard: `bin/main-ops/cutgate.py`, `bin/main-ops/judge_tier.py`.
- B5 Use the quota your plan includes before anything that is billed per call; a paid interface needs the owner's yes. Guard: `setup.toml` `[approve]`, else MISSING.
- B6 Use the quota you have: when a usage limit ends, the stopped work starts again from its kept worktrees. Guard: `bin/main-ops/watchdog`, else MISSING.
- B7 When quota is short, keep it for urgent work and send new work to a cheaper lane. Guard: `bin/main-ops/ladder`, else MISSING.
- B8 Models are tried in a fixed order; one that is not available is reported, never replaced in silence. Guard: `bin/main-ops/ladder`.
- B9 New sessions start on the newest model of their class; keep the command line tool current so the model names resolve. Guard: MISSING.
- B10 A cheaper or free model works in a sandbox without secrets and only on code that may be public; nothing of it lands without review. Guard: `bin/main-ops/judge-card.sh`, else MISSING.
- B11 The judge of code and of security is the strongest model you allow for judging, and never the model that did the work in the same context. Guard: `state/rules/JUDGE-TIERS.tsv`, `bin/main-ops/judge-brief`.
- B12 Every budget has a stated end: an amount, a count or a time. Guard: `setup.toml` `[budget]`, else MISSING.
- B13 Automatic agent runs do real work from the queue, not exercises. Guard: `bin/main-ops/idle-demand`.
- B14 No automatic process starts paid work on a timer unless the owner set that timer in `[timers]`. Guard: `setup/timers.tsv`, `bin/main-ops/cut-trigger`.
- B15 Under a deadline the limits may be raised by the owner for a stated time; the rule against losing work is never raised. Guard: `bin/mode`, `state/rules/MODES.json`.
