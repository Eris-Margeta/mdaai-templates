# pack machines-cleanup
pull when: more than one machine, disk or memory pressure, cleaning, backups, idle seats, moving folders or services

Your machines are in `setup.toml` `[machines]` and in `state/fleet/`. Guard at the end of each line; MISSING = no program holds it yet.

- K1 Every machine, port, service, folder and repository is in the fleet list; a change is written there in the same step. Guard: `state/fleet/`, else MISSING.
- K2 Look into the fleet list before you say a thing is missing, and send work to the machine that has what it needs (a graphics card, a build system). Guard: `bin/main-ops/place-run`.
- K3 The machine MAIN runs on coordinates; heavy and throwaway work goes to the others when there are others. Guard: `bin/main-ops/place-run`, `bin/main-ops/heavy-lock`.
- K4 All projects live under one work root; after a move every tool that names the old place is checked. Guard: `setup/mdaai-setup check`.
- K5 Each one removes what they made: scratch, test folders, branches, worktrees. Guard: `bin/main-ops/scratch-reap`, `bin/main-ops/wt-reap`.
- K6 A cleaner runs every day on every machine, dry by default, and removes only what a rule proves to be left over. Guard: `bin/main-ops/gc`, `state/rules/GC.tsv`, `setup/timers.tsv`.
- K7 Nothing is forgotten on another machine: remote scratch and remote branches are listed and cleaned like local ones. Guard: `bin/main-ops/remote-leftovers`, `bin/main-ops/git-prune-remote`.
- K8 Caches stay warm while the work goes on; unused builds are cleaned at the end of the period. Guard: `bin/main-ops/artifact-sweep`.
- K9 Storage is watched before it is full; act at a set level, not at zero. Guard: `bin/main-ops/gc`, else MISSING.
- K10 Local snapshots of a machine may be removed by the cleaner; the place the backups go to is never touched by it. Guard: `state/rules/GC.tsv`, else MISSING.
- K11 Backups go to a private remote place and are compared with it every day. Guard: `setup/timers.tsv`, else MISSING.
- K12 A seat or machine without work is used unless a written reason says why not; an idle alarm rings only when work was expected. Guard: `bin/main-ops/idle-demand`.
- K13 Runners for CI: one is always kept ready, more come from spare memory, idle ones go. Jobs do not wait while runners stand idle. Guard: `bin/main-ops/ci-queue`, else MISSING.
- K14 Commands that need admin rights inside a container go through one wrapper that logs them. Guard: MISSING.
- K15 Tests that need real hardware run on machines you own. Guard: MISSING.
- K16 Browser automation uses the one browser profile set aside for it. Guard: MISSING.
