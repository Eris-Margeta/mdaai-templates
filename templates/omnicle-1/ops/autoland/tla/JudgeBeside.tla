---------------------------- MODULE JudgeBeside ----------------------------
(* one card of bin/main-ops/autoland whose judge reads beside the check of its tree.
   Head h = the card's h-th commit. The check tests the head it was cut with (runHead); the judge reads the head it was
   started on (judgeHead) and its verdict is recorded for that head (vHead). The branch may move at any time (Commit).
   card: queued -> checking -> judged -> merged; fixing = a fix round, it ends with a new head and a void verdict.
   Mutants (constants): MutAnyHead (a verdict counts whatever head it was given for), MutTipHead (the verdict is recorded
   for the head the branch has when the judge ends), MutNoCheck (GOOD lands without a green tree), MutBadLands (the verdict
   is not read), MutStaleTree (a green run counts whatever head it tested), MutCutBad (a BAD card is still put on a batch),
   MutLateWrite (a red run starts the fix round without stopping the judge). *)
EXTENDS Integers

CONSTANTS N, MutAnyHead, MutTipHead, MutNoCheck, MutBadLands, MutStaleTree, MutCutBad, MutLateWrite

VARIABLES tip, card, runHead, green, judgeHead, verdict, vHead, good, merged, cutBad

vars == <<tip, card, runHead, green, judgeHead, verdict, vHead, good, merged, cutBad>>

\* judgeHead 0 = no judge runs; green 0 = no green tree; good = heads some judge really called GOOD
TypeOK ==
  /\ tip \in 1..N /\ card \in {"queued", "checking", "judged", "merged", "fixing"}
  /\ runHead \in 0..N /\ green \in 0..N /\ judgeHead \in 0..N
  /\ verdict \in {"none", "GOOD", "BAD"} /\ vHead \in 0..N
  /\ good \subseteq 1..N /\ merged \in 0..N /\ cutBad \in BOOLEAN

Init ==
  /\ tip = 1 /\ card = "queued" /\ runHead = 0 /\ green = 0 /\ judgeHead = 0
  /\ verdict = "none" /\ vHead = 0 /\ good = {} /\ merged = 0 /\ cutBad = FALSE

Valid == verdict # "none" /\ (MutAnyHead \/ vHead = tip)

Commit ==
  /\ tip < N /\ card # "merged"
  /\ tip' = tip + 1
  /\ UNCHANGED <<card, runHead, green, judgeHead, verdict, vHead, good, merged, cutBad>>

\* a judge for the head of now; one that reads an older head is stopped, its verdict is void
JudgeStart ==
  /\ card \in {"queued", "checking", "judged"} /\ judgeHead # tip /\ ~Valid
  /\ judgeHead' = tip /\ verdict' = "none" /\ vHead' = 0
  /\ UNCHANGED <<tip, card, runHead, green, good, merged, cutBad>>

JudgeEnd(v) ==
  /\ judgeHead # 0
  /\ verdict' = v /\ vHead' = IF MutTipHead THEN tip ELSE judgeHead
  /\ good' = IF v = "GOOD" THEN good \cup {judgeHead} ELSE good
  /\ judgeHead' = 0
  /\ UNCHANGED <<tip, card, runHead, green, merged, cutBad>>

Bad == Valid /\ verdict = "BAD"

Fix ==
  /\ card' = "fixing" /\ runHead' = 0
  /\ judgeHead' = IF MutLateWrite THEN judgeHead ELSE 0
  /\ UNCHANGED <<tip, green, verdict, vHead, good, merged, cutBad>>

BadLeavesQueue == card = "queued" /\ Bad /\ Fix

Cut ==
  /\ card = "queued" /\ (MutCutBad \/ ~Bad)
  /\ card' = "checking" /\ runHead' = tip /\ cutBad' = (cutBad \/ Bad)
  /\ UNCHANGED <<tip, green, judgeHead, verdict, vHead, good, merged>>

CheckGreen ==
  /\ card = "checking" /\ runHead # 0
  /\ green' = runHead /\ runHead' = 0 /\ card' = "judged"
  /\ UNCHANGED <<tip, judgeHead, verdict, vHead, good, merged, cutBad>>

CheckRed == card = "checking" /\ Fix

BadAfterGreen == card = "judged" /\ Bad /\ Fix

\* the base or the head moved: one more run on the tree of now (regroup)
Again ==
  /\ card = "judged" /\ green # tip /\ ~Bad
  /\ card' = "checking" /\ runHead' = tip
  /\ UNCHANGED <<tip, green, judgeHead, verdict, vHead, good, merged, cutBad>>

FixEnd ==
  /\ card = "fixing" /\ tip < N
  /\ tip' = tip + 1 /\ card' = "queued" /\ verdict' = "none" /\ vHead' = 0
  /\ UNCHANGED <<runHead, green, judgeHead, good, merged, cutBad>>

Merge ==
  /\ \/ card = "judged" /\ (MutStaleTree \/ green = tip)
     \/ MutNoCheck /\ card = "checking"
  /\ \/ Valid /\ verdict = "GOOD"
     \/ MutBadLands /\ Valid
  /\ card' = "merged" /\ merged' = tip
  /\ UNCHANGED <<tip, runHead, green, judgeHead, verdict, vHead, good, cutBad>>

Next ==
  \/ Commit \/ JudgeStart \/ \E v \in {"GOOD", "BAD"} : JudgeEnd(v)
  \/ BadLeavesQueue \/ Cut \/ CheckGreen \/ CheckRed \/ BadAfterGreen \/ Again \/ FixEnd \/ Merge

Spec == Init /\ [][Next]_vars

MergedMeansGood == card = "merged" => merged \in good
MergedMeansGreen == card = "merged" => green = merged
BadNeverCut == ~cutBad
NoJudgeInFixRound == card = "fixing" => judgeHead = 0
\* reachability probe: must be violated, else the model proves nothing
NeverMerged == card # "merged"
=============================================================================
