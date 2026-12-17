# Omnicle template

Omnicle is an operating model for running a company with AI agents and people together: one orchestrating main agent
session that decides and keeps the records, cheap workers that each do one small written card, independent judges that
check finished work, and a folder of plain files that remembers everything because agent sessions do not.

This template is white-label. It fits any company; industry profiles (the first one is `profiles/geodesy/`) add the
vocabulary, lifecycle and red lines of one trade. It works with any capable agent command-line tool that reads `AGENTS.md`.

It is the third member of the MDAAI template family: MDAAI 1.0 and 2.0 govern a single software repository;
Omnicle governs a whole company, of which software is one small part.

## Adopt it in 30 minutes

1. **Copy** this folder into a new private repository for your company (5 min). Keep `LICENSE` and `NOTICE`.
2. **Fill the placeholders** in `AGENTS.md`, `company/PROFILE.md` and `state/rules/LIMITS.md` (10 min).
   `bash tools/guards/check-placeholders.sh` lists what is left.
3. **Pick a profile**: copy `profiles/<industry>/overlay/` over the root (`cp -rn profiles/geodesy/overlay/. .`) and append
   `profiles/<industry>/STANDING.add.md` to `state/rules/STANDING.md` (3 min).
4. **Add people**: copy `people/_template/` once per person who gives orders or does real-world work (5 min).
5. **File the first owner order** verbatim in `owner/orders/` and add its INDEX line (2 min).
6. **Point your agent tool** at `AGENTS.md` as its entry instructions, start the main session, and ask it to read the
   read order and report status in one short line (5 min).
7. **Check**: `bash tools/guards/check-structure.sh` passes.

Clients and projects are added later, one copy of `clients/_template/` or `projects/_template/` each.

## Placeholders

| Placeholder | Meaning |
|---|---|
| `{{COMPANY_NAME}}` | legal or trading name of the adopting company |
| `{{OWNER_ROLE}}` | who gives orders to the main session (e.g. managing director) |
| `{{TIMEZONE}}` | the company's time zone; all times come from the clock in this zone |
| `{{LANGUAGE}}` | language for owner chat and client documents |
| `{{JURISDICTION}}` | country or region whose law and authorities apply |
| `{{DATA_PROTECTION_LAW}}` | the personal-data law that applies |
| `{{TRACKER}}` | where issues are filed |
| `{{CARD_PREFIX}}` | short uppercase prefix for card ids |
| `{{TIER_*}}` | names of the model tiers your agent tool offers (in `LIMITS.md`) |
| `{{LEGAL_NAME}}`, `{{REGISTRATION_ID}}`, `{{PROFILE}}`, `{{LICENSED_ROLES}}` | company identity and licensed roles (`company/PROFILE.md`) |
| `{{RETENTION_RAW}}`, `{{RETENTION_FINANCE}}`, `{{RETENTION_COMMS}}`, `{{BACKUP_COUNT}}`, `{{CLIENT_CONTACT_ROLES}}` | retention and backup policy (`company/POLICIES.md`) |
| `{{ADOPTION_DATE}}`, `{{MODE_END}}`, `{{MAX_WORKERS}}`, `{{CONTEXT_BUDGET}}`, `{{START_PROMPT_KB}}`, `{{WALL_*}}`, `{{TOOL_AND_MODEL_*}}` | operating limits and mode (`state/rules/`) |
| `{{CLIENT_HANDLE}}`, `{{PROJECT_ID}}`, `{{PROJECT_TITLE}}`, `{{HANDLE}}`, `{{ROLE}}`, `{{RESPONSIBILITIES}}`, `{{LICENCES}}` | client, project and person templates |

Full current list of open placeholders: `bash tools/guards/check-placeholders.sh`.

Profile placeholders are listed in each profile's README.

## What is in here

See `STRUCTURE.md` for the tree and why it has this shape.

## Honest limitations

- Most guards are listed as `MISSING:` lines in `state/rules/FACTORY.md`; the template ships five working guards
  (`tools/privacy-scan.sh`, `check-card.sh`, `check-raw-immutable.sh`, `check-placeholders.sh`, `check-structure.sh`). A company builds the rest as cards.
- Nothing here is legal advice. Profiles name where a licensed person must act; the law of `{{JURISDICTION}}` decides.

## License

Apache-2.0, see `LICENSE` and `NOTICE`.
