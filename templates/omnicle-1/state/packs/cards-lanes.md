# pack cards-lanes
pull when: a card is cut, started, judged or landed; worktrees; CI for cards; the number of workers at once

Guard at the end of each line; MISSING = no program holds it yet.

## Cutting
- C1 Planning what to do and cutting the cards are two steps. First the list of cards with their files, then the briefs. Guard: `bin/main-ops/cut-trigger`, else MISSING.
- C2 Before a brief is written: is the gap still open at the tip of the base branch, and does another card or issue cover it already? Guard: `bin/main-ops/dupcheck-gate`, `bin/main-ops/launchdup.py`.
- C3 FILES holds plain path patterns that match real files; folders a card may create are listed apart. Guard: `bin/main-ops/files_spec.py`, `bin/card-lint`.
- C4 The TEST line is a command that was run once by the cutter. The ACCEPT line can be checked by somebody who did not do the work. Guard: `bin/main-ops/cutgate.py briefcheck`.
- C5 A card is small enough for one sitting of one worker. A card that stopped at its limit keeps its committed work; the rest is cut again as a smaller card. Guard: MISSING.
- C6 Cards are written by a model strong enough to plan; the duplicate check and the brief check are code, not a sentence in the prompt. Guard: `bin/main-ops/cutgate.py`, `bin/main-ops/judge_tier.py`.
- C7 Each worker gets only the lessons and subject rules that fit its card, not the whole rule book. Guard: `bin/main-ops/lessons-for`, `bin/main-ops/lessons-block`.
- C8 An open issue in the tracker becomes a waiting card unless it carries a label that holds it. Guard: `bin/main-ops/issue-file`, `bin/main-ops/issue-close-landed`, else MISSING.
- C9 A brief that was started is never overwritten; a change is a new card with a new id. Guard: `bin/gate/brief-reuse-guard.py`.

## Worktrees
- C10 Every worktree belongs to a living card. There is a limit on how many exist; an idle one is removed at once. Guard: `bin/main-ops/wt-inventory`, `bin/main-ops/wt-reap`, `bin/main-ops/wtcap_lib.py`.
- C11 Cards of one group that touch different files may share one worktree; each commits only its own paths. Guard: `bin/gate/shared-wt-guard.py`, `bin/main-ops/shared-commit`.
- C12 A project nobody works on keeps one checkout. Before new feature cards start, the open worktrees are landed or cleaned. Guard: `bin/main-ops/wt-clean.sh`, `bin/main-ops/wt-inventory`.
- C13 A handover lists every worktree with its merge state; a row nobody can explain blocks the handover. Guard: `bin/main-ops/wt-inventory`, `bin/main-ops/handover-doctor`.
- C14 A dropped branch is archived on the remote before it is deleted here. Guard: `bin/main-ops/prune-card-remote`, `bin/main-ops/git-prune-remote`.

## Running
- C15 One limit counts all sessions; a share of it is kept for helpers and checkers so that a check can always start. Guard: `setup.toml` `[budget]`, else MISSING.
- C16 The limit follows the rate limits of your plan and the time one person needs to read results, not the number of cores. Guard: MISSING.
- C17 MAIN can see every worker: what runs, what finished without landing, what comes next. Guard: `bin/main-ops/live-work`, `bin/main-ops/cards-running`, `bin/main-ops/board`.
- C18 A long run shows signs of life and commits work in progress; long silence raises an alarm, longer silence stops the run with its work saved. Guard: `bin/main-ops/progress-gate`, `bin/main-ops/worker-stop`.
- C19 Heavy jobs (browser suites, emulators, full CI) pass one lock for the whole machine. Guard: `bin/main-ops/heavy-lock`.
- C20 A worker never starts the full CI itself; it reports done and the landing path runs it. Guard: `bin/gate/worker-ci-guard.py`.

## CI and landing
- C21 One CI for a batch of cards joined in one branch; a card has its own CI only when it lands alone. Guard: `bin/main-ops/autoland_batch.py`, `bin/main-ops/land-group`.
- C22 CI runs in throwaway places with limited caches and never puts the machine of MAIN at risk. Guard: `bin/main-ops/ci-local`, `bin/main-ops/place-run`.
- C23 Order: quick checks before slow builds, small tests before large ones, end-to-end last; a failed quick check stops the slow ones. Guard: `bin/main-ops/ci-local`.
- C24 A workflow file and its entry in the CI list land together. Guard: `bin/main-ops/ci-repo`, else MISSING.
- C25 Finished work is judged and landed by the machine without a step by hand; it does not wait for the owner unless `[approve]` says so. Guard: `bin/main-ops/autoland`, `bin/main-ops/judge-loop.sh`.
- C26 After landing: push forward only, on a timer or at once, never by force; close the issue with the commit. Guard: `bin/main-ops/ship`, `bin/main-ops/issue-close-landed`.
- C27 A landing reserves memory and disk first, so it does not fail from load. Guard: `bin/main-ops/lander`, `bin/main-ops/lockhog`, else MISSING.
