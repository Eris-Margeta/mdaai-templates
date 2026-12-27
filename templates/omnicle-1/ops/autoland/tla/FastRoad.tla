------------------------------ MODULE FastRoad ------------------------------
(* the two roads into the base (bin/main-ops/judge_tier.py --road) and the way back out of it.
   A fast card is merged on a green train and judged after, a strict one is merged only with a GOOD for its head of today.
   A card is a row of parts: part 0 = its own work, part n = its n-th fix. `base` = the parts whose content is in the tree,
   `hist` = the parts whose commits are ancestors of the base. Git merges by history: a plain merge brings only parts that
   are not in `hist`. A take-back is a new commit: the content leaves `base`, the commits stay in `hist`. So the card that
   comes back must undo the take-back first (`mark`), else only its fix arrives. A take-back undoes one merge (`last`).
   A run may end green or red for any tree. F = somebody else's commit that may move the base at any time.
   Mutants: MutPlainMerge (the fixed card is merged without undoing the take-back), MutMarkLost (a restart forgets that it
   has to), MutNoWait (the fixed card does not wait until the take-back is in the base), MutOldBase (the merge does not
   compare the tree), MutTakeBackUnrun (a take-back skips the train), MutStrictFree (nobody asks for the GOOD),
   MutGoodStays (a fix keeps the GOOD of the old head), MutRoadOnce (the road is not decided again after a fix),
   MutSilentCut (no fix card could be cut and nobody is told), MutSilentBack (the same for a refused take-back). *)
EXTENDS Naturals, FiniteSets

CONSTANTS C, F, MaxFix, MutPlainMerge, MutMarkLost, MutNoWait, MutOldBase, MutTakeBackUnrun, MutStrictFree,
          MutGoodStays, MutRoadOnce, MutSilentCut, MutSilentBack

VARIABLES strict, road,         \* cards that touch a strict path; cards the program holds for strict
          st, fixes, tb, mark, last,
          good, bad,            \* what the program holds: 1 + number of the fix that was judged so, 0 = no verdict
          read,                 \* the same as good, but written by the judge only (the rule looks here)
          alarm, base, hist, phase, tr, tk, tree,
          badMerge, unread, returned

cardv == <<strict, road, fixes, mark, good, bad, read, alarm>>
trainv == <<phase, tr, tk, tree>>
histv == <<badMerge, unread, returned>>
vars == <<cardv, st, tb, last, base, hist, trainv, histv>>

Parts(c) == {<<c, k>> : k \in 0..fixes[c]}
AllParts == C \X (0..MaxFix)
Set(f, S, v) == [c \in C |-> IF c \in S THEN v ELSE f[c]]
HasGood(c) == good[c] = fixes[c] + 1

TypeOK ==
  /\ strict \subseteq C /\ road \subseteq C /\ alarm \subseteq C /\ returned \subseteq C
  /\ st \in [C -> {"queue", "train", "merged", "done", "fix", "held"}]
  /\ fixes \in [C -> 0..MaxFix] /\ good \in [C -> 0..MaxFix + 1] /\ bad \in [C -> 0..MaxFix + 1] /\ read \in [C -> 0..MaxFix + 1]
  /\ tb \in [C -> {"no", "queue", "train", "in"}] /\ mark \in [C -> BOOLEAN] /\ last \in [C -> SUBSET AllParts]
  /\ base \subseteq AllParts \cup {F} /\ hist \subseteq AllParts \cup {F} /\ tree \subseteq AllParts \cup {F}
  /\ phase \in {"idle", "run", "green"} /\ tr \subseteq C /\ tk \subseteq C
  /\ badMerge \in BOOLEAN /\ unread \in BOOLEAN

Init ==
  /\ strict \in SUBSET C /\ road = strict /\ st = [c \in C |-> "queue"] /\ fixes = [c \in C |-> 0]
  /\ tb = [c \in C |-> "no"] /\ mark = [c \in C |-> FALSE] /\ last = [c \in C |-> {}]
  /\ good = [c \in C |-> 0] /\ bad = [c \in C |-> 0] /\ read = [c \in C |-> 0] /\ alarm = {} /\ base = {} /\ hist = {}
  /\ phase = "idle" /\ tr = {} /\ tk = {} /\ tree = {} /\ badMerge = FALSE /\ unread = FALSE /\ returned = {}

