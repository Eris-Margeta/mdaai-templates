# pack web-deploy
pull when: a website, DNS, a hosting panel, develop or production, a deploy, a preview link

Only the general part is here; what belongs to one site lives in that project's own AGENTS.md. Guard at the end; MISSING = no program holds it yet.

## Deploy
- W1 Production changes only in a window the owner agreed to, and only by promoting what ran on develop. Guard: MISSING.
- W2 Staging is built from the develop branch after a green CI and carries no known fault. Guard: `bin/main-ops/ci-local`, else MISSING.
- W3 A deploy goes through the interface of the hosting platform with its key, over the private network. No port is opened to the internet for it. Guard: MISSING.
- W4 Remote administration uses the private network only. Guard: MISSING.
- W5 A site stays up: any server error is an outage and is handled before other work. Guard: MISSING.
- W6 A service is switched to a new implementation only after an end-to-end test; the old one stays ready as the way back. Guard: MISSING.
- W7 Machines that serve production restart only in the quiet hours. Guard: `setup.toml` `[quiet]`, else MISSING.
- W8 A change that spans several servers is decided by a person. Guard: MISSING.

## DNS and names
- W9 DNS is changed at the provider; a copy of the records is kept in the repository; tokens are never printed. Guard: `ops/git-hooks` (secret scan), else MISSING.
- W10 A site has one main host name; every other form of the name redirects to it. Guard: MISSING.
- W11 Page addresses are short and flat and made of the words people search for. Guard: MISSING.

## Before a launch
- W12 Privacy, terms and contact pages are online before anything public starts. Legal text is your own; whoever uses a template stays responsible for it. Guard: MISSING.
- W13 Every flow that earns money is tried for real, from the first click to the receipt, before going live. Guard: MISSING.
- W14 "Ready to show" means somebody used it from end to end with data that looks real. Guard: MISSING.
- W15 Nothing goes public until the owner has seen it. Feedback is worked point by point, in the order given. Guard: `setup.toml` `[approve]`, `bin/main-ops/ship`.
- W16 Previews and test servers stay inside the private network. Guard: MISSING.
- W17 A link is opened and looked at (a screenshot) before it is sent to anybody. Guard: MISSING.

## Pages
- W18 No page overflows on a phone; check in two browser engines. Guard: `bin/main-ops/ui-gate`, else MISSING.
- W19 A web app notices a new version and reloads; navigation shows where the reader is. Guard: MISSING.
- W20 Colours, sizes and spacing come from one set of design tokens shared by all surfaces. A theme changes tokens only, never logic. Guard: `bin/main-ops/ui-gate`, else MISSING.
- W21 Match the function of a reference first, then its look; take the look from recorded behaviour, not from a guess. Guard: MISSING.
- W22 A change of content only needs a build and a quick look at the pages, not the full suite. Guard: `bin/main-ops/ci-local` (path filters).
