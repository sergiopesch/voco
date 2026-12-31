---------------------------- MODULE CommandCalls ----------------------------
(***************************************************************************)
(* The `voco --toggle` calls of a desktop shortcut, outside the snap:      *)
(* `CommandTrain` and `admit_toggle` in                                    *)
(* apps/desktop/src-tauri/src/shortcut_arbitration.rs.                     *)
(*                                                                         *)
(* The desktop runs the command for a key's press and again for each       *)
(* repeat while it is held, and reports no release.  A call within Train   *)
(* of the last is a repeat.  One after Quiet of silence is a press.  One   *)
(* in between is a press or a held key's first repeat: a timer, Train      *)
(* later, takes it for a press unless a repeat followed it.                *)
(*                                                                         *)
(* The same press can reach VOCO by another route too, as when evdev reads *)
(* the keys the desktop binds.  Every route's toggles go through one       *)
(* debounce, `admit_toggle`, which counts a call from when it came, not    *)
(* from when it was taken for a press.                                     *)
(*                                                                         *)
(* Time is counted in ticks.  A timer never fires early and may fire as    *)
(* late as it likes, as a sleeping thread does.                            *)
(***************************************************************************)
EXTENDS Naturals, Sequences

CONSTANTS Train,     \* COMMAND_TRAIN, in ticks
          Quiet,     \* COMMAND_QUIET, in ticks
          Debounce,  \* TOGGLE_DEBOUNCE_MS, in ticks
          MaxTime,   \* bounds the model
          MaxCalls,  \* bounds the model
          MaxOthers  \* bounds the model: toggles another route asks for

ASSUME /\ Train \in Nat /\ Quiet \in Nat /\ Debounce \in Nat
       /\ 0 < Debounce /\ Debounce <= Train /\ Train < Quiet

VARIABLES now,      \* the clock
          train,    \* CommandTrain: Idle, Settled {last}, Unsettled {last, serial}
          timers,   \* timers started and not yet fired: [serial, due]
          calls,    \* history: each call's time and what it was taken for
          toggles,  \* history: how often each call was taken for a press
          others,   \* how often another route asked for a toggle
          admitted  \* history: the toggles let through, each with the time it
                    \* counts from and its call, 0 for another route's.  The
                    \* last one's time is LAST_TOGGLE_MS

vars == <<now, train, timers, calls, toggles, others, admitted>>

Idle == [state |-> "Idle", last |-> 0, serial |-> 0]
Settled(last) == [state |-> "Settled", last |-> last, serial |-> 0]
Unsettled(last, serial) == [state |-> "Unsettled", last |-> last, serial |-> serial]

Init ==
  /\ now = 0
  /\ train = Idle
  /\ timers = {}
  /\ calls = <<>>
  /\ toggles = <<>>
  /\ others = 0
  /\ admitted = <<>>

(* admit_toggle, for a toggle of call n that counts from `at`. *)
Admit(before, at, n) ==
  IF before # <<>> /\ at < before[Len(before)].at + Debounce
  THEN before
  ELSE Append(before, [at |-> at, call |-> n])

(* CommandTrain::call.  A call's serial is its place in the history. *)
Call ==
  /\ Len(calls) < MaxCalls
  /\ LET n    == Len(calls) + 1
         seen == train.state # "Idle"
         gap  == now - train.last
         open == train.state = "Unsettled"
         \* An open call before this one was a press after all.
         earlier == IF open THEN [toggles EXCEPT ![n - 1] = @ + 1] ELSE toggles
         let_in  == IF open THEN Admit(admitted, train.last, n - 1) ELSE admitted
     IN
     IF seen /\ gap < Train THEN
       /\ train' = Settled(now)
       /\ calls' = Append(calls, [at |-> now, kind |-> "Repeat"])
       /\ toggles' = Append(toggles, 0)
       /\ UNCHANGED <<timers, admitted>>
     ELSE IF seen /\ gap < Quiet THEN
       /\ train' = Unsettled(now, n)
       /\ calls' = Append(calls, [at |-> now, kind |-> "Unsettled"])
       /\ toggles' = Append(earlier, 0)
       /\ admitted' = let_in
       /\ timers' = timers \cup {[serial |-> n, due |-> now + Train]}
     ELSE
       /\ train' = Settled(now)
       /\ calls' = Append(calls, [at |-> now, kind |-> "Press"])
       /\ toggles' = Append(earlier, 1)
       /\ admitted' = Admit(let_in, now, n)
       /\ UNCHANGED timers
  /\ UNCHANGED <<now, others>>

(* CommandTrain::timer. *)
Timer(t) ==
  /\ t \in timers
  /\ now >= t.due
  /\ timers' = timers \ {t}
  /\ IF train.state = "Unsettled" /\ train.serial = t.serial
     THEN /\ train' = Settled(train.last)
          /\ toggles' = [toggles EXCEPT ![t.serial] = @ + 1]
          /\ admitted' = Admit(admitted, train.last, t.serial)
     ELSE UNCHANGED <<train, toggles, admitted>>
  /\ UNCHANGED <<now, calls, others>>

(* Evdev, the tray or any route but the command: it toggles at once. *)
Other ==
  /\ others < MaxOthers
  /\ others' = others + 1
  /\ admitted' = Admit(admitted, now, 0)
  /\ UNCHANGED <<now, train, timers, calls, toggles>>

Tick ==
  /\ now < MaxTime
  /\ now' = now + 1
  /\ UNCHANGED <<train, timers, calls, toggles, others, admitted>>

Next == Call \/ Other \/ Tick \/ \E t \in timers : Timer(t)

Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
Indexes == 1..Len(calls)

TypeOK ==
  /\ now \in 0..MaxTime
  /\ train.state \in {"Idle", "Settled", "Unsettled"}
  /\ Len(toggles) = Len(calls)
  /\ \A t \in timers : t.serial \in Indexes
  /\ others \in 0..MaxOthers

(* The three states are the only ones: an open call is always the last. *)
StateMatchesHistory ==
  /\ train.state = "Idle" <=> calls = <<>>
  /\ train.state # "Idle" => train.last = calls[Len(calls)].at
  /\ train.state = "Unsettled" =>
       /\ train.serial = Len(calls)
       /\ calls[Len(calls)].kind = "Unsettled"

Gap(i) == calls[i].at - calls[i - 1].at

(* What each call is taken for depends only on the gap before it. *)
KindOK ==
  \A i \in Indexes :
    calls[i].kind = IF i = 1 THEN "Press"
                    ELSE IF Gap(i) < Train THEN "Repeat"
                    ELSE IF Gap(i) < Quiet THEN "Unsettled"
                    ELSE "Press"

TimerPending(i) == \E t \in timers : t.serial = i

(* Nothing more can change what call i did. *)
Decided(i) == calls[i].kind # "Unsettled" \/ i < Len(calls) \/ ~TimerPending(i)

(* What a decided call did: a press toggles, a repeat doesn't, and a call in
   between toggles unless a repeat followed it. *)
Expected(i) ==
  CASE calls[i].kind = "Press" -> 1
    [] calls[i].kind = "Repeat" -> 0
    [] OTHER -> IF i < Len(calls) /\ Gap(i + 1) < Train THEN 0 ELSE 1

EveryCallDecidedOnce ==
  \A i \in Indexes :
    /\ toggles[i] <= 1
    /\ toggles[i] = IF Decided(i) THEN Expected(i) ELSE 0

RECURSIVE Sum(_)
Sum(s) == IF s = <<>> THEN 0 ELSE Head(s) + Sum(Tail(s))

(* One held key: its press, a first repeat sooner than Quiet, and at least
   one more repeat, each sooner than Train after the last. *)
OneHeldKey ==
  /\ Len(calls) >= 3
  /\ Gap(2) < Quiet
  /\ \A i \in 3..Len(calls) : Gap(i) < Train

(* However long it is held, and however late its timer runs, it toggles once.
   A keyboard that repeats more slowly than Train, or first after Quiet, is
   outside this: each such repeat is taken for a press. *)
HeldKeyTogglesOnce == OneHeldKey => Sum(toggles) = 1

(* Taps: calls Train or more apart, the last one decided. *)
OnlyTaps ==
  /\ \A i \in 2..Len(calls) : Gap(i) >= Train
  /\ \A i \in Indexes : Decided(i)

EveryTapToggles == OnlyTaps => Sum(toggles) = Len(calls)

(* When the press behind a toggle was heard. *)
PressedAt(toggle) == IF toggle.call = 0 THEN toggle.at ELSE calls[toggle.call].at

(* A press two routes report less than Debounce apart toggles once, however
   late its call is taken for a press. *)
OnePressTogglesOnce ==
  \A i \in 2..Len(admitted) :
    PressedAt(admitted[i]) >= PressedAt(admitted[i - 1]) + Debounce

(* The debounce takes nothing from the command alone: a call taken for a
   press toggles unless another route did, less than Debounce before the
   call or while VOCO waited. *)
OnlyAnotherRouteDropsAPress ==
  \A i \in Indexes :
    toggles[i] = 1 =>
      \E j \in 1..Len(admitted) :
        \/ admitted[j].call = i
        \/ admitted[j].call = 0 /\ calls[i].at < admitted[j].at + Debounce
=============================================================================
