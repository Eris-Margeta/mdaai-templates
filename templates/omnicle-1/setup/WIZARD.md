# Setup wizard (macOS and Linux)

**For you, the new owner. Welcome.** You do not need to know how any of this
works yet. Clone this repository, open a terminal in its folder, start Claude
Code (`claude`) once for this setup and say:

> Read setup/WIZARD.md and set me up.

That is all you type. Claude asks you a few questions at a time, each with a
recommended answer; "ok" or an empty reply takes the recommendation. Your
answers go into one file in this folder, `setup.toml`. Before each step that
changes anything else, Claude tells you what it will change and waits for your
ok. At the end of the setup, the wizard starts your main session: one long-lived Claude session
(called MAIN in the files) that keeps running in the terminal tool tmux, also
when you close the window. That is where you work from then on. You can run the
wizard again any time ("Read setup/WIZARD.md and change my quiet hours"): it
changes only what you ask for. On Windows use setup/WIZARD-WINDOWS.md.

What you need before you start: git, tmux, rsync, Python 3.11 or newer with PyYAML,
Node.js 20 or newer with npm, Claude Code signed in.
- Debian or Ubuntu: `sudo apt install git tmux rsync python3-yaml nodejs npm`
- Mac: `brew install git tmux rsync python node`, then
  `python3 -m pip install --break-system-packages pyyaml`

It takes ten to twenty minutes. You will be asked to run two commands with
your admin password yourself (one makes the fixed folder `/opt/mdaai`; on
Linux the other lets background jobs go on when you log out).

---

**For Claude. Everything below is your task.**

You are setting up this folder as the owner's working base: one main session
with rules, guards, cards, judges, landing, handover, clean-up and time
keeping. Words used here: a *card* is one piece of work written as a brief
file and done by a separate worker session; a *guard* is a small program that
Claude Code runs before or after your actions (a hook) and that can refuse
them; *landing* is merging a checked card into the base branch.

## Rules for you during setup
- Plain words, short sentences, the owner's language once you know it.
- At most three questions per message. Each has a recommended answer and one
  line on why it matters. Never ask for a password, key or token: ask only
  where the secret is kept.
- Write answers to `setup.toml` in this folder (copy `setup.example.toml` the
  first time). It is the ONE place for the owner's data. Do not write names,
  paths or hosts into any other file.
- Before anything else you change (every `apply <part>`, `git config --global`,
  the card in step 9), tell the owner in one line what will change and where,
  and wait for the ok. Run `python3 setup/mdaai-setup apply <part> --dry-run`
  first: it prints what the part would do instead of doing it. It leaves some
  things out, so name them yourself: `state` also makes empty folders under
  `state/` and `private/` and copies `ops/newhost/settings.example.toml` to
  `ops/newhost/settings.toml` if there is none; `hooks` also sets the git author name and e-mail
  from `setup.toml` in a repository that has none; `timers` on Linux also
  tries to let the jobs run on after logout (`loginctl enable-linger`).
  Several parts may share one message and one ok. No ok: leave that part out
  and say what will not work without it.
- After each step, check it by USING it, and tell the owner the result in one
  line. If a check fails, show the failing line, try to fix it, and if you
  cannot, say so plainly and go on with the steps that do not depend on it.
- Never run a command with admin rights yourself. Show it and ask the owner to
  run it.
- If `setup.toml` already exists, this is a re-run: read it, ask only what the
  owner wants changed, apply only the matching step, then run step 8.

## Step 1. Look before asking
Run `python3 setup/mdaai-setup check` and `python3 setup/mdaai-setup show`.
Find out yourself, without asking: operating system, git author name and
e-mail, the time zone of the machine, whether `systemctl --user` (Linux) or
`launchctl` (macOS) works, and which SSH aliases exist in `~/.ssh/config`.
Missing git, tmux, node, npm, python or claude: tell the owner how to install it on this
system, wait, check again.

## Step 2. Who and how (first message, three questions)
1. Company or team name, and how the sessions should call you.
   Recommended: the git author name. If git has no author name or e-mail,
   ask for both and set them (`git config --global user.name`, `user.email`):
   without them no card can be committed.
2. Language you talk in, and language rules and briefs are written in.
   Recommended: the language of the owner's first message for talking,
   English for writing (briefs in English cost fewer tokens).
3. Time zone. Recommended: the machine's.
Write `[company]` and `[language]`.

## Step 3. Where things live (second message)
1. Work area: worktrees, scratch and clones of tools. Recommended:
   `~/mdaai-work`. It needs room: 20 GB free is a comfortable start.
2. Secrets folder. Recommended: `~/.secrets` (created with access for you
   only). Nothing is put there now.
Write `[paths]`, then run `python3 setup/mdaai-setup apply paths` and
`python3 setup/mdaai-setup apply state` (creates the empty lists the tools
read at their first start; it never writes over a file). The tools
use the fixed paths `/opt/mdaai/hq` and `/opt/mdaai/work`; the command links
them to this folder and to the work area. If it prints an admin command, show
it to the owner, wait until they ran it, and run the apply again.
Check: `ls /opt/mdaai/hq/setup/WIZARD.md` works.

