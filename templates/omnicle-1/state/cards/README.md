# Cards

Copy `_template.md` to `<ID>.md` (ID = `{{CARD_PREFIX}}-<n>`, never reused). Check it: `bash tools/guards/check-card.sh state/cards/<ID>.md`.
States in `LEDGER.tsv`: cut -> launched -> done (DID, not landed) -> landed -> cleaned, or abandoned with a reason.
A finished card's brief is never rewritten; a correction is a new card that links to it.
