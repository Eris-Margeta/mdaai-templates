# Project template

Copy once per project: `cp -r projects/_template projects/<yyyy>-<nnn>-<short>` (project number from the company's
sequence). Fill `PROJECT.md` first, then `SCOPE.md`. An active profile may add files here (see `profiles/<industry>/overlay/projects/_template/`).

| File / folder | Holds | Rule |
|---|---|---|
| PROJECT.md | the project card | one fact in one place |
| SCOPE.md | what is and is not included | changes only with a client-approved amendment |
| MILESTONES.md | dated milestones and their evidence | |
| DELIVERABLES.md | list of deliverables, format, status, sign-off | |
| data/raw/ | original inputs and measurements | immutable; SHA256SUMS manifest |
| data/processed/ | everything derived | reproducible from raw + recorded steps |
| field/ | field logs, photos, site notes | one log per field day |
| qa/ | checks, reports, sign-offs | a deliverable leaves only after qa passes |
| deliverables/ | released versions sent to the client | released files are never edited; a fix is a new version |
| invoicing/ | invoice plan and issued invoice references | |
