----------------------------- MODULE ThreadDoor -----------------------------
(* bin/main-ops/fair-yield hands out the threads of one machine.
   Jobs 1..3 are normal and arrive again and again; job 4 has the priority mark. A job asks (out -> wait), starts when it is
   its turn, and ends or dies; a dead holder's threads come back when somebody looks at the ledger (Clean).
   line = arrival order; first in line = priority mark, then arrival. psi = work waits too long for a processor.
   Mutants: MutNoSum (a job only looks whether any thread is free), MutDead (a dead holder is never cleaned up: the wake-up is
   lost), MutPsiPrio (cpu_psi holds a lone priority job too), MutPass (who fits passes one that lacks threads),
   MutHold (a job that needs more keeps its threads while it waits). *)
EXTENDS Integers, Sequences, FiniteSets

CONSTANTS MutNoSum, MutDead, MutPsiPrio, MutPass, MutHold

VARIABLES st, held, line, psi

vars == <<st, held, line, psi>>

Jobs == 1..4
Prio == {4}
Budget == 8
Need == <<4, 4, 6, 8>>    \* what a job counts
First == <<0, 0, 4, 0>>   \* job 3 starts with 4 and then needs 6 (a tool inside a job: it gives back and asks again)

RECURSIVE Sum(_)
Sum(S) == IF S = {} THEN 0 ELSE LET j == CHOOSE x \in S : TRUE IN held[j] + Sum(S \ {j})
Used == Sum(Jobs)

TypeOK ==
  /\ st \in [Jobs -> {"out", "wait", "run", "dead"}] /\ held \in [Jobs -> 0..Budget] /\ psi \in BOOLEAN

Init ==
  /\ st = [j \in Jobs |-> "out"] /\ held = [j \in Jobs |-> 0] /\ line = <<>> /\ psi = TRUE

Pos(j) == CHOOSE i \in 1..Len(line) : line[i] = j
Before(a, b) == \/ a \in Prio /\ b \notin Prio
                \/ (a \in Prio <=> b \in Prio) /\ Pos(a) < Pos(b)
Waiting == {j \in Jobs : st[j] = "wait"}

Fits(j) == IF MutNoSum THEN Used < Budget ELSE Used - held[j] + Need[j] <= Budget
PsiHolds(j) ==
  psi /\ ~(~MutPsiPrio /\ j \in Prio /\ ~\E k \in Prio \ {j} : st[k] = "run")

Ask(j) ==
  /\ st[j] = "out" /\ st' = [st EXCEPT ![j] = "wait"] /\ line' = Append(line, j) /\ UNCHANGED <<held, psi>>

\* job 3: a small grant first, then it wants more
Small(j) ==
  /\ st[j] = "out" /\ First[j] > 0 /\ Waiting = {} /\ ~psi /\ Used + First[j] <= Budget
  /\ held' = [held EXCEPT ![j] = First[j]] /\ st' = [st EXCEPT ![j] = "run"] /\ UNCHANGED <<line, psi>>
More(j) ==
  /\ st[j] = "run" /\ First[j] > 0 /\ held[j] = First[j]
  /\ held' = [held EXCEPT ![j] = IF MutHold THEN @ ELSE 0]
  /\ st' = [st EXCEPT ![j] = "wait"] /\ line' = Append(line, j) /\ UNCHANGED psi

Start(j) ==
  /\ st[j] = "wait" /\ Fits(j) /\ ~PsiHolds(j)
  /\ MutPass \/ \A k \in Waiting \ {j} : Before(k, j) => PsiHolds(k) \/ (Fits(k) /\ Used + Need[k] + Need[j] <= Budget)
  /\ held' = [held EXCEPT ![j] = Need[j]] /\ st' = [st EXCEPT ![j] = "run"]
  /\ line' = SelectSeq(line, LAMBDA x : x # j) /\ UNCHANGED psi

End(j) ==
  /\ st[j] = "run" /\ st' = [st EXCEPT ![j] = "out"] /\ held' = [held EXCEPT ![j] = 0] /\ UNCHANGED <<line, psi>>
Die(j) == st[j] = "run" /\ st' = [st EXCEPT ![j] = "dead"] /\ UNCHANGED <<held, line, psi>>
Clean(j) ==
  /\ ~MutDead /\ st[j] = "dead" /\ st' = [st EXCEPT ![j] = "out"] /\ held' = [held EXCEPT ![j] = 0]
  /\ UNCHANGED <<line, psi>>
Load == psi' = ~psi /\ UNCHANGED <<st, held, line>>

Next == Load \/ \E j \in Jobs : Ask(j) \/ Small(j) \/ More(j) \/ Start(j) \/ End(j) \/ Die(j) \/ Clean(j)

\* a job ends, the ledger is looked at, whoever may start all the time does so
Fair == \A j \in Jobs : WF_vars(End(j) \/ More(j) \/ Die(j)) /\ WF_vars(Clean(j)) /\ SF_vars(Start(j))
Spec == Init /\ [][Next]_vars /\ Fair

InBudget == Used <= Budget
NobodyWaitsHolding == \A j \in Jobs : st[j] = "wait" => held[j] = 0
PrioStarts == (st[4] = "wait") ~> (st[4] = "run")
NeverPrioRuns == st[4] # "run"
=============================================================================
