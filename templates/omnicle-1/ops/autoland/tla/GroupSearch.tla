---------------------------- MODULE GroupSearch ----------------------------
(* a group of cards on one check run in bin/main-ops/autoland, from the cut to the merge.
   A tree = the set of cards in it (base plus group). A run is green when no guilty card is in its tree.
   A red full run gives names (any names, also wrong ones): the named cards leave for a fix round, a part may leave as a
   searched group, the rest goes back to the queue. Without names the group is searched: `grn` = its green front, `sus` = a
   set that is red on that front, `oth` = cards nothing is known about yet. --requeue-batch (`stop`) ends the search after
   the run that is out. F = a card of somebody else that may move the base at any time.
   Mutants: MutTrustNames (the rest counts as proven once the guilty are named), MutOthersGreen (a red probe proves the cards
   it left out), MutOldBase (the merge does not compare the tree), MutStopLoses (a stopped search forgets its cards),
   MutStopDropsProof (it takes proven cards along), MutStopProves (its cards count as proven). *)
EXTENDS Naturals, FiniteSets

CONSTANTS C, F, MutTrustNames, MutOthersGreen, MutOldBase, MutStopLoses, MutStopDropsProof, MutStopProves

VARIABLES guilty, base, loc, phase, bbase, grn, sus, oth, run, stop, greens, badMerge, lostProof

vars == <<guilty, base, loc, phase, bbase, grn, sus, oth, run, stop, greens, badMerge, lostProof>>

At(l) == {c \in C : loc[c] = l}
Move(S, l) == [c \in C |-> IF c \in S THEN l ELSE loc[c]]
Clean(tree) == tree \cap guilty = {}

TypeOK ==
  /\ guilty \subseteq C /\ base \subseteq C \cup {F} /\ bbase \subseteq C \cup {F}
  /\ loc \in [C -> {"queue", "batch", "proven", "fix", "merged"}]
  /\ phase \in {"idle", "full", "probe", "rest", "plan"}
  /\ grn \subseteq C /\ sus \subseteq C /\ oth \subseteq C /\ run \subseteq C
  /\ stop \in BOOLEAN /\ badMerge \in BOOLEAN /\ lostProof \in BOOLEAN

Init ==
  /\ guilty \in SUBSET C /\ base = {} /\ loc = [c \in C |-> "queue"] /\ phase = "idle" /\ bbase = {}
  /\ grn = {} /\ sus = {} /\ oth = {} /\ run = {} /\ stop = FALSE /\ greens = {}
  /\ badMerge = FALSE /\ lostProof = FALSE

Cut ==
  /\ phase = "idle"
  /\ \E S \in SUBSET At("queue") :
       /\ S # {} /\ run' = S /\ loc' = Move(S, "batch")
  /\ phase' = "full" /\ bbase' = base /\ grn' = {} /\ sus' = {} /\ oth' = {} /\ stop' = FALSE
  /\ UNCHANGED <<guilty, base, greens, badMerge, lostProof>>

\* the tree of the proven cards never ran (the base moved, one of them left): one new run
Regroup ==
  /\ phase = "idle" /\ At("proven") # {} /\ (base \cup At("proven")) \notin greens
  /\ run' = At("proven") /\ loc' = Move(At("proven"), "batch")
  /\ phase' = "full" /\ bbase' = base /\ grn' = {} /\ sus' = {} /\ oth' = {} /\ stop' = FALSE
  /\ UNCHANGED <<guilty, base, greens, badMerge, lostProof>>

Tree == bbase \cup run
Over == phase' = "idle" /\ run' = {} /\ grn' = {} /\ sus' = {} /\ oth' = {} /\ stop' = FALSE

Stop == phase \in {"full", "probe", "rest"} /\ ~stop /\ stop' = TRUE
        /\ UNCHANGED <<guilty, base, loc, phase, bbase, grn, sus, oth, run, greens, badMerge, lostProof>>

\* what the end of a stopped search does with the cards that have no proof; L = where the cards are after the verdict
Requeue(L) ==
  loc' = [c \in C |->
    IF L[c] = "batch" THEN IF MutStopLoses THEN "batch" ELSE IF MutStopProves THEN "proven" ELSE "queue"
    ELSE IF L[c] = "proven" /\ MutStopDropsProof THEN "queue" ELSE L[c]]

Lost(L) == lostProof' = (lostProof \/ \E c \in C : L[c] = "proven" /\ loc'[c] # "proven")

Green ==
  /\ phase \in {"full", "probe", "rest"} /\ Clean(Tree)
  /\ greens' = greens \cup {Tree}
  /\ LET L == Move(run \cap At("batch"), "proven") IN
     IF phase # "probe" THEN Over /\ loc' = L /\ Lost(L)
     ELSE IF stop THEN Over /\ Requeue(L) /\ Lost(L)
     ELSE /\ loc' = L /\ Lost(L) /\ phase' = "plan" /\ run' = {}
          /\ grn' = run /\ sus' = sus \ run /\ UNCHANGED <<oth, stop>>
  /\ UNCHANGED <<guilty, base, bbase, badMerge>>

