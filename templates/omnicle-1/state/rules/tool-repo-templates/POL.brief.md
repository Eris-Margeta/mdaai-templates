# {{ID}}-POL (sonnet, wall 45) last work on the public repository "{{SLUG}}"
ROLE: worker, cwd /opt/mdaai/work/{{SLUG}}
ORDER: /opt/mdaai/hq/state/rules/TOOL-REPO-STANDARD.md
LESSONS: none
REPO: -
FILES: /opt/mdaai/work/{{SLUG}}/**
NEEDS: the owner has published the package
DO: you may push to this one repository and change its settings.
1. badges show and the install lines carry the real name of the package
2. every link in README and docs leads somewhere
3. home page, topics and preview picture are set
4. the release stands on the right commit and its tag equals the published version
5. install the package in an empty folder as a stranger would and run {{SLUG}} --help
6. the check of your last push is green
TEST: npm view {{SLUG}} version
ACCEPT: a stranger can install it with the line in the README
Last line exactly: `DID {{ID}}-POL release=<tag> links=<n>/<n> ci=<green|red>` or `DIDNT {{ID}}-POL WHY:<reason>`.
