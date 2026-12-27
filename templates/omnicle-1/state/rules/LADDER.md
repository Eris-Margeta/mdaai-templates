# Which model does a job, and what happens when it fails

`bin/main-ops/ladder` holds the steps and applies these rules. `ladder rungs` lists every step with its cost,
`ladder pick <kind of task>` names the one to start with, `ladder next` the one after a failure.

1. Start with the cheapest model and the lowest effort that can do the job.
2. Four levels: haiku (look things up, small bounded edits) < sonnet (normal cards) < opus (hard or risky work, every
   review) < fable (only with a word of the owner).
3. A failure of the machine, the network or a limit is no fault of the model: try the same step again, or the same
   level on another lane.
4. A failure of the work itself goes one step up: more effort first, then the next level. Never the same step a third time.
5. Reviews and security work never go below opus.
6. What happened is written to `state/rules/ladder-history.tsv` (`ladder record`). A step that keeps succeeding becomes
   the start for that kind of task; one that keeps failing is passed over.

The lanes other than `claude` in the list need their own programs and accounts, which this version does not carry.
