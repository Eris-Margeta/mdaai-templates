---------------------------- MODULE BundleShip ----------------------------
(* The protocol of bin/main-ops/ship: ledger, green and red marker, push and deploy.
   One commit = one tree, so tree k == commit k.
   Commits: Land (a card; may break the check), Fix (one fix round of the culprit), Revert (culprit merge reverted).
   A full run of the tip: tip tree == green tree -> skipped; a green result writes green and clears red; a red result
   writes red. With Flaky a broken tree may come out green, never the other way round.
   Ship (on request only): gate (red blocks) -> full run of the pinned tip -> push only when the green marker holds
   that same tree -> idle. The daily run never pushes. Red + a green to bisect from -> culprit = first broken landing
   after green; first time one fix round, then revert.
   Mutants (cfg constants): MutShipWhileRed (gate ignores red), MutPushNoGreen (ship pushes its pinned tip without
   a green full run of that tree), MutLedgerDrop (a landing may miss its ledger row).
   Two locks: shipPc # "idle" = <repo>.lock is held, from the start of a ship to the end of its deploy.
   Then the release waits for <repo>.apps.lock (building # None = held) with its cd + sweep, while the next ship runs.
   live = the .live marker (written with the green deploy, still under the first lock); shipped = the .shipped marker
   = the base of the next sweep ({prev}, read under the apps lock); swept = the commits some green sweep has covered.
   A release that is no longer live when it looks falls away. An app phase may end red or be killed at any point.
   Mutants: MutAppsOlderMarker (no look at live, no look at the marker: an older release overwrites .shipped),
   MutUnlockBeforeDeploy (the first lock is given back after the push, so deploys can overtake each other). These two
   are definitions, not CONSTANTS, so the cfgs of the older mutants stay as they are; their own cfg replaces them. *)
EXTENDS Integers, FiniteSets

CONSTANTS N, Flaky, MutShipWhileRed, MutPushNoGreen, MutLedgerDrop

MutAppsOlderMarker == FALSE
MutUnlockBeforeDeploy == FALSE

Commits == 0..N
None == -1

VARIABLES tip, kind, bad, ledger, green, red, greenSet, redSet,
          request, shipPc, shipSha, pushed, fixState, culprit,
          live, liveBack, deploying, waiting, building, shipped, swept

apps == <<live, liveBack, deploying, waiting, building, shipped, swept>>
vars == <<tip, kind, bad, ledger, green, red, greenSet, redSet,
          request, shipPc, shipSha, pushed, fixState, culprit,
          live, liveBack, deploying, waiting, building, shipped, swept>>

Kinds == {"base", "land", "fix", "revert"}
FixStates == {"none", "fixing", "fixed", "reverted"}

TypeOK ==
  /\ tip \in Commits
  /\ kind \in [Commits -> Kinds]
  /\ bad \in [Commits -> SUBSET (1..N)]
  /\ ledger \subseteq 1..N
  /\ green \in Commits \cup {None}
  /\ red \in Commits \cup {None}
  /\ greenSet \subseteq Commits /\ redSet \subseteq Commits
  /\ request \in BOOLEAN
  /\ shipPc \in {"idle", "gate", "ci", "ready", "deploy"}
  /\ shipSha \in Commits \cup {None}
  /\ pushed \subseteq Commits
  /\ fixState \in [1..N -> FixStates]
  /\ culprit \in (1..N) \cup {None}
  /\ live \in Commits /\ liveBack \in BOOLEAN /\ shipped \in Commits
  /\ deploying \subseteq Commits /\ waiting \subseteq Commits /\ swept \subseteq Commits
  /\ building \in Commits \cup {None}

Init ==
  /\ tip = 0
  /\ kind = [k \in Commits |-> "base"]
  /\ bad = [k \in Commits |-> {}]
  /\ ledger = {}
  /\ green = 0 /\ greenSet = {0}          \* the base was green once (first daily has something to bisect from)
  /\ red = None /\ redSet = {}
  /\ request = FALSE /\ shipPc = "idle" /\ shipSha = None /\ pushed = {}
  /\ fixState = [c \in 1..N |-> "none"]
  /\ culprit = None
  /\ live = 0 /\ liveBack = FALSE /\ shipped = 0 /\ swept = {0}     \* the base is live, built and swept
  /\ deploying = {} /\ waiting = {} /\ building = None

\* possible full-run results of tree k
Results(k) == IF bad[k] = {} THEN {"green"} ELSE IF Flaky THEN {"green", "red"} ELSE {"red"}

NewCommit(kd, b) ==
  /\ tip < N
  /\ tip' = tip + 1
  /\ kind' = [kind EXCEPT ![tip + 1] = kd]
  /\ bad' = [bad EXCEPT ![tip + 1] = b]

\* autoland lands a card: one ledger row (bundle-ledger add), unless the mutant drops it
Land ==
  \E breaks \in BOOLEAN :
    /\ NewCommit("land", IF breaks THEN bad[tip] \cup {tip + 1} ELSE bad[tip])
    /\ \/ ledger' = ledger \cup {tip + 1}
       \/ MutLedgerDrop /\ ledger' = ledger
    /\ UNCHANGED <<green, red, greenSet, redSet, request, shipPc, shipSha, pushed, fixState, culprit, apps>>

\* the culprit's fix round lands (autoland smoke + judge + land); it may or may not remove the break
FixLand ==
  \E c \in 1..N :
    /\ fixState[c] = "fixing"
    /\ \E works \in BOOLEAN :
         NewCommit("fix", IF works THEN bad[tip] \ {c} ELSE bad[tip])
    /\ ledger' = ledger \cup {tip + 1}
    /\ fixState' = [fixState EXCEPT ![c] = "fixed"]
    /\ UNCHANGED <<green, red, greenSet, redSet, request, shipPc, shipSha, pushed, culprit, apps>>

\* the fix round ends DIDNT: concluded without a commit
FixDidnt ==
  \E c \in 1..N :
    /\ fixState[c] = "fixing"
    /\ fixState' = [fixState EXCEPT ![c] = "fixed"]
    /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, shipPc, shipSha, pushed, culprit, apps>>

\* htim bundle run of tree k (the caller already excluded k = green: BUNDLE-SKIP)
RunAt(k) ==
  \E r \in Results(k) :
    IF r = "green"
    THEN /\ green' = k /\ red' = None /\ greenSet' = greenSet \cup {k} /\ redSet' = redSet
    ELSE /\ red' = k /\ redSet' = redSet \cup {k} /\ UNCHANGED <<green, greenSet>>

\* ship --daily / --idle: full run of the tip; never while a ship holds the repo lock; never pushes
FullRun ==
  /\ shipPc = "idle"
  /\ tip # green                       \* tip tree == green tree: skipped (no ci-local call)
  /\ tip # red                         \* tip tree == red tree: nothing changed, no rerun
  /\ RunAt(tip)
  /\ culprit' = None
  /\ UNCHANGED <<tip, kind, bad, ledger, request, shipPc, shipSha, pushed, fixState, apps>>

FirstBad == {k \in 1..N : green < k /\ k <= red /\ bad[k] # {} /\ \A j \in 1..N : (green < j /\ j < k) => bad[j] = {}}

\* red full run + a green to bisect from: name the culprit landing (only a ledger card has a name)
Bisect ==
  /\ shipPc = "idle"
  /\ red # None /\ green # None /\ culprit = None
  /\ \E k \in FirstBad :
       /\ kind[k] = "land" /\ k \in ledger
       /\ culprit' = k
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, shipPc, shipSha, pushed, fixState, apps>>

\* act on the culprit: first time one fix round; fix concluded and still culprit: revert its merge (+ reopen)
Act ==
  /\ shipPc = "idle"
  /\ culprit # None
  /\ \/ /\ fixState[culprit] = "none"
        /\ fixState' = [fixState EXCEPT ![culprit] = "fixing"]
        /\ UNCHANGED <<tip, kind, bad, ledger>>
     \/ /\ fixState[culprit] = "fixed"
        /\ NewCommit("revert", bad[tip] \ {culprit})
        /\ fixState' = [fixState EXCEPT ![culprit] = "reverted"]
        /\ UNCHANGED ledger
  /\ culprit' = None
  /\ UNCHANGED <<green, red, greenSet, redSet, request, shipPc, shipSha, pushed, apps>>

\* owner says "ship" (owner-capture writes SHIP-REQUEST)
Request ==
  /\ ~request
  /\ request' = TRUE
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, shipPc, shipSha, pushed, fixState, culprit, apps>>

\* MAIN runs ship: the request is consumed at the start of the attempt
ShipStart ==
  /\ request /\ shipPc = "idle"
  /\ request' = FALSE /\ shipPc' = "gate"
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, shipSha, pushed, fixState, culprit, apps>>

\* red marker blocks the ship (SHIP-RED <repo> red); else the ship pins the tip
ShipGate ==
  /\ shipPc = "gate"
  /\ IF red # None /\ ~MutShipWhileRed
     THEN shipPc' = "idle" /\ shipSha' = None
     ELSE shipPc' = "ci" /\ shipSha' = tip
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, pushed, fixState, culprit, apps>>

\* full run of the pinned sha (same tree as green: skipped); red stops the ship
ShipCI ==
  /\ shipPc = "ci"
  /\ IF green = shipSha \/ MutPushNoGreen
     THEN /\ shipPc' = "ready" /\ UNCHANGED <<green, red, greenSet, redSet, shipSha>>
     ELSE \E r \in Results(shipSha) :
            IF r = "green"
            THEN /\ green' = shipSha /\ red' = None /\ greenSet' = greenSet \cup {shipSha} /\ redSet' = redSet
                 /\ shipPc' = "ready" /\ UNCHANGED shipSha
            ELSE /\ red' = shipSha /\ redSet' = redSet \cup {shipSha} /\ UNCHANGED <<green, greenSet>>
                 /\ shipPc' = "idle" /\ shipSha' = None
  /\ UNCHANGED <<tip, kind, bad, ledger, request, pushed, fixState, culprit, apps>>

\* ONE push of the pinned sha, only while the green marker holds that same tree; ghci + deploy follow under the lock
ShipPush ==
  /\ shipPc = "ready"
  /\ green = shipSha \/ MutPushNoGreen
  /\ pushed' = pushed \cup {shipSha}
  /\ IF MutUnlockBeforeDeploy
     THEN shipPc' = "idle" /\ shipSha' = None /\ deploying' = deploying \cup {shipSha}
     ELSE shipPc' = "deploy" /\ UNCHANGED <<shipSha, deploying>>
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, fixState, culprit,
                 live, liveBack, waiting, building, shipped, swept>>

\* commit s goes live: marked at once; its apps wait for the apps lock
GoLive(s) ==
  /\ live' = s /\ liveBack' = (liveBack \/ s < live)
  /\ waiting' = waiting \cup {s}

\* the deploy ends green, or red / killed; only then is the first lock given back
ShipDeploy ==
  /\ shipPc = "deploy"
  /\ GoLive(shipSha) \/ UNCHANGED <<live, liveBack, waiting>>
  /\ shipPc' = "idle" /\ shipSha' = None
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, pushed, fixState, culprit,
                 deploying, building, shipped, swept>>

\* mutant only: a deploy that runs without the first lock
LateDeploy ==
  /\ \E s \in deploying : GoLive(s) /\ deploying' = deploying \ {s}
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, shipPc, shipSha, pushed, fixState,
                 culprit, building, shipped, swept>>

\* a waiting release falls away: a newer one is live (SHIP-APPS replaced by), or it was killed
AppsDrop ==
  /\ \E s \in waiting : waiting' = waiting \ {s}
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, shipPc, shipSha, pushed, fixState,
                 culprit, live, liveBack, deploying, building, shipped, swept>>

\* a waiting release gets the apps lock, in any order (flock is not fair), and is still the live one
AppsStart ==
  /\ building = None
  /\ \E s \in waiting :
       /\ s = live \/ MutAppsOlderMarker
       /\ building' = s /\ waiting' = waiting \ {s}
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, shipPc, shipSha, pushed, fixState,
                 culprit, live, liveBack, deploying, shipped, swept>>

\* cd + sweep end: green sweeps (shipped, building] and marks it; red or killed changes no marker
AppsEnd ==
  /\ building # None
  /\ \/ /\ swept' = swept \cup {k \in Commits : shipped < k /\ k <= building}
        /\ shipped' = IF building < shipped /\ ~MutAppsOlderMarker THEN shipped ELSE building
     \/ UNCHANGED <<swept, shipped>>
  /\ building' = None
  /\ UNCHANGED <<tip, kind, bad, ledger, green, red, greenSet, redSet, request, shipPc, shipSha, pushed, fixState,
                 culprit, live, liveBack, deploying, waiting>>

Next == Land \/ FixLand \/ FixDidnt \/ FullRun \/ Bisect \/ Act \/ Request \/ ShipStart \/ ShipGate \/ ShipCI \/ ShipPush
        \/ ShipDeploy \/ LateDeploy \/ AppsDrop \/ AppsStart \/ AppsEnd

Spec == Init /\ [][Next]_vars

\* ---------------- safety ----------------
\* every pushed tree had its own green full run
PushOnlyGreen == pushed \subseteq greenSet
\* a tree whose full run was red is never pushed (red blocks ship until a green full of a newer tree)
NoPushOfRedTree == pushed \cap redSet = {}
\* every landing (card or fix round) has its ledger row: the bundle counts and bisect names every card
LedgerComplete == \A k \in 1..tip : kind[k] \in {"land", "fix"} => k \in ledger
\* one fix round per culprit, a revert only after it
OneFixThenRevert == \A c \in 1..N : fixState[c] # "none" => (kind[c] = "land" /\ c \in ledger)
\* green and red never name the same tree
GreenRedDisjoint == green = None \/ red = None \/ green # red
\* the web version never goes back to an older commit: deploys end in the order of their pushes
LiveNeverBack == ~liveBack
\* everything up to the marker was in a green sweep: replaced, red and killed releases are never skipped
SweepSkipsNothing == \A k \in 0..shipped : k \in swept
\* the marker never goes back behind a commit that was swept
MarkerNeverBack == \A k \in swept : k <= shipped
\* nothing counts as built and swept before it was live
ShippedWasLive == shipped <= live
=============================================================================
