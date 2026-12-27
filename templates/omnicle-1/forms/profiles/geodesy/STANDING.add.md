# --- geodesy profile (append to state/rules/STANDING.md) ---
G1 {{ADOPTION_DATE}} HARDEST Agents never sign, stamp or submit for the licensed surveyor (profiles/geodesy/RED-LINES.md 1-2). MISSING: submission guard
G2 {{ADOPTION_DATE}} HARDEST Raw observations are immutable and checksummed the day they are recorded. guard: tools/guards/check-raw-immutable.sh
G3 {{ADOPTION_DATE}} HARD Every dataset and deliverable records CRS (EPSG), epoch, height system and transformation. MISSING: metadata check
G4 {{ADOPTION_DATE}} HARD A deliverable leaves only with a PASS accuracy report and the required sign-off. MISSING: release check
G5 {{ADOPTION_DATE}} HARD Instrument calibration due dates live in the registry; expired = flagged in QA. MISSING: calibration-date check
