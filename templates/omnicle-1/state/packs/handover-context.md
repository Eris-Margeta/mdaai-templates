# pack handover-context
pull when: the context of MAIN grows, a handover, the start prompt, live documents, an earlier order of the owner, promises

Guard at the end of each line; MISSING = no program holds it yet.

- H1 Hand over at a soft limit of the context, at a calm moment after the notes are written; a higher hard limit stops MAIN. Guard: `bin/gate/ctx-gate.py`, `bin/main-ops/handover-gate`.
- H2 A message from the owner in the last minutes holds an automatic handover back. Guard: `bin/gate/owner-activity.py`.
- H3 A handover happens only through the handover script; a session is never just continued under a new name. Guard: `bin/main-handover.sh`, `bin/main-loop.sh`.
- H4 Two sessions overlap for a short time: the earlier one keeps running until its successor has reported that the state arrived, and only then ends itself. Guard: `bin/main-ops/handover-confirm`.
- H5 The start prompt is stable text; what changes (workers, results, queue) is in a separate live document. Guard: `bin/state-now.py core`, `bin/main-ops/entry-doc`.
- H6 The start prompt and each live document have a size limit; finished items leave, lessons move into the rule files. Guard: `bin/main-ops/doc-size-lint`.
- H7 The handover carries running workers, finished cards not yet read, the queue and the open promises. Guard: `bin/main-ops/handover-pack`, `bin/main-ops/live-work`, `bin/main-ops/promise-due`.
- H8 Work that runs over many sessions has a programme file of its own, so a handover cannot lose it. Guard: `bin/main-ops/program`.
- H9 Corrections from the owner are kept in a file that every new session sees first. Guard: `bin/gate/owner-capture.py`, `bin/main-ops/handover-pack`.
- H10 Rules that hold always are separate from items that are alive now; both are tracked in one way. Guard: `bin/main-ops/note`.
- H11 A promise that was kept leaves the open list by itself, with its evidence. Guard: `bin/main-ops/done-add`, `bin/main-ops/promise-due`.
- H12 The state of the setup is in git and saved at every handover; private notes are saved only after a scan for secrets. Guard: `bin/main-ops/state-snapshot.py`, `ops/git-hooks`.
- H13 Try your own handover from time to time: let a fresh session start from the prompt, note what it cannot find, repair the prompt builder. Guard: `bin/main-handover-verify.sh`, `bin/main-ops/handover-doctor`.
- H14 Hand-offs between sessions land in one inbox; each is read, checked and then removed, and an old one raises an alarm. Guard: `bin/main-ops/inbox-collect`, `bin/main-ops/inbox-wait`.
- H15 Chat stays short and the scope exact; procedures are held by gates at start and at handover, not by what a session remembers. Guard: `bin/main-ops/enforce-doctor`, `bin/main-ops/handover-gate`.
- H16 MAIN may run without permission prompts when the owner sets it so; the refuse list of the guards holds in every mode. Guard: `.claude/settings.json`.
- H17 When the owner asks about an earlier order, look it up in the stored orders; do not answer from memory. Guard: `bin/main-ops/hhs show`, `bin/main-ops/owner-order`.