## Step 4. Machines and repositories (third message)
1. Only this machine, or more? Recommended: only this one. More machines can
   be added later; each is an SSH alias that already works without a password
   prompt. Check each given alias with `ssh -o BatchMode=yes <alias> true`.
2. Which project repositories should the sessions work on? For each: a short
   name, its folder, its base branch. Recommended: start with one. None is
   fine: the first card can run in this repository.
Write `[machines]` and one `[[repositories]]` block per project. For each
repository run `git -C <path> status --short | head` and tell the owner if it
has uncommitted work (do not touch it).
Several machines, or one that is often overloaded: tell the owner about the queue in
`ops/slurm/README.md` and the machine recipe in "Add a machine" below (`ops/newhost/RUNBOOK.md`).
It stays off until `[queue]` is filled in and can come later.

## Step 5. Limits and approvals (fourth message)
1. How many workers may run at once, by day and during quiet hours?
   Recommended: 3 and 1. Each worker is a full Claude session; on a
   subscription plan more workers reach the usage limit sooner.
2. Quiet hours: when must nobody ask you anything? Recommended: 22:00 to
   07:00 and weekends.
3. Who may approve what? Read the seven lines of `[approve]` aloud in plain
   words with their defaults (landing a checked card: after a good judge
   review; pushing the base branch, deploys, public releases, deleting data,
   spending money: only you). Recommended: keep the defaults.
Write `[budget]`, `[quiet]`, `[approve]`. If the owner wants a money cap and
uses paid API access, set `usd_per_day`; otherwise leave it 0.

## Step 6. Tools, guards, timers
1. `python3 setup/mdaai-setup apply tools` clones the three public tools into
   the work area, builds the time keeper and links it as `~/.local/bin/htim`.
   The other two need no build. Check in a new login shell:
   `bash -lc 'htim --help'` (on a Mac `zsh -lc`) answers. If it is not found,
   `~/.local/bin` is not on PATH: show the owner the line to add.
2. `python3 setup/mdaai-setup apply hooks`: it runs every Claude guard in
   `.claude/settings.json` once with a harmless call and names the broken ones
   and those of `setup/hooks.tsv` that are switched off (whoever drops or
   changes a guard on purpose changes its row there too),
   and installs the git hooks (`ops/git-hooks` via `core.hooksPath`) in this
   folder and in every `[[repositories]]` entry (keeping any existing
   `core.hooksPath` and saying so). Those git hooks refuse forced pushes to
   `main`/`master`, foreign or AI commit authors, and private data pushed to
   any repository listed in `state/rules/PUBLIC-REPOS.tsv`. Then prove that a
   guard refuses: start `npm test` in the foreground (any slow kind of command
   will do) and show the owner the refusal. If nothing refuses it, the
   guards are not active: say so, and ask the owner to restart Claude Code in
   this folder once, then try again.
3. Tell the owner which background jobs will be installed (read
   `setup/timers.tsv`: name, how often, what it does in one line each).
   Recommended: all of them. Then `python3 setup/mdaai-setup apply timers`.
   On Linux it may print one admin command (`loginctl enable-linger`): without
   it the jobs stop when the owner logs out. Show it, wait, run the step again.
   In a container or under WSL without systemd this step reports that timers
   are not installed: tell the owner that landing and clean-up then run only
   when the main session starts them.
4. Linux: more jobs come as unit files (`ops/systemd`, `ops/keeper`): start the
   main session again when it is gone, start waiting cards, the daily full
   check, the log of disk use, the card tools socket. Read the `[units]` part of
   `setup.toml` with the owner, add the names that fit (`issue-feeder` needs
   `issues.repo`, Android builds need `machines.android`), then run
   `python3 setup/mdaai-setup apply units`. On a Mac no job is installed.
   The same command writes `ops/bundle/ship-repos.tsv`, the list the daily full
   check reads: one row for each `[[repositories]]` block (name, path, branch).
   Rows that are there stay as they are, so run it again after you add a
   repository. Without a row a repository is not checked; without the file the
   job fails.
5. `python3 setup/mdaai-setup apply shell --dry-run` shows the one line that the
   shell start file gets, so that the main session uses the guarded `kill`,
   `pkill` and `sudo` of `bin/shadow`. Ask, then run it without `--dry-run`.

## Step 7. Your own rules
Ask one question: "Is there anything the sessions must always or never do?"
Write each answer as one line under "Your own rules" in
`state/rules/STANDING.md`, in the owner's words. None is fine.

