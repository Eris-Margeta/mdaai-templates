# STRUCTURE: the folder tree of 0.2.0 and why

```text
CLAUDE.md            what the main session reads first
README.md            what this is, the start, where 0.2.0 stands
UPGRADE.md           for holders of 0.1.x
STRUCTURE.md         this file
VERSION  TEMPLATE-IDENTITY.json  LICENSE  NOTICE  CONTRIBUTING.md
setup.example.toml   every setting with its default; the wizard writes setup.toml from it
setup/               WIZARD.md (and the Windows one), the setup tool mdaai-setup,
                     timers.tsv, hooks.tsv (the guards that must be on),
                     KNOWN.md (what was tried on which system)
.claude/             settings.json wires the guards into every session; the time hook
bin/                 start prompt (state-now.py), handover, main loop, short output (q)
  gate/              the guards: scope, delete, kill, context size, slow steps, reuse, stop checks
  main-ops/          the working loop: card start, workers, local test runs, judge,
                     landing, background jobs, clean-up, board
  lib/               the helper that finds the two root folders
  shadow/            stand-ins in the main session's shell: refuse a kill by name, note each admin command
ops/                 what runs beside the sessions
  git-hooks/         hooks for every repository you name to the wizard
  newhost/           one recipe (add-machine) to add or remove a Proxmox or Debian machine
  slurm/             one queue for heavy commands on one or more machines (off until setup.toml has [queue])
  systemd/  keeper/  unit files for timers and for keeping the main session alive
  */tla/             models of the landing and shipping logic, with their check scripts
state/rules/         the rule core (STANDING.md), how work flows (FACTORY.md), the worker
                     method, the card contract, and the small lists and switches the tools read
state/packs/         subject rules, loaded only when a card touches the subject
state/fleet/         the registry: what runs on which machine
scripts/             format.sh: one formatter call for shell, Python, Rust and JavaScript
tests/               a test of the card test gate; most tests lie beside their tool in bin/
forms/               blank company, client, project, people and knowledge forms; the geodesy profile
```

Made on your machine by the wizard and the tools, never by an upgrade:

```text
setup.toml           everything about you: one file, ignored by git
ops/newhost/settings.toml  machine recipe settings, copied from settings.example.toml, ignored by git
private/             what you said and decided (chat, orders, notes); ignored by git
state/main/          the pinned main session, its start prompt, queue and logs
state/cards/         one brief per card and the ledger
state/workers/       what each worker did and reported
state/out/           results and logs of single cards; ignored by git
```

## Design decisions

1. **Programs, not promises.** 0.1 listed most guards as missing. Here a rule
   names the program that holds it, and that program is in the tree.
2. **Everything about you is in one file.** `setup.toml` and `private/` are
   ignored by git, and no tracked file is changed by the setup, except the last
   section of `state/rules/STANDING.md`, which is yours. So an upgrade is
   `git pull --no-rebase`: a merge that keeps your own commits.
3. **One fixed path.** The tools find their two roots at `/opt/mdaai/hq` and
   `/opt/mdaai/work`; the wizard links them to your folders. One link, in place
   of a setting in every tool.
4. **Guards run by themselves.** They are wired in `.claude/settings.json`
   with paths relative to this folder; a guard whose file is missing refuses
   and does not wave the step through.
5. **Work leaves the main session only as a card.** A card has its files, its
   test and its result line; a worker does it on its own branch; a judge
   reviews it before it lands.
6. **Rules stay small.** The core is one file, read at every start. Rules of
   one subject are packs, loaded when needed.
7. **Forms are separate from programs.** `forms/` describes a company and its
   work; nothing in `bin/` depends on it. You copy what you need to the root.
8. **The tree is built, not edited.** This repository is an export of a setup
   in daily use. Paths, machines and projects in it are neutral examples.
