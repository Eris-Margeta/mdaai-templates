# pack mistakes
pull when: before a risky step: stopping processes, deleting, cleaning, rewriting history, pushing, moving folders, switching a service, editing a gate

Each line names a risk and the rule against it. Guard at the end; MISSING = no program holds it yet.

- M1 Stopping by name hits processes of other sessions. Stop only an id you started, and look at what the id is before you stop it. Guard: `bin/gate/safe-kill`.
- M2 A clean-up can remove files that are not committed. Look at the state of a tree first; uncommitted work is committed, then the tree may go. Guard: `bin/main-ops/gc`, `bin/main-ops/wt-reap`.
- M3 After a failed change of folder a delete runs in the wrong place. Give deletes an absolute target and test that it is the folder you mean. Guard: `bin/gate/worker-delete-guard.py`.
- M4 Removing old data before the new copy is proven can lose both. First the replacement, then its check, then the removal; one guard for each way this can fail. Guard: MISSING.
- M5 Deleting a retired implementation leaves no way back. Keep it in its own folder until the new one has run in real use; switch only after an end-to-end test passed. Guard: MISSING.
- M6 A cleaner can take the newest backup for a leftover. Automatic removal needs proof for each kind of file; the newest backup is never a leftover. Guard: `state/rules/GC.tsv`, `bin/main-ops/gc`.
- M7 Rewriting the history of a shared branch loses the commits of others. Local git is free; force pushes and rewrites of shared branches are refused. Guard: `ops/git-hooks`.
- M8 A push to a branch that deploys goes live at once. Branches that deploy are guarded; a push there needs the approval for that push. Guard: MISSING.
- M9 When two sessions write the same file in the same tree, one result is lost. One writer for a path; shared trees commit only their own paths. Guard: `bin/gate/tree-guard.py`, `bin/main-ops/tree-overlap.py`.
- M10 A script that is changed while it runs can break. Write beside it, keep the file mode, rename. Guard: `bin/gate/running-script-guard.py`.
- M11 A faulty edit of a gate can make it refuse everything. Run the tests of a gate in the same step as the change, in the environment it really runs in. Guard: `bin/main-ops/cardgate_lane.py`, else MISSING.
- M12 When a session ends its turn, nothing wakes it for its own background job. Jobs that outlive a session start through the background runner. Guard: `bin/main-ops/bg`, `bin/gate/worker-stop-guard.py`.
- M13 Results stay unread when nothing tells MAIN about them. A turn of MAIN does not end while nothing watches for results. Guard: `bin/gate/bell-guard.py`, `bin/main-ops/inbox-wait`.
- M14 A new session that relies on the memory of the old one repeats finished work. The new session starts from the generated prompt, and the old one stays until the new one has confirmed. Guard: `bin/main-ops/handover-confirm`, `bin/main-handover-verify.sh`.
- M15 Something can be reported as missing although it exists. Look in the list of machines, tools and accounts before you say something is not there. Guard: `state/fleet/`, else MISSING.
- M16 When a tool fails, the goal can be dropped without a word. Repair the tool at its cause, or report the goal as not reached; do not try the same call again blindly. Guard: MISSING.
- M17 A code change without reading the build log or the crash report is a guess. Read the evidence first. Guard: MISSING.
- M18 Slowness often comes from waits (worktrees, queues, repeated suites), not from the machines. Measure the steps before you change the machines. Guard: `bin/main-ops/step-time`, `htim`.
- M19 A fix for a delay in one project does not help the others. Put the fix into the shared tool or template in the same step. Guard: MISSING.
- M20 Changing something that is not broken makes develop and production drift apart. Prove the fault first, change only that, keep both in step. Guard: MISSING.
- M21 Moving a folder breaks the paths that tools hold. After a move, run the checks of everything that names the old path and write the move into the documents. Guard: `setup/mdaai-setup check`.
- M22 The name of a repository does not say whether it is private. Read its real visibility before you write anything into it. Guard: `bin/main-ops/public-push-guard`.
