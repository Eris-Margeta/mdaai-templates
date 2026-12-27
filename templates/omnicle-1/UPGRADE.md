# Upgrade from 0.1.x to 0.2.0

For a 0.1 copy filled in by hand. No step here deletes or rewrites a file of
yours.

## What stays yours, untouched
`company/`, `clients/`, `projects/`, `people/`, `knowledge/`, `profiles/`,
`owner/`, `code/`, `tools/` and every folder you added. 0.2.0 has no file at
these paths and its programs do not write there.

## What moves aside (kept, not deleted)
The root documents, `AGENTS.md` and all of `state/` share names or places with
0.2.0 files. Step 2 moves them, with their history, to `old-0.1/`.

## What is new
- **Programs**: card start, workers, test runs, judge, landing, handover
  (`bin/`, `bin/main-ops/`).
- **Guards** that run by themselves in every session (`bin/gate/`,
  `.claude/settings.json`).
- **A wizard** (`setup/WIZARD.md`) that asks instead of `{{PLACEHOLDERS}}`
  and writes `setup.toml`.
- `forms/`: the blank 0.1 forms, unchanged, for new clients and projects.

## Steps, in this order
Run them in the folder of your 0.1 copy. `main` stands for your own branch.

**1. Save.** Commit your work, until `git status` shows nothing. Then:
```
git tag before-0.2
cp -a . ../before-0.2-copy
git switch -c upgrade-0.2
```
The copy also holds untracked files (project data, `.env`).

**2. Move the 0.1 operating files aside.**
```
ls -d bin ops setup scripts tests forms private .claude CLAUDE.md setup.toml .fmtignore .htim.json setup.example.toml UPGRADE.md old-0.1
```
Every line should say "No such file". Add any name that does exist to the
second command below, or 0.2.0 would collide with it. If git calls a name in
that command a "bad source", you removed that file before: leave it out.
```
mkdir old-0.1
git mv README.md STRUCTURE.md NOTICE CONTRIBUTING.md TEMPLATE-IDENTITY.json VERSION LICENSE AGENTS.md state old-0.1/
git mv .gitignore old-0.1/gitignore
git commit -m "0.1 operating files moved to old-0.1/"
```
From here to the end of step 3 do not run `git add -A` or `git add .`: your
ignore list is parked, and a secret file could be added.

**3. Pull 0.2.0 into the branch.**
```
git remote add mdaai <address of this repository>
git fetch mdaai
git merge --allow-unrelated-histories --no-commit mdaai/main
cat old-0.1/gitignore >> .gitignore
git add .gitignore
git commit -m "MDAAI template 0.2.0 merged"
```
On a conflict, a name was missed in step 2: `git merge --abort`, move it,
merge again.

**4. Run the wizard.** Start `claude` in the folder and say:
**"Read setup/WIZARD.md and UPGRADE.md and set me up. I come from 0.1."**
The session reads your old files and offers their values; you confirm each.

**5. Check.**
```
python3 setup/mdaai-setup verify
git diff --stat before-0.2 -- company clients projects people knowledge profiles owner code tools
```
The first says OK or FAIL per part. The second must print nothing.

**6. First card.** The wizard's step 9 runs one small real card from start to
landing. When it has landed and you are content, commit your rules and move
`main` up, without checking out 0.1 on the way:
```
git add state/rules/STANDING.md && git commit -m "my rules"
git fetch . upgrade-0.2:main && git switch main
```
No rule written: skip the first line. Later versions come with
`git pull --no-rebase mdaai main`. Conflict in `.gitignore`: keep both sides,
then `git commit -a`.

## For the setup session (step 4)
Read, never write, in `company/`, `clients/`, `projects/`, `people/`,
`knowledge/`, `profiles/`, `owner/`, `code/`, `tools/`, `old-0.1/`. Offer each
value found as the recommended answer. A `{{PLACEHOLDER}}` still standing is
no answer: ask.

| Question | Where 0.1 has the answer |
|---|---|
| company, how to call the owner | `company/PROFILE.md` |
| languages, time zone | `company/PROFILE.md` |
| workers at once | `old-0.1/state/rules/LIMITS.md`, "Max concurrent workers" |
| models (shown, not asked) | `old-0.1/state/rules/LIMITS.md`, table "Tiers" |
| repositories | `code/REPOS.md` |
| machines | `old-0.1/state/registry/REGISTRY.md` |
| who approves what, quiet hours | `old-0.1/AGENTS.md`; nothing there: ask |
| own rules | `old-0.1/state/rules/STANDING.md`, see below |

## Rules you wrote into the old STANDING file
Your lines are in `old-0.1/state/rules/STANDING.md` (`S…`, and `G…` if you
appended a profile). The new `state/rules/STANDING.md` has its own S numbers
and ends with the section **"Your own rules"**. For each old line that still
holds, write one line there in your words, without its old number. Leave out
lines a new rule already says. Keep a pointer to `owner/orders/…` as it is:
that folder did not move. A guard path `tools/guards/…` is still right. Only
this last section is yours; a later pull leaves it alone.

## Open cards and notes of the old main session
`old-0.1/state/cards/`, `old-0.1/state/main/` and `old-0.1/state/programs/`
are history now. Tell the new main session what is still open. Do not copy the
old ledger over the new one.

Of the old guards, `check-structure.sh` now reports missing files (it expects
the 0.1 layout); `check-raw-immutable.sh` works as before.

## Going back
Before step 6 your `main` is unchanged. Stopped before step 3 was committed:
`git merge --abort` if a merge is open, then `git reset --hard && git switch main`.
Later:
1. In `setup.toml` set `enabled = []` under `[timers]` and under `[units]`,
   then `python3 setup/mdaai-setup apply timers` and `… apply units`.
2. `TMUX_TMPDIR=~/.mdaai-tmux tmux kill-session -t main`
3. Where `git config core.hooksPath` shows `ops/git-hooks` (this folder and
   each repository you named to the wizard): `git config --unset core.hooksPath`.
4. Keep on its branch what 0.2.0 wrote, then switch:
   `git add -A && git commit -m "0.2.0 state"`, then `git switch main`.
   "Nothing to commit" is fine. Keep `upgrade-0.2` if those files matter.
5. The links below `/opt/mdaai` and some untracked files are left
   (`setup.toml`, `private/`, `state/out/`, caches). Do not commit them.

After step 6: do 1 to 3, then on `main`:
```
git add -A && git commit -m "0.2.0 state"
git branch keep-0.2
git reset --hard before-0.2
```
`main` is 0.1 again; `keep-0.2` and the copy from step 1 hold the rest.
