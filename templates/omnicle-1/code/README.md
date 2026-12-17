# Code

This company is not a software company, but it has code: scripts, processing pipelines, spreadsheet macros, small web
forms, automations. Every piece is listed in `REPOS.md`. Real repositories live outside this folder and each carries its own
`AGENTS.md` that points back to this company's root `AGENTS.md`.

Rules:
- Every change follows the card flow: card -> worker -> TEST -> judge -> land (AGENTS.md sections 4-6).
- Tests never run on production data; they use copies or small fixtures.
- A script that touches data carries DATASAFE P1..P4 on its cards.
- Secrets come from the environment; never committed.