RedFull ==
  /\ phase = "full" /\ ~Clean(Tree)
  /\ \/ /\ stop /\ Over /\ Requeue(loc) /\ Lost(loc)
     \/ /\ ~stop /\ Cardinality(run) = 1 /\ Over /\ loc' = Move(run, "fix") /\ UNCHANGED lostProof
     \/ /\ ~stop /\ \E N \in SUBSET run :  \* names, right or wrong
             /\ N # {} /\ N # run /\ Over /\ UNCHANGED lostProof
             /\ loc' = [c \in C |-> IF c \in N THEN "fix"
                                    ELSE IF c \in run THEN IF MutTrustNames THEN "proven" ELSE "queue" ELSE loc[c]]
     \/ /\ ~stop /\ Cardinality(run) > 1 \* no names: search
        /\ phase' = "plan" /\ sus' = run /\ run' = {} /\ UNCHANGED <<loc, grn, oth, stop, lostProof>>
  /\ UNCHANGED <<guilty, base, bbase, greens, badMerge>>

RedSearch ==
  /\ phase \in {"probe", "rest"} /\ ~Clean(Tree)
  /\ LET left == IF phase = "probe" THEN sus \ run ELSE {}
         L == IF MutOthersGreen THEN Move(left, "proven") ELSE loc IN
     IF stop THEN Over /\ Requeue(L) /\ Lost(L)
     ELSE /\ phase' = "plan" /\ run' = {} /\ loc' = L /\ UNCHANGED <<grn, stop, lostProof>>
          /\ sus' = (IF phase = "probe" THEN sus ELSE oth) \cap run
          /\ oth' = IF phase = "probe" THEN oth \cup left ELSE {}
  /\ UNCHANGED <<guilty, base, bbase, greens, badMerge>>

\* the next run of a search; one suspect left on a green front = the culprit
Plan ==
  /\ phase = "plan"
  /\ \/ /\ Cardinality(sus) > 1
        /\ \E P \in SUBSET sus : P # {} /\ P # sus /\ run' = grn \cup P
        /\ phase' = "probe" /\ UNCHANGED <<loc, sus, oth, grn, stop>>
     \/ /\ Cardinality(sus) = 1 /\ loc' = Move(sus, "fix")
        /\ IF oth = {} THEN Over
           ELSE phase' = "rest" /\ run' = grn \cup oth /\ sus' = {} /\ UNCHANGED <<grn, oth, stop>>
  /\ UNCHANGED <<guilty, base, bbase, greens, badMerge, lostProof>>

\* a fix round cures the card or finds nothing; the card is checked again either way
FixEnd ==
  /\ \E c \in At("fix") : loc' = Move({c}, "queue") /\ guilty' \in {guilty, guilty \ {c}}
  /\ greens' = {}  \* new heads: old trees say nothing about the cards of today
  /\ phase = "idle" /\ At("proven") = {}
  /\ UNCHANGED <<base, phase, bbase, grn, sus, oth, run, stop, badMerge, lostProof>>

Merge ==
  /\ At("proven") # {}
  /\ MutOldBase \/ (base \cup At("proven")) \in greens
  /\ base' = base \cup At("proven") /\ loc' = Move(At("proven"), "merged")
  /\ badMerge' = (badMerge \/ (base \cup At("proven")) \notin greens)
  /\ UNCHANGED <<guilty, phase, bbase, grn, sus, oth, run, stop, greens, lostProof>>

Foreign ==
  /\ F \notin base /\ base' = base \cup {F}
  /\ UNCHANGED <<guilty, loc, phase, bbase, grn, sus, oth, run, stop, greens, badMerge, lostProof>>

Next == Cut \/ Regroup \/ Stop \/ Green \/ RedFull \/ RedSearch \/ Plan \/ FixEnd \/ Merge \/ Foreign
Spec == Init /\ [][Next]_vars

MergedRanGreen == ~badMerge
NoGuiltyMerged == Clean(base)
NoCardLost == phase = "idle" => At("batch") = {}
ProofKept == ~lostProof
\* a card counts as proven only from a green run it was in (the merge compares the tree on top of that)
ProvenRanGreen == \A c \in At("proven") : \E t \in greens : c \in t
CulpritIsGuilty == phase = "plan" /\ Cardinality(sus) = 1 => ~Clean(bbase \cup grn \cup sus)
\* reachability probes: must be violated, else the model proves nothing
NeverAllMerged == \E c \in C : loc[c] # "merged"
NeverSearched == phase # "rest"
=============================================================================
