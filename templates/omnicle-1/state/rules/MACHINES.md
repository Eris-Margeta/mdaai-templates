# Machines and their limits

This file is the one place for the limits of every machine. `bin/main-ops/place-run`, `fair-yield`, `remote-leftovers`,
`gc` and `ci-local` read the lines below at every start; a line that begins with one of the words in capitals is a rule,
everything else is text. The names are those of `setup.toml` `[machines]`.

## How work is placed
1. One door: a heavy command (tests, builds, type checks) runs as `bin/main-ops/place-run -- <cmd>`. It measures load, disk
   wait and memory and picks a machine with room. `place-run --local -- <cmd>` stays on this machine and waits for room.
2. Above the limits of `host-main` no new worker and no new worktree starts; the running ones go first.
3. Each heavy job takes its threads out of the budget of its machine and gives them back at its end.
4. A copy of a card on another machine carries a label (`.place`). `bin/main-ops/remote-leftovers` lists copies nobody uses.

## Limits
A job starts only below these numbers. `mem_gb` and `disk_gb` are what must stay free.
LIMIT host-main load_pct 150
LIMIT host-main io_psi 50
LIMIT host-main mem_gb 4
LIMIT host-main cpu_psi 20
LIMIT remote load_pct 85
LIMIT remote mem_gb 8
LIMIT remote disk_gb 12

## Threads
`THREADS <machine> <n>`: the budget; set it to what `nproc` says there. `CLASS-THREADS <kind of job> <n>`: what one job takes.
THREADS host-main 8
CLASS-THREADS cargo 8
CLASS-THREADS web 4
CLASS-THREADS browser 4
CLASS-THREADS default 4

## More machines
One line for each machine that may take work, with the folder there. Without such a line everything runs on `host-main`.
Example (take the two spaces away):

  HOST host-b /opt/mdaai/work/eph
  THREADS host-b 16

`ONLY <machine> | <part or job> | <reason>`: this part never runs elsewhere. `PARK <job> <date> <reason>`: left out until that
date. `SPEED <machine> <x>`: how fast a part runs there, 1.0 = normal. `KNOWN <machine> <folder> <names>`: folders that may stay.

## Cache folders
`CACHE <machine> <folder> rule=<rule> max=<GB> full=<GB> free=<GB>`: what a cache folder may take. max: the limit. free: with less
than this free on its disk, the limit is `full`. rule=ci-cache: the test cache of `ci-local`, which it trims by itself, never the
parts a run is using. rule=look: measured only.
CACHE host-main /opt/mdaai/data/ci-local/_cache rule=ci-cache max=30 full=15 free=20
