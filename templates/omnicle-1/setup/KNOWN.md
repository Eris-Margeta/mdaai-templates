# What was tried where (version 0.2.0)

"Closed box" = a Linux sandbox with its own file system, no network, no
systemd, no Claude Code; the exported files lay at `/opt/mdaai/hq`. "Clean
Linux machine" = a fresh Linux container with systemd and an ordinary user,
where only these texts were followed. "Stand-in" = a small script in place of
`claude` that only answers the start.

| Part | Closed box (Linux) | Clean Linux machine | macOS | Windows |
|---|---|---|---|---|
| Every program in `bin/`, `setup/`, `ops/git-hooks/` (141) | started once: none stops on a missing module; most were only asked for `--help` | not tried | not tried | WSL: not tried; native: do not run |
| Guards: context limit, reading, slow step, landing, worker without a brief, forced push, private data to a public repository, commit author | one forbidden call each, all refused; allowed calls pass (context limit and MAIN-only rules fire only for the pinned `state/main/session-id`, tested after `setup/mdaai-setup apply main`; git hooks are installed by `setup/mdaai-setup apply hooks` via `core.hooksPath` for this folder and each `[[repositories]]` entry, keeping any existing `core.hooksPath`, and tested with a new owner's git identity and a real forced push against a scratch remote) | not tried | not tried | - |
| A guard whose helper or own file is missing | refuses and names the file | not tried | not tried | - |
| All other hooks in `.claude/settings.json` | run once with a harmless call only | not tried | not tried | - |
| One card in a small test repository: own folder, commit, review file, landed, folder removed | done; the review file was written by hand, no worker and no judge ran | not tried | not tried | - |
| Start prompt (`bin/state-now.py core`) | built | not tried | not tried | - |
| Handover from a full session to a fresh one | not tried | not tried | not tried | - |
| Workers, judge, `autoland` with a real card | not tried | not tried | not tried | - |
| `setup/mdaai-setup`: every step, `attach`, `verify` | tried | tried, `verify` all OK (stand-in); `attach` from a login shell, a bare shell, inside another tmux, after a reboot | not tried | - |
| Start of MAIN with the real Claude Code | not tried | only up to its first screen, not signed in; after an exit there it is started again | not tried | - |
| Background jobs (`apply timers`) | dry run only | six of seven ran by themselves and ended without a fault; the nightly clean-up only by hand, as a dry run | written, never run | - |
| Unit files (`apply units`) | not served: they need systemd | written and checked by systemd-analyze, not started by a new owner yet | written, never run | - |
| The queue (`apply queue`, `ops/slurm/slurm-setup install`, one job with `slurm-run`) | not served: it needs systemd | tried with one machine that is controller and worker; several machines only in our own setup | not served | - |
| The wizard from the clone to the running MAIN (steps 1 to 8, 10) | not tried | done command by command with the stand-in, not by Claude reading the wizard | not tried | not tried |
| Step 9, the first landed card with a worker and a judge | not tried | not tried | not tried | not tried |

The tests in `bin/` (`test-*.sh`, `test_*.py`) all run before every release, each in a sandbox that looks like a new
user's machine: an empty home folder, `setup/mdaai-setup apply paths` and `apply state` done, no network, no account, no
systemd session. A release with a red test is not published. A test, or one case of it, that needs more than that prints
`SKIP` and what is missing; a test that is skipped as a whole ends with exit code 77. To run one yourself, after the setup:
`cd /opt/mdaai/hq && bash bin/main-ops/test-cutgate.sh`. To have the skipped ones run too, install `shellcheck`, `pnpm`, `typescript`, Rust
and Node 22.18 or newer, build `htim` (`setup/mdaai-setup apply tools`) and be signed in with a systemd user session.
Skipped in every case: what tests the second model lane, whose programs are not in this version.

Known gaps:
- `htim` (time keeping command) works only after its repository is cloned and
  built (`mdaai-setup apply tools` does both); until then it ends with exit code 127 and
  says so, and `enforce-doctor` is red. The time guard itself does not need it.
  It refuses kinds of commands it knows as slow (tests, builds, clones) and
  what it has measured as slow; a first long `sleep` is not refused.
- `lessons-for` and `hhs` need a matching engine that is not in this version. They
  say that the lookup failed; a worker's prompt then carries no lessons.
- `ci-local-card` needs a background service that is not in this version.
- `bin/main-ops/bg` needs systemd (no macOS version yet).
- `bin/main-ops/gc --machine hosts` and some other tools carry a fixed list of
  machines. Clean-up, queue and screenshot steps for a second build Mac or for
  website projects name tools that are not here; they report the
  missing tool or stay unused.
- `bin/card-lint` is for an older card format.
- Many tools write their times in the time zone of TZ (setup.toml, default UTC), not in
  the one of `setup.toml`.
- Not every tool has its test in this version.
- `state/rules/MACHINES.md` gives `host-main` a budget of 8 threads. Set it to what `nproc` says on your machine.