\* what the merge of card c brings: git skips the commits the base already has, the undo brings their content back
Brings(c) == (Parts(c) \ hist) \cup (IF mark[c] /\ ~MutPlainMerge THEN last[c] ELSE {})
Result(S, T) == (base \ UNION {last[c] : c \in T}) \cup UNION {Brings(c) : c \in S}

Cut ==
  /\ phase = "idle"
  /\ \E S \in SUBSET {c \in C : st[c] = "queue" /\ (tb[c] \in {"no", "in"} \/ MutNoWait)} :
       \E T \in SUBSET {c \in C : tb[c] = "queue"} :
         /\ S \cup T # {} /\ S \cap T = {}
         /\ tr' = S /\ tk' = T /\ tree' = Result(S, T)
         /\ st' = Set(st, S, "train") /\ tb' = Set(tb, T, "train")
  /\ phase' = "run" /\ UNCHANGED <<cardv, last, base, hist, histv>>

Green == phase = "run" /\ phase' = "green" /\ UNCHANGED <<cardv, st, tb, last, base, hist, tr, tk, tree, histv>>

NoTrain == phase' = "idle" /\ tr' = {} /\ tk' = {} /\ tree' = {}

\* a red run, a moved base or a GOOD that is missing: everything goes back; a card may leave for a fix round
Back ==
  /\ phase \in {"run", "green"} /\ NoTrain /\ tb' = Set(tb, tk, "queue")
  /\ \E N \in SUBSET tr : (N = {} \/ phase = "run") /\ st' = [c \in C |->
       IF c \in N THEN "fix" ELSE IF c \in tr THEN "queue" ELSE st[c]]
  /\ UNCHANGED <<cardv, last, base, hist, histv>>

Merge ==
  /\ phase = "green" /\ NoTrain
  /\ MutOldBase \/ Result(tr, tk) = tree
  /\ MutStrictFree \/ \A c \in tr \cap road : HasGood(c)
  /\ base' = Result(tr, tk) /\ hist' = hist \cup UNION {Parts(c) : c \in tr}
  /\ badMerge' = (badMerge \/ base' # tree)
  /\ unread' = (unread \/ \E c \in tr \cap strict : read[c] # fixes[c] + 1)
  /\ returned' = returned \cup {c \in tr : tb[c] = "in"}
  /\ last' = [c \in C |-> IF c \notin tr \/ tb[c] = "queue" THEN last[c]
                        ELSE IF c \in road THEN {} ELSE Brings(c) \ base]
  /\ st' = [c \in C |-> IF c \notin tr THEN st[c] ELSE IF c \in road THEN "done" ELSE "merged"]
  /\ tb' = [c \in C |-> IF c \in tk THEN "in" ELSE IF c \in tr /\ tb[c] = "in" THEN "no" ELSE tb[c]]
  /\ mark' = Set(mark, tr, FALSE)
  /\ UNCHANGED <<strict, road, fixes, good, bad, read, alarm>>

\* a strict card is judged before its merge, beside the train or not
JudgeBefore(c) ==
  /\ c \in road /\ ~HasGood(c)
  /\ \/ /\ st[c] \in {"queue", "train"} /\ good' = [good EXCEPT ![c] = fixes[c] + 1]
        /\ read' = good' /\ UNCHANGED <<st, bad>>
     \/ /\ st[c] = "queue" /\ bad' = [bad EXCEPT ![c] = fixes[c] + 1] /\ st' = [st EXCEPT ![c] = "fix"]
        /\ UNCHANGED <<good, read>>
  /\ UNCHANGED <<strict, road, fixes, mark, alarm, tb, last, base, hist, trainv, histv>>

GoodAfter(c) ==
  /\ st[c] = "merged" /\ st' = [st EXCEPT ![c] = "done"] /\ good' = [good EXCEPT ![c] = fixes[c] + 1]
  /\ read' = good' /\ last' = IF tb[c] = "no" THEN [last EXCEPT ![c] = {}] ELSE last
  /\ UNCHANGED <<strict, road, fixes, mark, bad, alarm, tb, base, hist, trainv, histv>>

