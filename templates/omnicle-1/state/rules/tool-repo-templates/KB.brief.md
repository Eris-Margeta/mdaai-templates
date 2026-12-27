# {{ID}}-KB (sonnet, wall 40) knowledge pack for the public repository "{{SLUG}}": {{GOAL}}
ROLE: worker, cwd /opt/mdaai/work/tmp/{{ID}}-KB
ORDER: /opt/mdaai/hq/state/rules/TOOL-REPO-STANDARD.md
LESSONS: none
REPO: -
OUT: /opt/mdaai/work/tmp/{{ID}}-KB/
FILES: /opt/mdaai/work/tmp/{{ID}}-KB/**
DO: read {{SOURCES}}. Then write OUT/PACK.md, at most 14 KB, in general words without anything private:
1. the problem and what the tool does about it; versions and commands that were run
2. the way of working from start to end, in numbered steps
3. three to five cases from real use, each with a measured number and where it was measured, or "not measured"
4. three to five small examples in OUT/examples/: before, after, commands, expected output
5. mistakes made on the way and the practice that came from each
6. where it fits and where it does not
Also OUT/naming.txt: is the name {{SLUG}} free as a repository and in the package registry, and the install command.
TEST: test -s /opt/mdaai/work/tmp/{{ID}}-KB/PACK.md
ACCEPT: every case has a number with its place, or says "not measured"; every example was run
Last line exactly: `DID {{ID}}-KB cases=<n> examples=<n>` or `DIDNT {{ID}}-KB WHY:<reason>`.
