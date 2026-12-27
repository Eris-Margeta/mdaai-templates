# Card grammar v1

`bin/card-lint CARD.md` and `bin/result-lint RESULT.md` use Python stdlib only.
Both print sorted stable rule IDs and exit 1 on refusal, or OK and exit 0.
Neither imports, evaluates or executes card commands. Input is UTF-8 text.

Cards have fewer than 60 lines. Blank lines and column-zero # comments are
allowed. Each field appears exactly once as `key: value`. Required fields are
lane, model, build/test, do not, stop, finish, id, repo, worktree, branch, base,
goal, spec, own, ro, depends, steps, ok. Optional `class` is a lowercase category
slug; optional `size` is XS, S, M, L, XL or unknown. Missing class/size means
unknown in both cards and results. Other unknown fields are refused. Only spec,
own, ro, steps and ok accept two-space-indented continuation lines. Each path
or spec occupies one line (optional `- ` prefix); spaces in paths are supported.
No globs. Paths are absolute; relative command operands resolve under worktree.
The repo contains worktree; own is within worktree. Existing symlinks and `..`
resolve before comparison. Own entries grant descendants, with component-aware
boundaries. Ro/spec entries grant reads only, cannot overlap own, and remain
inside repo. Specs use `/absolute/file#number` (at most three) and must name an
existing numeric plain or Markdown heading, such as `6. Card craft` or `## 6 Title`.
Base and depends revisions are full lowercase 40-hex pins. Depends is `id@pin`.
Branch is `card/<id>`; id uses uppercase ASCII letters, digits and hyphens.
Finish contains exactly one identity, the owner (git config user.name <user.email>).
Stop lists all seven reason codes as separate words.

Steps are consecutive `1. command | machine Mac | exit 0` lines. Ok entries are
`- command | machine pool node | exit 0`. Machines: the machine names of your setup.toml. Step exits are 0..255; ok exits must be 0. Shell
operators, substitutions and newlines are refused. Commands use shlex argv;
allowed families are cat/ls/test, git -C PATH diff --check, python3 -m unittest
discover, python3 SCRIPT.py, zsh SCRIPT, owned executable script paths, and
touch/mkdir/rm/cp/mv/install/tee. Python/zsh inline code and arbitrary modules
are refused. Direct script checks require an existing owned executable file;
interpreter script operands require own/ro grants. Lint never runs these scripts.
Pool submit accepts these families plus cargo test/nextest run/check and pnpm
test/run SCRIPT. Cargo and pnpm require a pool payload; npm, node and arbitrary
pool payload commands are refused. Unittest discovery requires -s and accepts
only -s/-t directories, -p basename patterns and -v.
Pool options are unique --src/--name/--prefer/--weight pairs, with --src required.
All path operands must be owned, except reads may address ro/spec, and git/pool
may address repo/worktree roots. Absolute executable paths remain in repo except
/usr/bin/python3 and /bin/zsh; these exceptions grant no data-path access.
Path-bearing arguments, including --option=/path values inside pool payloads,
resolve traversal and symlinks before checking containment and grants.
Known destination flags --output, --out, --output-dir, --target-dir, --prefix,
--dir and -o require own for separate and equals values, including bare relative
filenames. Missing or empty values and option tokens used as values are refused.
Input flags --input and --manifest-path permit ro/spec reads in both forms.
This is a static boundary for declared arguments; unknown script internals and
implicit tool outputs remain runtime scope.
Copy/install sources may be ro; destinations require own. Move sources and all
other write-family operands require own. Missing machine/exit fields emit C05/C04
in addition to structural C12 (steps) or C03 (ok).
A card is a declarative contract: lint checks syntax and path grants, not the
future behavior of executables or code those executables read.

| ID | Refusal |
| --- | --- |
| C01 | repo containment, absolute paths, no globs |
| C02 | own containment or write to read-only/unowned path |
| C03 | ok/command grammar, unsupported argv family or shell expression |
| C04 | expected exit absent, invalid or nonzero ok |
| C05 | missing/unknown machine |
| C06 | missing, different or multiple commit identities |
| C07 | spec file or numeric section absent |
| C08 | section-6 banned words/phrases (including standalone add tests) or question mark, case insensitive |
| C09 | card has 60 or more lines |
| C10 | spec count outside 1..3 |
| C11 | required/duplicate/unknown field, id, branch, pin or stop vocabulary |
| C12 | missing step command/machine/exit structure or numbering |

The result schema is `result-lint-schema.json`, a machine-readable description
of the text protocol, not JSON Schema for a JSON serialization. First line is
`DID IT` or `DIDN'T DO IT, WHY: CODE`. The `s` field is respectively `DID IT` or
`DIDN'T DO IT`. Free-text reasons and legacy status names are refused. Each
required field has one line. Multiple ok receipts use ` ; ` as delimiter.
Tokens may honestly be unknown. Result lint checks receipt shape, not execution.
