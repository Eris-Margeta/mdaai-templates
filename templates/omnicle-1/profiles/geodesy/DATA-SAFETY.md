# Data safety for survey data (adds to AGENTS.md section 9)

1. **Raw observations are immutable.** Native instrument files, RINEX, field books and photos go to `data/raw/` the day
   they are recorded, with `SHA256SUMS`. `tools/guards/check-raw-immutable.sh` must pass before any processing card lands.
2. **No edited measurements.** A wrong observation is excluded in processing with a recorded reason, never deleted or
   changed in the raw file.
3. **CRS and epoch per dataset.** Every dataset and deliverable records CRS (EPSG), epoch, height system and geoid model,
   and the transformation used (method, parameters or grid, version). A dataset without them is not usable.
4. **Calibration records.** Each instrument's calibration certificate is stored and its due date is in the registry.
   Data measured with an instrument past its calibration date is flagged in QA and may not be signed without a decision.
5. **Processing is reproducible.** `data/processed/STEPS.md` lists inputs, software + version, parameters, outputs.
6. **Two copies before the field device is cleared.** A controller or receiver is cleared only after the raw files are on
   the file server AND a second copy exists, both checksum-verified (P1).
7. **Signed originals are immutable.** A correction is a new signed version; the old one stays.
8. **Retention** follows {{RETENTION_SURVEY_RECORDS}}; survey records are archived, not deleted, unless the law allows it
   and the owner orders it.