BadAfter(c) ==
  /\ st[c] = "merged" /\ bad' = [bad EXCEPT ![c] = fixes[c] + 1]
  /\ \/ /\ st' = [st EXCEPT ![c] = "fix"] /\ UNCHANGED <<tb, mark, alarm>> \* a fix card on top of the base
     \/ /\ st' = [st EXCEPT ![c] = "fix"] /\ tb' = [tb EXCEPT ![c] = "queue"] \* a take-back; the card is fixed beside it
        /\ mark' = [mark EXCEPT ![c] = TRUE] /\ UNCHANGED alarm
     \/ /\ st' = [st EXCEPT ![c] = "held"] /\ UNCHANGED <<tb, mark>> \* neither could be cut
        /\ alarm' = IF MutSilentCut THEN alarm ELSE alarm \cup {c}
  /\ UNCHANGED <<strict, road, fixes, good, read, last, base, hist, trainv, histv>>

\* the take-back conflicts or stays red: the content stays in the base, MAIN is told, the fix goes on top
BackRefused(c) ==
  /\ tb[c] = "queue" /\ tb' = [tb EXCEPT ![c] = "no"] /\ mark' = [mark EXCEPT ![c] = FALSE]
  /\ IF MutSilentBack THEN st' = Set(st, {c}, "held") /\ UNCHANGED alarm ELSE alarm' = alarm \cup {c} /\ UNCHANGED st
  /\ UNCHANGED <<strict, road, fixes, good, bad, read, last, base, hist, trainv, histv>>

\* the take-back is put on the base at once
BackUnrun(c) ==
  /\ MutTakeBackUnrun /\ tb[c] = "queue" /\ tb' = [tb EXCEPT ![c] = "in"]
  /\ base' = base \ last[c] /\ badMerge' = TRUE
  /\ UNCHANGED <<cardv, st, last, hist, trainv, unread, returned>>

\* a fix is a new head: no verdict holds for it, and it may touch a strict path now
FixEnd(c) ==
  /\ st[c] = "fix"
  /\ IF fixes[c] = MaxFix
     THEN st' = [st EXCEPT ![c] = "held"] /\ alarm' = alarm \cup {c}
          /\ UNCHANGED <<strict, road, fixes, good, bad, read>>
     ELSE /\ st' = [st EXCEPT ![c] = "queue"] /\ fixes' = [fixes EXCEPT ![c] = @ + 1] /\ UNCHANGED alarm
          /\ good' = IF MutGoodStays /\ HasGood(c) THEN [good EXCEPT ![c] = @ + 1] ELSE [good EXCEPT ![c] = 0]
          /\ read' = [read EXCEPT ![c] = 0] /\ bad' = [bad EXCEPT ![c] = 0]
          /\ strict' \in {strict, strict \cup {c}} /\ road' = IF MutRoadOnce THEN road ELSE strict'
  /\ UNCHANGED <<mark, tb, last, base, hist, trainv, histv>>

\* --restart builds a new record from the brief; the mark survives because it stands in the brief
Restart(c) ==
  /\ MutMarkLost /\ mark[c] /\ st[c] \in {"fix", "queue"} /\ mark' = [mark EXCEPT ![c] = FALSE]
  /\ UNCHANGED <<strict, road, fixes, good, bad, read, alarm, st, tb, last, base, hist, trainv, histv>>

Foreign ==
  /\ F \notin base /\ base' = base \cup {F} /\ hist' = hist \cup {F}
  /\ UNCHANGED <<cardv, st, tb, last, trainv, histv>>

Next == Cut \/ Green \/ Back \/ Merge \/ Foreign
        \/ \E c \in C : JudgeBefore(c) \/ GoodAfter(c) \/ BadAfter(c) \/ BackRefused(c) \/ BackUnrun(c) \/ FixEnd(c) \/ Restart(c)
Spec == Init /\ [][Next]_vars

MergedRanGreen == ~badMerge
ContentWhole == \A c \in C : st[c] \in {"merged", "done"} => Parts(c) \subseteq base
StrictHasGood == ~unread
\* a bad verdict: a fix card is open or has made a newer head, a take-back is on its way, or MAIN has an alarm
BadAnswered == \A c \in C : bad[c] = fixes[c] + 1 => st[c] = "fix" \/ tb[c] \in {"queue", "train"} \/ c \in alarm
TakenBackIsOut == \A c \in C : tb[c] = "in" => last[c] \cap base = {}
\* reachability probes: must be violated, else the model proves nothing
NeverReturned == returned = {}
NeverUnjudged == \A c \in C : st[c] # "merged"
NeverStrictIn == \A c \in strict : st[c] # "done"
=============================================================================
