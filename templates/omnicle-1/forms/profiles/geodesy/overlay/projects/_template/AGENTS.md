# AGENTS.md (geodesy project)

Adds to the root `AGENTS.md` and `profiles/geodesy/RED-LINES.md`; removes nothing.
- Read `PROJECT.md` and `SURVEY.md` first. If SURVEY.md has no CRS, epoch and height system, stop: `DIDNT WHY:SPEC`.
- `data/raw/` is read-only for agents. Run `bash tools/guards/check-raw-immutable.sh projects/<id>/data/raw` before and
  after any processing card.
- Every processing step is a line in `data/processed/STEPS.md`.
- QA uses `qa/ACCURACY-REPORT.template.md`; check points are never used in the computation.
- Agents prepare the elaborate; only the licensed surveyor signs; only a named person submits.