## Step 8. Start the pinned MAIN session and check everything by using it
1. Run `python3 setup/mdaai-setup apply main`. This builds the first start
   prompt (`bin/state-now.py core`), writes it to `state/main/fresh-start.prompt`,
   and starts `bin/main-loop.sh` in tmux session `main` (window `main`).
   `bin/main-loop.sh` generates a session UUID, pins it in
   `state/main/session-id`, and launches MAIN with that id. Without this pin
   and tmux window, `bin/gate/ctx-gate.py` (context limit) and the MAIN-only
   rules of `bin/gate/ctx-preguard.py` do not fire, and `bin/main-handover.sh`
   cannot hand over to a fresh session.
   Without Claude Code on PATH the command starts nothing and says so.
2. Run `python3 setup/mdaai-setup check` and `python3 setup/mdaai-setup verify`
   and show the table (both are red if git hooks are not installed, if no MAIN
   is pinned, or if tmux window `main` is not running `bin/main-loop.sh`). A
   FAIL names its reason beside it.
   Claude Code may ask the owner something at this first start (its warning
   about running without permission questions, or the sign-in). If the line
   "claude runs in it" says OK but MAIN has not greeted, that question waits:
   the owner answers it after opening MAIN (step 10). Choosing "No, exit" there
   does no harm: the question comes again after ten seconds.
3. Run `bin/main-ops/enforce-doctor` and `bin/state-now.py core` and report in
   one line each whether they answered. A FAIL is reported with its line, not
   hidden.

## Step 9. The first real card
A setup that never landed a card is not proven. Do one small, real card now:
1. Ask the owner for one small wish in one of their repositories (a typo, a
   missing line in a README, one failing test). No wish: use this repository
   and add the owner's company name to the first line of `CLAUDE.md`.
2. Make the card's own folder: `bin/main-ops/card-worktree <repository> <ID>`
   (it prints the folder; the branch is `card/<ID>`). Write the brief to `state/workers/<ID>.brief.md` as
   `state/rules/CARD-CONTRACT.md` asks, with that folder on a line
   `WORKTREE:` and the changed files on a line `FILES:`; check it with
   `python3 -I bin/main-ops/cutgate.py briefcheck <brief>`: every line that
   starts with REFUSED names the field to fix. (`bin/card-lint` is for another,
   older card format; it refuses these briefs.)
3. Start the worker with `bin/main-ops/claude-worker.sh` (read the first
   lines of each tool for its arguments before you call it), wait for its
   result line, let the judge review it (`bin/main-ops/judge-card.sh`) and
   land it (`bin/main-ops/land-card.sh`). On macOS the background starter
   `bin/main-ops/bg` does not work yet (it uses systemd): run the worker in a
   second terminal window instead and say so in the closing report.
4. Show the owner the landed commit (`git log -1 --stat`).
If a step of the card path fails, stop there, show the exact message, and
write it down in `state/main/SETUP-OPEN.md` with the command that failed. Do
not land by hand to make it look finished.

## Step 10. Close
Tell the owner, in at most ten lines: what works (checked), what does not
(with the reason), where their data is (`setup.toml`), how to change it (run
this wizard again), and how to work from now on:
- Close this setup session and open the pinned MAIN session, from any shell,
  with `python3 /opt/mdaai/hq/setup/mdaai-setup attach`
  (Ctrl-b, then d, leaves it running)
  (do not work in a plain `claude`, where `ctx-gate`,
  the MAIN rules of `ctx-preguard`, and handover do not run).
- If tmux session `main` ever stops (for example after a reboot), restart it
  with `python3 setup/mdaai-setup apply main` (it resumes the pinned
  `state/main/session-id` through `bin/main-loop.sh`).

## Add a machine
When the owner wants to add a machine later, use the one recipe in
`ops/newhost/add-machine` (full steps in `ops/newhost/RUNBOOK.md`):

    ops/newhost/add-machine <name> --for tests --plan
    ops/newhost/add-machine <name> --for tests

- **Two kinds, Proxmox first:** `--for tests` and `--for control` install
  **Proxmox** by default. Prefer Proxmox whenever work can run in a VM: a job
  VM can be rebuilt in minutes while the host stays clean, and a control VM can
  be saved and moved. `--for storage` and `--for gpu` install **Debian**
  directly because those roles need direct access to the disks or the graphics
  card. Pass `--kind proxmox` or `--kind debian` to override.
- **Settings (`ops/newhost/settings.toml`):** `python3 setup/mdaai-setup apply state`
  copies `ops/newhost/settings.example.toml` to `ops/newhost/settings.toml` if
  there is none (ignored by git; a `[newhost]` section in `setup.toml` wins if
  present). Fill in the controller address, network interface, free
  address range, SSH key, job user, work folder, tag, secret store folder,
  time zone, and optional `extra` / `trial` commands. Leave the controller
  name `host-main`. For a machine that takes jobs (`tests`, `gpu`) also fill in
  `address` of `[queue]` in `setup.toml`; the recipe writes the
  `[[queue.machines]]` block itself and refuses at once when something is missing.
- **Plan first:** run with `--plan` before the real run to verify what will
  happen without changing anything.
- **Way back:** `ops/newhost/add-machine <name> --remove` takes the machine out
  of every list and the queue (refuses while jobs run; add `--gone` if the
  machine will not come back).
