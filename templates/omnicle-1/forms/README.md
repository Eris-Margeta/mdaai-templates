# Forms

Blank forms taken over from the 0.1 template, unchanged. The programs of 0.2.0
run the work (cards, workers, judge, landing); they do not describe your
company, your clients or your trade. These forms do.

They are plain files. Nothing in `bin/` reads them or writes them.

## Use
Copy what you need to the root of your folder, then fill the
`{{PLACEHOLDERS}}`:
```
cp -rn forms/company forms/knowledge .
mkdir -p clients projects people
cp -r forms/clients/_template clients/<client-handle>
cp -r forms/projects/_template projects/<project-id>
cp -r forms/people/_template people/<handle>
```
Geodesy: read `forms/profiles/geodesy/README.md`. Its overlay mirrors the root
(`cp -rn forms/profiles/geodesy/overlay/. .`), and the lines of
`STANDING.add.md` go under "Your own rules" in `state/rules/STANDING.md`.

Coming from 0.1? Your filled copies stay where they are; see `UPGRADE.md`.

## What was kept from 0.1, and what was not
| 0.1 folder | Here | Why |
|---|---|---|
| `company/` | kept | profile, services and policies of a company; no program holds them |
| `clients/_template/` | kept | one folder per client; the setup knows repositories, not clients |
| `projects/_template/` | kept | scope, milestones, raw and processed data, field, quality, invoicing: work that is not code |
| `people/_template/` | kept | who may decide and sign what; `setup.toml` knows one owner only |
| `knowledge/` | kept | glossary, standards and decision records of the company itself |
| `profiles/geodesy/` | kept | the only trade profile there is; shows how to write the next one |
| `owner/` | dropped | orders, corrections and promises are kept below `private/` by the tools |
| `code/` | dropped | repositories are listed in `setup.toml` and `state/rules/PROJECT-REPOS.tsv` |
| `state/` | dropped | replaced whole: rule core, cards, ledger, handover are programs and their files now |
| `tools/` | dropped | the guards in `bin/gate/` replace them, except one (below) |
| `AGENTS.md` | dropped | `CLAUDE.md`, `state/rules/STANDING.md` and `state/rules/FACTORY.md` say it now |

## Old paths in these forms
The text is unchanged, so some forms name 0.1 paths:
- `AGENTS.md`: read as `CLAUDE.md` and `state/rules/STANDING.md`.
- `owner/PROMISES.md`, `state/registry/REGISTRY.md`, `state/programs/`: the
  0.1 places; after an upgrade they are below `old-0.1/` or still in `owner/`.
- `tools/guards/check-raw-immutable.sh` (raw data may never change) and
  `tools/guards/check-placeholders.sh`: not in 0.2.0. They are in the 0.1
  template, tag `v0.1.2`; an upgraded folder still has them.
