# How a tool becomes a public repository

For a tool of yours that others can use: a command line package with documents, examples and a skill for agents. Five
cards, each from a brief in `state/rules/tool-repo-templates/`. Replace four words in each brief: `{{ID}}` (card id without its
ending), `{{SLUG}}` (name of the repository, a-z 0-9 -), `{{GOAL}}` (one line), `{{SOURCES}}` (what the first card reads).
Save them as `state/workers/<ID>-<KB|REPO|J|PUB|POL>.brief.md`; first and last line keep their form.

## What good means here
- Sure and exact words. No praise of the tool, no promise.
- A number only when it was measured, with the place it was measured. Otherwise "not measured".
- Examples and tests really run; their real output stands in the documents.
- Nothing private: no paths, hosts, addresses, customers, people or tokens. One contact address, chosen by the owner.
- Commits carry the owner's git identity from `setup.toml`.

## Steps
1. KB, knowledge pack: what the tool solves, how it is used, three to five cases from real use, small examples, limits.
2. REPO, the repository, local only: README, documents, runnable examples, the package with tests, the skill, licence and the
   usual community files, a check on every push.
3. J, the judge: reads it against the list above, runs tests and two examples, scans files and history for private data.
   Findings are BLOCKER, FIX or NIT. After a repair the judge reads again.
4. The main session looks at the pictures of the README itself.
5. PUB, only after the owner's yes (`setup.toml` `[approve]`): create the repository, push, release, first check green, one
   package file proven in an empty folder. The push passes `bin/main-ops/public-push-guard`; add the repository to
   `state/rules/PUBLIC-REPOS.tsv` first.
6. The owner publishes the package with one command. The sessions hold no token of a package registry.
7. POL, afterwards: badges, links, topics, versions, the package as a stranger installs it.

Order: KB, REPO, J (repair and again J), pictures, PUB, package by the owner, POL.

## Traps
- Give the owner one package file with its checked path, not a folder of files: a wrong path publishes the wrong folder.
- Run the scan over the history too; a deleted line is still there.
- Wait for a running step through `bin/main-ops/bg`; do not stop it by a fixed time.
