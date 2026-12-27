# CARD CONTRACT
Every card lane (Claude workers, extlane, Nightlane, any new agent) calls bin/main-ops/cardgate.py at the SAME points.
State: state/cards/ CLAIMS.tsv (card repo path claimed_at status lane [mode]), APPEND-ONLY.tsv (repo path), CARDS.tsv, CONSUMED.tsv, REJECTED.tsv,
lanes/<lane>.pass. Nightlane rejections also in state/nightlane/rejected.tsv. Repo = main repo dir name.

1. CUT  `claim <card> --lane <lane> --repo R --files a,b [--exclusive-files c] [--item I] [--target sym@file] [--test name] [--covered f=s1,s2]`
   - dedupe first (GATE 3): rc 3 REJECT when the item is consumed, an open/landed card has the same item or target,
     a --test name exists on the develop tip, or a --covered test file on tip already tests every symbol.
   - overlap (GATE 1): rc 5 WAIT when a file/dir overlaps a live claim (open|running|did-unlanded) in the same repo.
     The item is NOT consumed; it waits.
   - append-only registries: paths in `state/cards/APPEND-ONLY.tsv` (`repo_key<TAB>path`)
     receive 7th column `append` unless named in `--exclusive-files` (missing 7th column = `exclusive`). Two live
     claims on the same registry path conflict only if at least one is `exclusive`. At `post`, `cardgate_lane.py`
     checks `cardgate.append_only(diff_text, path, content)` (every removed line reappears unchanged or with a
     trailing `,`, JSON parses) and passes `--exclusive-files` for non-append edits/deletes. At land, `land-card.sh`
     wires `bin/main-ops/regmerge.py` via `GIT_CONFIG_COUNT` (`merge.regunion.driver` + temp `core.attributesFile`)
     to union-merge registry files without editing repo `.gitattributes`.
   - OWN TEST ONLY: before DID run the compile of the touched package and your own new or changed test,
     nothing else. The train runs the rest, and a red train comes back to you with the log. Suite commands of a repo
     whose FLOW.tsv row has a check are refused at the cut and at fair-yield (WHY:SUITE); `SUITE: <reason>` allows one.
2. BEFORE DID  `gate <card> --repo R --base SHA --diff F [--deps DIR] [--log F]` (GATE 2)
   - owncheck: diff applied on its base in a throwaway worktree; mod-file existence (.rs `mod x;`), cargo check --tests
     + cargo test of each touched crate, tsc -b --noEmit (package tsc) + vitest of changed test files. rc 6 -> DIDNT WHY:OWNCHECK.
   - stalebase: same diff on the CURRENT tip (upstream/develop, origin/develop, origin/main, ...), 3-way apply, same
     checks. Conflict or failure: rc 7 -> DIDNT WHY:STALEBASE.
3. TERMINAL  `release <card> LANDED|ABANDONED|DIDNT|NOCHANGE` (frees claims). `status <card> did-unlanded` after a
   gated DID. Worker-lane cards that ended DIDNT are reaped automatically on the next claim.
   LANDER HOOK: whoever merges a card (MAIN, a continuous lander) runs `gate` again on the fresh tip, merges ONE card,
   then `release <card> LANDED`. Land GOOD cards one at a time as they come, never a night-end batch.

LAUNCH GUARD: a launcher refuses a product-repo card unless `cardgate.py launchok <lane>` = a PASS stamp from
`bin/main-ops/test-cardgate-lane.sh <lane>` newer than cardgate.py.

ADAPTERS
- worktree lanes (claude, extlane): cardgate_lane.py `pre <lane> <ID> <BRIEF> <CWD>` before launch (claims the brief's
  `FILES: a, b` line, optional `ITEM:` / `TARGET:`), `post <lane> <ID> <CWD> <RESULT>` after the run (claims the diff
  files, gates base..HEAD of the card worktree, rewrites RESULT to DIDNT WHY:CLAIM|OWNCHECK|STALEBASE on failure).
  MDAAI-HQ itself is not a product repo (no-op).
- nightlane: cardgate_nightlane.py pick/claim/reclaim/post in nightlane-real-feeder and nightlane-queue.

NEW AGENT LANE (minutes): 1) launcher calls `cardgate_lane.py pre <lane> ...` before launch (exit on rc!=0) and
`cardgate_lane.py post <lane> ...` after its result file is written; 2) add a row to state/rules/CARD-LANES.tsv
(`lane worktree <launcher.sh>`); 3) run `bin/main-ops/test-cardgate-lane.sh <lane>` until PASS (stamps the lane).

SEE: `cardgate.py list --live` (claims), `column -t -s$'\t' state/cards/REJECTED.tsv` (every rejection + reason).

## FILES line
`FILES:` names repo paths or globs (comma/space separated), never prose. One validator, `bin/main-ops/files_spec.py`, is used at cut time (cutgate fieldcheck/launchcheck, `REFUSED WHY:FILES`) and at launch (cardgate claim), so a brief that passes the cut also passes the claim. A report-only card writes `FILES: state/out/<ID>/**` (its own ID); `-`, `none`, `see brief` or `(no repo file; ...)` are refused.
