# Data and deliverable formats

| Kind | Formats | Notes |
|---|---|---|
| raw GNSS | receiver native + RINEX | keep both; RINEX for exchange and archive |
| raw total station / level | instrument native job files + exported text | export never replaces the native file |
| field book | PDF/photo of paper notes, or the controller's job file | |
| CAD drawings | DWG, DXF | state CRS and units in the drawing; layer standard in `knowledge/STANDARDS.md` |
| point clouds | LAS / LAZ (compressed), E57 for scanner exchange | record point format version, classification scheme, CRS + epoch in metadata |
| rasters | GeoTIFF / Cloud-Optimized GeoTIFF | orthophotos, DTM/DSM; record resolution and CRS |
| vector GIS | GeoPackage (preferred), Shapefile only when a client requires it | GeoPackage holds CRS and multiple layers in one file |
| coordinate lists | CSV / TXT with a header naming CRS, epoch, height system, units | never a bare list of numbers |
| elaborates and reports | PDF (PDF/A for archive) | signed version is the legal one |
| authority submissions | the format {{CADASTRE_AUTHORITY}} requires | check the current specification before export |

Every delivered file has: CRS (EPSG code), epoch, height system, units, version, checksum, and the QA report it passed.
