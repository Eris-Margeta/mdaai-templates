# STRUCTURE: the folder tree and why

```text
AGENTS.md            the operating contract; every agent reads it first
README.md            what Omnicle is, 30-minute adoption, placeholders
STRUCTURE.md         this file
VERSION LICENSE NOTICE CONTRIBUTING.md
owner/               everything that comes FROM the owner (authority)
  orders/            verbatim orders, one file each + INDEX.md
  CORRECTIONS.md     corrections, obeyed first
  WAITING.md         questions waiting for the owner (OPEN / DECIDED)
  PROMISES.md        what we promised, with due times
state/               how the agents run (the operating memory)
  rules/             STANDING, FACTORY (rule -> guard), LESSONS, MISTAKES, IMPROVEMENTS, LIMITS, MODE
  main/              NOW, QUEUE, JOURNAL, HANDOVER: live state of the main session
  cards/             one brief per card + LEDGER.tsv
  workers/results/   one result line file per card
  programs/          one doc per long-running piece of work
  registry/          machines, services, folders, instruments, accounts, trackers
company/             who the company is: profile, services catalogue, policies
people/_template/    one folder per person: role, duties, what agents may do for them
clients/_template/   one folder per client: card, contacts, contracts, communication log
projects/_template/  one folder per project: card, scope, milestones, data (raw immutable), field, qa, invoicing, deliverables
code/                registry of the few repositories and scripts; code follows the card flow
knowledge/           glossary, standards, decision records
tools/               privacy scan and guards
profiles/<industry>/ industry overlay: glossary, lifecycle, formats, data safety, red lines, files to copy over the root
```

## Design decisions

1. **Authority is separated from operation.** `owner/` holds what the owner said, word for word; `state/` holds what the
   agents derived and run. A derived rule can be wrong; the verbatim order it points to settles it.
2. **Business objects get their own top-level folders** (`clients/`, `projects/`, `people/`), not files buried in
   `state/`. A non-software company thinks in clients and jobs; staff who never open an agent tool can still find a
   project folder.
3. **Everything that repeats is a `_template/` copied once per item.** No generator is required; `cp -r` is enough. Each
   template has a README with the copy command and the naming rule.
4. **Raw data is physically separate** (`data/raw/` with a checksum manifest vs `data/processed/`), so the immutability
   rule can be checked by a script instead of trusted.
5. **Code is a registry, not the centre.** Most companies have a handful of scripts; `code/REPOS.md` lists them and the
   card flow governs changes. Real repositories live elsewhere and carry their own `AGENTS.md`.
6. **Industry knowledge is an overlay** (`profiles/<industry>/overlay/` mirrors the root). The core stays generic for all
   clients and all people; a second industry is a second profile, not a fork.
7. **Small files with caps** (NOW <= 4 KB, program <= 8 KB) because every session must re-read them cheaply.
8. **Generated or large content is not committed** (scratch, secrets, the privacy denylist); project data may live on a
   file server listed in the registry, with the folder layout kept the same.
