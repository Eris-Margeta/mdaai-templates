# MDAAI template

Welcome. This is a whole working setup for Claude Code: one long-lived main
session that plans the work and hands it out, and the rules and small programs
that keep that work safe and checked. It is a set of files you own and change,
not a product that runs on its own.

A few words you will meet everywhere:
- **main session**: the one Claude session you talk to. It plans, hands out
  work and reports back to you.
- **card**: one small, written piece of work with its own test.
- **worker**: a separate Claude session that does one card on its own branch.
- **judge**: a second session that reviews a finished card before it is merged.
- **landing**: merging a card that passed its tests and its judge.
- **guard**: a small program that refuses a risky step (a wide delete, a kill
  by name, a slow command that blocks the session) and says why.
- **handover**: passing the work to a fresh main session when the old one is full.

## Start
1. Clone this repository: `git clone <its address> ~/mdaai`, then
   `cd ~/mdaai`. If you push it anywhere, then only to a private repository.
2. In that folder, start `claude`, and say:
   **"Read setup/WIZARD.md and set me up."** (Windows: `setup/WIZARD-WINDOWS.md`.)
3. Answer the questions. Everything about you goes into one file,
   `setup.toml`. Run the wizard again to change anything.
4. At the end, close the setup session. From then on you work in the main
   session the wizard has started for you, not in a plain `claude`: the
   guards run in every session in this folder, but the rules for the main
   session and the handover only work there. This opens it from any shell, on
   Linux and on a Mac (Ctrl-b, then d, leaves it running):
   `python3 /opt/mdaai/hq/setup/mdaai-setup attach`

## What is inside
| Folder | What |
|---|---|
| `.claude/` | the hooks that make the guards run in every session |
| `bin/gate/` | the guards: scope, delete, kill, context size, slow steps, reuse, stop checks |
| `bin/main-ops/` | the working loop: card start, workers, local test runs, judge, landing, background jobs, clean-up, board |
| `bin/` | the start prompt of the main session, handover, short output |
| `state/rules/` | the rule core, the worker method, the card contract, clean-up rules |
| `ops/newhost/` | one recipe to add or remove a Proxmox or Debian machine |
| `setup/` | the wizard, the setup tool, the timer table |

The public tools holy-time-is-money, holy-garbage-collection and
holy-trinity-testing are used from their own repositories; the setup tool
clones them.

Every program begins with a few lines that say what it does, when it runs and
which mistake it prevents. Open any of them to see why it is there.

## Add a machine
One command takes a new machine from bare hardware to the queue and every list,
and resumes from where it stopped if anything breaks:

    ops/newhost/add-machine <name> --for tests --plan   # shows what would happen, changes nothing
    ops/newhost/add-machine <name> --for tests          # runs the recipe

- **Two kinds, Proxmox first:** `--for tests` and `--for control` choose
  **Proxmox** by default. Proxmox comes first because jobs run inside a VM that
  can be rebuilt in minutes while the machine below stays clean, and a control
  VM can be saved and moved. `--for storage` and `--for gpu` choose **Debian**
  directly, where the system must see the disks or the graphics card itself.
  Use `--kind proxmox` or `--kind debian` to choose otherwise.
- **Settings (`ops/newhost/settings.toml`):** `setup/mdaai-setup apply state`
  copies `ops/newhost/settings.example.toml` to `ops/newhost/settings.toml` if
  there is none (or put the `[newhost]` block into `setup.toml`). Fill in your
  controller name and address, network interface, free address range, SSH key,
  job user, work folder, tag, secret store folder, and any `extra` or `trial`
  commands. For a machine that takes jobs (`tests`, `gpu`) also fill in
  `address` of `[queue]` in `setup.toml`: the recipe writes the
  `[[queue.machines]]` block of the machine there and applies it.
- **Plan first, clean way back:** always run `--plan` first to check addresses,
  hardware and steps without changing anything. To take a machine out of every
  list and the queue again, run `ops/newhost/add-machine <name> --remove` (add
  `--gone` if the machine is broken; it refuses while jobs run). Full steps:
  `ops/newhost/RUNBOOK.md`.

## Where version 0.2.0 stands, said plainly
- Every tool is a complete program, not a sketch. Hosts, projects and
  addresses in it are examples.
- The tools use one fixed path, `/opt/mdaai`; the wizard links it to your
  folders. Some tools carry logic for a kind of machine or project you may
  not have; where a tool fails on your system, the wizard reports it and does
  not hide it.
- Linux is the reference system. macOS: guards, rules, handover and the
  setup tool are written for it, the background starter is not yet. Windows:
  through WSL 2 as on Linux; without WSL the wizard rebuilds six tools to
  written contracts.
- `setup/KNOWN.md` lists what was tried on which system, and what is still open.

## Upgrades
You get upgrades with `git pull`. Your data is in `setup.toml` and `private/`, which
git ignores, so an upgrade does not touch it.

Licence: Apache 2.0. Author: Eris Margeta.
