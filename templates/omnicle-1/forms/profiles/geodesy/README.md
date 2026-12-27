# Profile: geodesy (survey and geospatial services)

For a company that sells surveying and geospatial services: cadastral and boundary surveys, construction staking,
topographic surveys, monitoring, laser scanning, photogrammetry and GIS work, with a licensed surveyor who signs.
Country-neutral: everything that depends on law or the national authority is a `{{JURISDICTION}}`-style placeholder.

## Apply (5 minutes)
1. `cp -rn profiles/geodesy/overlay/. .` (adds files only; never overwrites).
2. Append `profiles/geodesy/STANDING.add.md` to `state/rules/STANDING.md`, set the date.
3. Merge `company/SERVICES.geodesy.md` into `company/SERVICES.md` and `knowledge/STANDARDS.geodesy.md` into
   `knowledge/STANDARDS.md` (keep what applies, delete the two files).
4. Fill the profile placeholders below; add each instrument to `state/registry/REGISTRY.md` (Instruments section).

## Files (read the ones your card needs)
| File | Read when |
|---|---|
| `GLOSSARY.md` | any geodesy card; client-facing text |
| `LIFECYCLE.md` | planning a project; status questions; what comes next |
| `FORMATS.md` | producing or receiving data and deliverables |
| `DATA-SAFETY.md` | any card that touches observations, processing or deliverables |
| `RED-LINES.md` | always (short); it extends AGENTS.md section 18 |
| `overlay/projects/_template/AGENTS.md` | copied into every project; agents read it in that project |

## Profile placeholders
| Placeholder | Meaning |
|---|---|
| `{{JURISDICTION}}` | country/region whose surveying law applies |
| `{{CADASTRE_AUTHORITY}}` | the authority that accepts cadastral elaborates |
| `{{SURVEY_LICENCE}}` | name of the surveying licence that allows sign-off |
| `{{NATIONAL_CRS}}` | the official horizontal reference system and projection (EPSG code) |
| `{{NATIONAL_HEIGHT_SYSTEM}}` | official height datum and geoid / quasi-geoid model |
| `{{CORS_NETWORK}}` | the permanent GNSS reference network used for RTK/post-processing |
| `{{ACCURACY_REGULATION}}` | rule or standard that defines accuracy classes and tolerances |
| `{{SUBMISSION_PORTAL}}` | the authority's submission channel |
| `{{RETENTION_SURVEY_RECORDS}}` | how long survey records must be kept by law |

Also used by the geodesy overlay: `{{DURATION}}`. Full list: `bash tools/guards/check-placeholders.sh`.
