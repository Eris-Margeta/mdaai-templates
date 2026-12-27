# {{ID}}-REPO (opus, wall 120) write the public repository "{{SLUG}}": {{GOAL}}
OPUS: writes a whole repository that strangers read
ROLE: worker, cwd /opt/mdaai/work/{{SLUG}}
ORDER: /opt/mdaai/hq/state/rules/TOOL-REPO-STANDARD.md
LESSONS: none
REPO: -
OUT: /opt/mdaai/work/{{SLUG}}/
FILES: /opt/mdaai/work/{{SLUG}}/**
SOURCES: /opt/mdaai/work/tmp/{{ID}}-KB/PACK.md and its examples
DO: git init in OUT, commits with the owner's identity, no push. All of these:
1. README.md: a picture that works on light and dark pages, a preview picture of 1280x640, the problem, the method with a diagram, two or three cases from the pack, quick start, where it fits and where not, questions of doubters, licence
2. docs/: ideas, way of working, practices, use in a check on every push, words, cases
3. examples/ that run, with commands and their real output
4. packages/cli: the package with the command {{SLUG}}, real tests, a list of the files it ships, --help, --version, version 0.1.0
5. skill/: SKILL.md with name and description, a section for AGENTS.md; it first asks if the tool fits and says so when it does not
6. CHANGELOG, LICENSE, CONTRIBUTING, SECURITY, CODE_OF_CONDUCT, a workflow that runs the tests, .gitignore
TEST: npm --prefix /opt/mdaai/work/{{SLUG}}/packages/cli test
ACCEPT: tests green, examples run, nothing private in files or history, no number without its place
Last line exactly: `DID {{ID}}-REPO commit=<sha> tests=<n> examples=<n>` or `DIDNT {{ID}}-REPO WHY:<reason>`.
