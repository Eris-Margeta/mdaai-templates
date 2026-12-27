# Setup wizard (Windows)

**For the new owner.** Open a terminal in this folder, start Claude Code and
say: "Read setup/WIZARD-WINDOWS.md and set me up."

**For Claude. Everything below is your task.** First find out which of the two
ways applies, by running `wsl --status` in PowerShell. Tell the owner which way
you take and why, in one line.

## Way A: with WSL 2 (recommended)
The tools of this template are shell and Python programs for Linux. Inside
WSL 2 they run as they are.
1. If WSL is missing, show the owner the one command (`wsl --install`, admin
   PowerShell, restart) and wait.
2. The repository must live INSIDE the Linux file system (`~/...`), not under
   `/mnt/c`: file watching, permissions and speed are wrong there. If it was
   cloned on the Windows side, clone it again inside WSL.
3. Install git, Python 3.11+, Node.js 20+ and Claude Code inside WSL, start
   `claude` there, and follow setup/WIZARD.md from step 1.
4. Timers need systemd. Check `systemctl --user status`. If it does not
   answer, show the owner the two lines for `/etc/wsl.conf`
   (`[boot]` and `systemd=true`) and the command `wsl --shutdown`; then check
   again. Without systemd, say plainly: landing and clean-up run only when the
   main session starts them.
5. WSL stops when the last terminal closes; timers stop with it. Tell the
   owner. A Windows scheduled task that runs `wsl -e true` at logon keeps it
   up; offer it, do not install it unasked.

## Way B: without WSL (native Windows)
The tools do not run natively. Nothing here pretends they do. Your task is to
rebuild six of them for Windows, each to the contract below, and to prove each
with its tests before you wire it in. Build them as Python 3.11+ programs
(no shell scripts) under `win/` in this repository; use PowerShell only for
installation. Ask the owner the questions of setup/WIZARD.md steps 2 to 5
first and write `setup.toml`; read all paths from it, never write a path into
a program. One tool at a time: build, test, show the owner the test result,
then the next. A tool whose tests do not pass is reported as not built.

For each tool read the Linux original first; it is the reference for
behaviour and messages.

### B1. Guards (hooks). Reference: `.claude/settings.json`, `bin/gate/*`
Contract: Claude Code calls a hook command with one JSON object on standard
input (event name, tool name, tool input, working folder). Exit code 0 lets
the action pass; exit code 2 refuses it and the text on standard error is
shown to the session as the reason. A guard never changes files and answers
within two seconds. A guard that crashes must let the action pass and write
one line to `state/out/guard-errors.log`.
Rebuild first: the scope guard (a worker writes only inside the FILES of its
brief), the delete guard (no delete outside the scratch folder), the kill
guard (no kill by name or pattern), the slow-step guard (B3).
Tests each must pass: an allowed action passes with code 0; a forbidden one is
refused with code 2 and a reason that names the rule; malformed input passes
with code 0 and one log line; paths with spaces, with backslashes and with a
different drive letter are judged correctly; a path that leaves the scope
through `..` or a junction is refused.
Wire them in `.claude/settings.json` with `python` and
`%CLAUDE_PROJECT_DIR%`-relative paths.

### B2. Quiet output. Reference: `bin/q`
Contract: `q <label> -- <command>` runs the command, writes all output to
`state/out/<label>.<n>.log`, prints exactly one line (label, exit code, wall
time, log path, last line of output) and returns the command's exit code.
Tests: exit code is passed through; 10 MB of output prints one line; two runs
with one label get two log files; a command that does not exist returns a
non-zero code and one line.

### B3. Time keeping. Reference: the public tool holy-time-is-money
Contract: every step a session runs is appended to ONE log (`.htim/steps.tsv`:
start, wall seconds, exit code, foreground or background, command name).
A step known as slow (its median in the log is above 60 seconds, or its
command is a build, test suite, clone or deploy) is refused in the foreground
by a guard, with the message telling how to run it instead.
`wait-active --limit <duration> -- <command>` runs a slow step and keeps
waiting while the process is alive and making progress (CPU time or output
grows); it stops the step only when it was idle for the whole limit.
`speedup add "<text>"` records a slow loop; `speedup list` shows open ones.
Tests: a fast step is logged and passes; a known-slow step in the foreground
is refused; the same step under `wait-active` runs to the end; a step that
prints something every second outlives a limit shorter than its run time; a
step that hangs silently is stopped after the limit and reported as stopped,
not as failed.

### B4. Clean-up. Reference: `bin/main-ops/gc`, `state/rules/GC.tsv`, the
public tool holy-garbage-collection
Contract: one engine reads rules (category, folder pattern, minimum age, mode
`report` or `apply`). Default run is dry: it prints `WOULD <path> <size>
<rule>` and deletes nothing. `--apply` deletes only candidates of rules in
mode `apply`, and only after every keep check passed: not inside a git
worktree with uncommitted or unpushed work, not open by a running process,
not younger than the rule's age, not outside the work area of `setup.toml`.
A keep check that errors means KEEP. Every deletion is one line in a log.
Tests: dry run deletes nothing; a folder with uncommitted work is kept; a
folder with a file held open is kept; a path outside the work area is never a
candidate, also through a junction; `--apply` on a rule in mode `report`
deletes nothing; a failing keep check keeps the folder and reports ERROR.
Schedule it daily with Task Scheduler, user level.

### B5. Card start. Reference: `bin/main-ops/claude-worker.sh`,
`state/rules/CARD-CONTRACT.md`, `bin/main-ops/cutgate.py briefcheck`
Contract: `card-start <repository> <card id>` reads the brief
`state/workers/<id>.brief.md`, refuses it when the lint fails, creates the
branch `card/<id>` and its own git worktree under the work area, puts
`state/rules/METHOD-HEADER.md` in front of the brief, starts `claude -p` in
that worktree as a separate process that survives the main session, writes
its output to `state/out/<id>.log`, and records one line in
`state/cards/CLAIMS.tsv`. It refuses a second start of the same id and a card
whose FILES overlap a running card. `card-wait <id>` blocks until the worker
ended and prints its last line.
Tests: a good brief starts one worker in a new worktree; a brief without
FILES or without a result line is refused; a second start of the same id is
refused; two cards with one shared file: the second is refused; the worker
keeps running after the starting terminal closes; `card-wait` returns the
worker's last line and exit code.

### B6. Handover. Reference: `bin/main-handover.sh`, `bin/state-now.py`
Contract: `handover` builds the start prompt for the next main session from
state, not from memory: the rule core (`state/rules/STANDING.md`), the
running cards with their state, open questions to the owner, items due in the
next 48 hours, and the notes of the leaving session. Each "done" line in the
notes must name a file or command as evidence, or the handover is refused.
The prompt is written to `state/main/CORE.md` and stays under 40 KB.
Tests: the prompt holds every running card and no finished one; a note
"done" without evidence refuses the handover; the size limit holds with 200
finished cards in the ledger; building twice with no change gives the same
bytes.

### After B1 to B6
Run the first real card (setup/WIZARD.md step 9) with your Windows tools and
show the owner the landed commit. Then tell the owner exactly which parts of
the Linux setup they do not have: the judge and landing automation, the
watchdog, and every other tool under `bin/main-ops/` that you did not rebuild.
