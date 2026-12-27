# Project lifecycle (geodesy)

Each stage has an entry condition, the work, who may do it, and the evidence that closes it.
Agents prepare and check; people measure, sign and submit. Status lives in `projects/<id>/PROJECT.md`.

| # | Stage | Agents may | People must | Closes with (evidence) |
|---|---|---|---|---|
| 1 | Enquiry -> offer | gather parcel/site data from public registers, draft scope, estimate field days, draft offer | approve price and send the offer | offer PDF in `contracts/` + checksum |
| 2 | Contract | prepare contract draft from the template, check against the offer | sign; record client signature | signed contract in `contracts/` |
| 3 | Preparation | collect cadastral extracts, existing control points, previous surveys; plan field work; check instrument calibration dates in the registry | confirm crew and dates; notify neighbours where the law requires | field plan + calibration check in `field/` |
| 4 | Field survey | prepare field forms and point lists; nothing on site | measure; log the day; copy raw files to `data/raw/` the same day | field log + raw files + SHA256SUMS |
| 5 | Processing | run processing scripts on copies; adjust networks; transform CRS; draw plans; classify point clouds; record every step in `STEPS.md` | review unusual results | processed outputs + STEPS.md |
| 6 | QA / accuracy check | compute closures, residuals, check-point RMSE vs the required class; compare with previous surveys; write the QA report | decide on re-measurement when QA fails | `qa/ACCURACY-REPORT-<n>.md` PASS |
| 7 | Licensed sign-off | assemble the elaborate for review; list what the surveyor must verify | the licensed surveyor reviews and signs | signed elaborate (PDF) in `deliverables/` |
| 8 | Deliverables | export the agreed formats, write the delivery note, checksums | approve and send to the client | delivery note + checksums; client receipt |
| 9 | Submission to authorities | prepare the submission package and check list | a named person submits via {{SUBMISSION_PORTAL}} | submission receipt / reference number |
| 10 | Authority response | track deadlines; draft answers to remarks | decide and send answers | acceptance decision |
| 11 | Invoice | draft invoice from the contract milestones | issue the invoice | invoice reference in `invoicing/` |
| 12 | Close and archive | verify archive copy (checksums, restore test), set retention per {{RETENTION_SURVEY_RECORDS}} | approve closing | archive receipt; PROJECT.md status closed |

A failed QA goes back to stage 5 (or 4 if data is missing), never forward. Every stage change is one JOURNAL line.
