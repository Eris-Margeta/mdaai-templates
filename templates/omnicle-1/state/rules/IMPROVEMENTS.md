# Process improvements register

One entry per improvement of HOW we work (a class of failures), not per incident.
Format: `PI-<n> <title> (OPEN|CLOSED)` then Trigger, Rule, Guard (or MISSING + card), Status.

## PI-1 DATA-SAFETY (OPEN until every data store is audited)
Trigger: template default.
Rule: AGENTS.md section 9, P1..P4, in every data store the company runs.
Guard: tools/guards/check-card.sh (DATASAFE line), tools/guards/check-raw-immutable.sh. MISSING: restore drill schedule check.
