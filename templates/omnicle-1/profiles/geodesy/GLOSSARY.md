# Geodesy glossary (plain-language meanings for agents and client text)

## Survey types
| Term | Meaning |
|---|---|
| cadastral survey | measures and marks parcel boundaries for the land register; result goes to {{CADASTRE_AUTHORITY}} |
| boundary determination / re-establishment | finding and marking existing legal boundaries on site, usually with neighbours present |
| parcel subdivision / merger | changing parcels; needs an elaborate approved by the authority |
| topographic survey | terrain, buildings, utilities and features for design; produces a plan or 3D model |
| as-built survey | records what was actually built, for permits, registration or handover |
| construction staking (setting out) | puts designed points on the ground for builders |
| deformation / monitoring survey | repeated measurements to detect movement of structures or ground |
| engineering survey | surveys supporting design and construction (roads, bridges, pipelines) |
| hydrographic survey | depth and bed of water bodies |
| control survey | establishes reference points (control network) that other surveys tie to |

## Instruments and methods
| Term | Meaning |
|---|---|
| GNSS | satellite positioning (GPS, Galileo, GLONASS, BeiDou) |
| RTK | real-time kinematic GNSS: centimetre positions in the field using corrections from a base or network |
| NRTK / CORS | network RTK from permanent reference stations ({{CORS_NETWORK}}) |
| PPK / static GNSS | positions computed after the field day from logged raw data; more accurate, slower |
| RINEX | standard exchange format for raw GNSS observations |
| total station | instrument measuring angles and distances to a prism or surface; robotic = remote-controlled |
| levelling | precise height differences with a level and staff; digital level reads barcode staffs |
| traverse | chain of total-station set-ups between known points; checked by closure |
| resection / free station | computing the instrument position from known points |
| control point / benchmark | a marked point with known coordinates / known height |
| ground control point (GCP) | marked point visible in aerial images, used to georeference them |
| laser scanning (TLS / MLS / ALS) | dense 3D points from a terrestrial, mobile or airborne scanner |
| point cloud | the set of 3D points from scanning or photogrammetry; classified = points labelled ground, building, vegetation |
| photogrammetry | 3D geometry from overlapping photos (often from a drone / UAV) |
| orthophoto | aerial image corrected so it has a uniform scale and can be measured like a map |
| DTM / DSM | digital terrain model (bare ground) / digital surface model (with buildings and vegetation) |

## Reference systems
| Term | Meaning |
|---|---|
| CRS | coordinate reference system: datum + coordinate system (+ projection); identified by an EPSG code |
| datum / reference frame | the model of the earth coordinates refer to (e.g. ITRF, ETRF realisations) |
| epoch | the date the coordinates are valid for; plates move, so coordinates change over time |
| projection | maps the ellipsoid to a plane (e.g. transverse Mercator zones) |
| height datum / geoid model | reference for heights; ellipsoidal heights from GNSS are converted with a geoid / quasi-geoid model |
| transformation | converting coordinates between CRSs; has its own method, parameters and accuracy (grid or parameter-based) |
| local / legacy system | an older or site-specific system that needs a documented transformation |

## Quality
| Term | Meaning |
|---|---|
| accuracy | closeness to the true value; precision = repeatability |
| accuracy class / tolerance | the allowed error for a survey type under {{ACCURACY_REGULATION}} |
| RMSE / standard deviation | statistical measure of error reported in QA |
| closure / misclosure | how well a traverse or levelling loop returns to its start; checks blunders |
| check points | independent points measured to test a result, never used to compute it |
| calibration | instrument check against a reference with a certificate; out-of-date calibration = data flagged, may not be signed without a decision |
| licensed surveyor | the person holding {{SURVEY_LICENCE}} who signs and is legally responsible |
| elaborate | the formal survey document package submitted to an authority |
