# state/main switch files

Created only when used; absent means off.

- `SILENT`: when present, nothing is sent to the owner; questions and reports go to files only.
- `TRIGGER`: names the scope and expiry of owner-triggered programs; without it MAIN works the existing queue.
- Archive files (older handovers, journal) are created when a file outgrows its budget.
