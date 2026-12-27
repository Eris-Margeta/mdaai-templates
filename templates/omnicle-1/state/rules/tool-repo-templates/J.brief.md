# {{ID}}-J (opus, wall 45) judge the repository "{{SLUG}}" and scan it for private data
OPUS: last reading before strangers see it
ROLE: judge, cwd /opt/mdaai/work/tmp/{{ID}}-J
ORDER: /opt/mdaai/hq/state/rules/TOOL-REPO-STANDARD.md
LESSONS: none
REPO: -
OUT: /opt/mdaai/work/tmp/{{ID}}-J/
FILES: /opt/mdaai/work/tmp/{{ID}}-J/**
DO: change nothing in /opt/mdaai/work/{{SLUG}}/. Write OUT/JUDGE.md, at most 60 lines:
1. each claim of the README has a measured number or says that there is none; no praise, no promise; links lead somewhere
2. run the tests and two examples yourself; look at the list of files the package ships
3. scan files and history: a secret scanner when one is installed, else say so and search for the forms of keys; also home and work paths, machine names, private address ranges, e-mail addresses other than the contact, names of people and customers
4. findings as BLOCKER, FIX or NIT with file and line; private data or a false claim is a BLOCKER
TEST: test -s /opt/mdaai/work/tmp/{{ID}}-J/JUDGE.md
ACCEPT: the report names the commit it read and the output of the tests it ran
Last line exactly: `DID {{ID}}-J verdict=<GOOD|BAD> blockers=<n>` or `DIDNT {{ID}}-J WHY:<reason>`.
