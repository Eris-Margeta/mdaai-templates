# THE FACTORY: how work flows

```
1 MODELS    MAIN and judges run the strong model; workers run the lowest model that fits; cutters never below the strong model. A stronger or paid-extra model only when the owner orders it for that task.
2 TRIGGER   Planning a batch and cutting cards happen when the owner asks for them, never by themselves. Otherwise MAIN works on cut cards or on what the owner gives it in the session.
3 TWO STEPS Planning (what, order, parallel or not) and cutting (one brief per card) are separate steps with separate outputs: a launch table, then the briefs.
4 MODE      Two modes (state/rules/MODES.json, bin/mode): many parallel workers when a deadline rules; one well-cut queue with few workers when cost rules.
5 CARD      One brief = goal, FILES, test, acceptance, result line. Files of running cards are disjoint.
6 CHECKS    own test -> local CI -> independent judge -> landing. One landing path. Nothing by hand.
7 HANDOVER  A session that fills up hands over through the generated start prompt; live work, open questions and due items travel in it, old lists do not.
8 CLEAN-UP  Every scratch folder, worktree and cache has an owner and a rule in state/rules/GC.tsv; the cleaner runs on a timer, dry by default.
9 TIME      Every step is timed; slow foreground steps are refused by a hook; slow loops become SPEEDUP entries and are fixed.
10 GUARDS   Each rule that code can check names its guard. A rule without a guard is marked MISSING until one exists.
```

The guards are the hooks in `.claude/settings.json` (all under `bin/gate/`) and
the gates the tools call (`bin/main-ops/cardgate.py`, `cutgate.py`,
`handover-gate`, `land-guard`, `progress-gate`). `bin/main-ops/enforce-doctor`
checks that they are wired and answers.
