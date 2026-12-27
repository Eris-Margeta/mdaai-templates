# {{ID}}-PUB (sonnet, wall 40) publish the repository "{{SLUG}}" and prepare its package
ROLE: worker, cwd /opt/mdaai/work/tmp/{{ID}}-PUB
ORDER: /opt/mdaai/hq/state/rules/TOOL-REPO-STANDARD.md
LESSONS: none
REPO: -
OUT: /opt/mdaai/work/tmp/{{ID}}-PUB/
FILES: /opt/mdaai/work/{{SLUG}}/** /opt/mdaai/work/tmp/{{ID}}-PUB/**
NEEDS: {{ID}}-J with verdict=GOOD, the owner's yes for this release, and the main session looked at the pictures
DO: you may push to this one repository and change its settings, nothing else.
1. scan again as the judge did; a hit ends the card
2. create the public repository with description and topics, push main
3. preview picture: upload it, or write the steps by hand into OUT/PUBLISH.md
4. release v0.1.0 with notes; the tag equals the version of the package
5. wait for the first check of the pushed commit; red is repaired with a new commit
6. build ONE package file; install it in an empty folder and run {{SLUG}} --help and --version. Do not publish it
7. OUT/PUBLISH.md, at most 15 lines: address, state of the check, path of the package file, the one command for the owner, the command that proves it
TEST: test -s /opt/mdaai/work/tmp/{{ID}}-PUB/PUBLISH.md
ACCEPT: the package file was installed from the path that PUBLISH.md names
Last line exactly: `DID {{ID}}-PUB url=<address> ci=<green|red> package=<path>` or `DIDNT {{ID}}-PUB WHY:<reason>`.
