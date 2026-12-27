# DOC-STANDARD: how documents for the owner and for the public look

Fill the lines marked YOURS once (the wizard asks); the rest holds as it is. No program checks this file yet: guard MISSING for every line unless one is named.

- D1 A report (status, night, cost, machines) covers its subject and its period only. Numbers are computed again from raw data, never copied from an older report, and a short appendix says how they were made.
- D2 A report says what was not measured or not tried, and marks every guess as a guess.
- D3 A report is delivered as one file the owner can open anywhere (PDF) with its source text beside it. Material for a meeting is one file with a cover and a table of contents, never a set of loose files.
- D4 Papers and long public documents all use ONE template of yours, so only the content changes. YOURS: template folder and author line.
- D5 In a PDF the text can be selected and every link can be clicked. A link in a printed-style document looks like body text.
- D6 Deliverables for the owner go into one folder with exactly one current version of each; the older version moves to an archive. YOURS: the folder.
- D7 Public documents carry your name, logo and links only as you set them. YOURS: branding lines. Only logos supplied by their owners are used.
- D8 Documents inside the setup stay small: a live document has a size limit and finished items leave it. Guard: `bin/main-ops/doc-size-lint`.
- D9 Nothing private goes into a public document: no letters or messages from other people, no addresses, no names of clients, no secrets. Guard: `bin/main-ops/public-push-guard`.
- D10 What a session learned is written into the standard it belongs to in the same sitting, so the knowledge does not depend on one session or one person.
