# Contributing

This repository is built by an export from a setup in daily use. Nobody edits
this tree by hand, also not its maintainers. That decides how a change gets in:

1. **Open an issue first**: what you did, what happened, what you expected,
   your system, and the output of `python3 setup/mdaai-setup verify`.
2. **A pull request is welcome as a proposal.** It is read, judged and made
   again in the source; it is not merged here. The next export brings the
   change.
3. **Keep it free of private data.** No real person, company, client, host,
   address, account or key, in code, tests, texts or the issue itself. Use the
   example names already in the tree (`host-main`, `My Company`).
4. **A program change comes with its test**, next to the program
   (`bin/gate/test-*.sh`, `bin/main-ops/test-*.sh`). Say which test you ran
   and what it printed.
5. **A new rule names its guard**, or says plainly that the guard is missing.
6. **Forms** (`forms/`) stay blank: `{{PLACEHOLDERS}}`, no filled example.

Reports from systems that `setup/KNOWN.md` lists as not tried (macOS parts,
Windows) are the most useful contribution right now.
