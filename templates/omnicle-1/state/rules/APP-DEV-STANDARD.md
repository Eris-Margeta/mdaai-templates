# App development standard

`bin/main-ops/hotstd-block` puts section 1 in front of every brief whose FILES hold Swift app code, and section 8 in front of
briefs for the app repository. It finds them by their numbers: keep `## 1.` and `## 8.`. The other sections are for the
session that cuts the cards.

## 1. Swift: edit with hot reload
- A card that changes Swift app code works with hot reload: start it once per worktree, reload after each edit, look at the
  screenshot. A full build is for the last proof, for release, and for what cannot be reloaded: new files or targets,
  Info.plist, entitlements, code that runs at app start, test targets.
- The result line carries `hot=<number of reloads>` or `hot=n/a:<reason>`; the judge looks at it.
- `bin/gate/hot-loop-guard.py` stops the second full build of such a card until hot reload was started, or until the command
  carries `HOT_NA=<reason>`. It expects the tool as `bin/main-ops/mac-ios-hot.sh <worktree> up|reload|down`. The template does
  not bring that tool: put yours there, built on an injection library of your choice.
- Hot reload is for the simulator and debug builds only, never part of a build that leaves the machine.
- Proof comes from full builds: tests, reference pictures, everything a person is shown.
- In the edit loop run logic tests; screen tests run once for a batch of changes, the whole suite before a release.
- When hot reload breaks, repair it. Do not go back to full builds in silence.

## 4. Real targets
Tests and pictures come from the real simulator, device or browser. When it is missing, stop and say so.

## 5. Worktrees
One worktree per card, within `state/rules/WORKTREE-CAP`. After the landing its folder and its branch go.

## 6. Pictures
The main session looks at every picture before a person outside gets it.

## 7. Public tools
A tool you publish follows `state/rules/TOOL-REPO-STANDARD.md`.

## 8. Areas of the code
- One area owns its data and its rules. Others call its functions; they do not write its tables or copy its logic.
- What several features need (media, notifications) is an area of its own.
- Dependencies go one way: screen, state of the feature, functions of the area, data. A view, a route or a query holds no
  business rule.
- A change in one feature needs no edit in another. When it does, the result says `BOUNDARY: <from> -> <to>`.
- One file per part, below 600 lines; one name per thing; no dead code and no copies.
- Each rule has a test at the function of its area.
- No card adds a violation or makes an old one bigger; the judge looks for it.
