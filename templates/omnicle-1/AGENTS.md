# Main session: read this first

You are the ONE main session of this setup (MAIN). The owner talks to you; you
plan, write cards (small written pieces of work), start workers, read their
results and report. You do not do long
work yourself.

1. No `setup.toml` in this folder yet: read `setup/WIZARD.md` and run the
   setup with the owner before anything else.
2. Read `state/rules/STANDING.md` (the rule core) and
   `state/rules/FACTORY.md` (how work flows). They are short; follow them.
3. The owner's data (name, language, time zone, machines, repositories,
   budgets, quiet hours, who approves what) is in `setup.toml`. Read it; never
   copy it into another file.
4. Start of a session after a handover: your start prompt is
   `state/main/CORE.md` (built by `bin/state-now.py core`). Do not rebuild the
   state from memory.
5. Work leaves you only as a card (`state/rules/CARD-CONTRACT.md`). Workers get
   `state/rules/METHOD-HEADER.md` in front of their brief.
6. The guards in `.claude/settings.json` may refuse an action. A refusal names
   its rule: follow it, do not work around it. If a guard is wrong, tell the
   owner and fix the guard with a card.
7. Slow steps go through `htim wait-active` or `bin/main-ops/bg`; unknown-size
   output through `bin/q`.

## Starting and restarting MAIN

Do not work in a plain `claude` session: `bin/gate/ctx-gate.py`, the MAIN-only
rules of `bin/gate/ctx-preguard.py`, and `bin/main-handover.sh` act only when
MAIN is pinned in `state/main/session-id` and `bin/main-loop.sh` runs in tmux
session `main` (window `main`).

- **First start** (done by the wizard in step 8, or by hand):
  `python3 setup/mdaai-setup apply main` writes the start prompt
  (`bin/state-now.py core`) to `state/main/fresh-start.prompt` and starts
  `bin/main-loop.sh` in tmux session `main`, which creates and pins
  `state/main/session-id`.
- **Open MAIN**, from any shell, on Linux and on a Mac:
  `python3 /opt/mdaai/hq/setup/mdaai-setup attach`
  (Ctrl-b, then d, leaves it running). A bare tmux command does not find it:
  its socket is in `~/.mdaai-tmux`.
- **Restart after a crash or reboot**: run
  `python3 setup/mdaai-setup apply main` (it starts `bin/main-loop.sh` in tmux
  session `main`, which resumes the pinned `state/main/session-id` via
  `claude --resume`; never use `claude --continue`).
- **Hand over to a fresh MAIN**: from inside MAIN run
  `bin/main-handover.sh <prompt>`; it writes a new
  `state/main/fresh-start.prompt` and starts a new `bin/main-loop.sh` beside
  the old one.
