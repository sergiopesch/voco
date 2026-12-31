--------------------------- MODULE ShortcutPresses ---------------------------
(***************************************************************************)
(* The `Toggle` calls of the snap's GNOME shortcut: `Presses` in           *)
(* apps/desktop/src-tauri/src/gnome_shortcut.rs.                           *)
(*                                                                         *)
(* GNOME runs the shortcut's command for the chord's press and again for   *)
(* each repeat while it is held, and reports no release.  It can deliver   *)
(* one press twice, at once.  VOCO tells a press from a repeat by GNOME's  *)
(* repeat timing alone here: this is the route where GNOME says nothing    *)
(* of the modifiers, as on GNOME 46.                                       *)
(*                                                                         *)
(* A second press can come just when a held chord's first repeat would.    *)
(* Such a call is left open: a timer, HoldBack later, takes it for a press *)
(* unless another call followed it, since a chord still held repeats again *)
(* an interval later.  With a repeat delay as short as an ordinary press,  *)
(* one that comes at the first repeat's time is that repeat: there the     *)
(* second press is the one that is lost.                                   *)
(*                                                                         *)
(* A first repeat can also come later than that timing allows: a slow      *)
(* command, or a repeat delay changed after VOCO read it.  Timing alone    *)
(* takes it for a press, so it toggles; `Late` lets the model make one.    *)
(*                                                                         *)
(* The model presses a chord, holds it and lets it go, as a person does,   *)
(* and GNOME's keyboard repeat makes the calls.  Time is counted in ticks. *)
(***************************************************************************)
EXTENDS Naturals, Sequences

CONSTANTS Delay,     \* the keyboard's repeat delay
          Interval,  \* its repeat interval
          Margin,    \* REPEAT_MARGIN
          Early,     \* FIRST_REPEAT_EARLY
          Later,     \* FIRST_REPEAT_LATE
          NextLate,  \* NEXT_REPEAT_LATE
          Ordinary,  \* ORDINARY_PRESS
          Jitter,    \* how far a repeat may run early or late
          TimerLate, \* how late the timer of a call left open may run
          Late,      \* how much later than that a press's first repeat may come
          MaxTime, MaxPresses, MaxCalls

Max(a, b) == IF a > b THEN a ELSE b
Min(a, b) == IF a < b THEN a ELSE b
Minus(a, b) == IF a > b THEN a - b ELSE 0

Train == Interval + Margin
\* Repeat::hold_back
HoldBack == Max(Min(Interval + NextLate, Minus(Delay, Margin)), Train)
\* Repeat::first
First(gap, early, afterIt) == gap + early >= Delay /\ gap < Max(Delay, Interval) + afterIt
\* A call at the first repeat's time is that repeat.
Short == Delay < Ordinary

ASSUME /\ Delay \in Nat /\ Interval \in Nat /\ Margin \in Nat /\ Jitter \in Nat
       /\ Early \in Nat /\ Later \in Nat /\ NextLate \in Nat /\ Ordinary \in Nat
       /\ TimerLate \in Nat /\ Late \in Nat
       /\ 0 < Interval /\ Interval <= Delay
       /\ Jitter < Margin /\ Jitter <= Early /\ Jitter < Later
       \* A repeat follows a held chord's first within the hold-back, and the
       \* timer runs before the first repeat of the press it decides, so
       \* Repeat::settles holds.
       /\ Interval + Jitter < HoldBack
       /\ HoldBack + TimerLate + Jitter < Delay

VARIABLES now,
          presses,   \* Presses: Idle, Pressed {at, seen}, Repeating {last}, Unsettled {at}
          key,       \* the chord: "up" or "down"
          due,       \* while down, when GNOME's next repeat is due
          repeats,   \* the calls this hold's repeats made
          twice,     \* GNOME may still deliver this press a second time
          lastCall,  \* the last call's time
          pressed,   \* how often the chord was pressed
          open,      \* what a call left open really was: "none", "press" or "repeat"
          brief,     \* how many holds ended right after their first repeat
          late,      \* how many presses had their first repeat come late
          toggled,   \* how often VOCO toggled
          calls      \* how many calls were made

vars == <<now, presses, key, due, repeats, twice, lastCall, pressed, open, brief,
          late, toggled, calls>>

Idle == [state |-> "Idle", at |-> 0, seen |-> 0]
Pressed(at, seen) == [state |-> "Pressed", at |-> at, seen |-> seen]
Repeating(last) == [state |-> "Repeating", at |-> last, seen |-> last]
Unsettled(at) == [state |-> "Unsettled", at |-> at, seen |-> at]

(* Presses::classify *)
Classify ==
  CASE presses.state = "Idle" -> "Press"
    [] presses.state = "Unsettled" -> "Repeat"
    [] presses.state = "Pressed" ->
         LET gap == now - presses.at IN
         IF now - presses.seen < Train
         THEN IF gap + Margin >= Delay THEN "Repeat" ELSE "SamePress"
         ELSE IF Short /\ First(gap, Margin, Margin) THEN "Repeat"
         ELSE IF First(gap, Early, Later) THEN "Unsettled"
         ELSE "Press"
    [] presses.state = "Repeating" ->
         IF now - presses.at < Max(Minus(Delay, Margin), Train) THEN "Repeat" ELSE "Press"

(* Presses::call, with no word from GNOME on the modifiers.  `was` is what the
   call really is: "press" or "repeat". *)
Call(was) ==
  LET call == Classify IN
  /\ presses' = CASE call = "SamePress" -> Pressed(presses.at, now)
                  [] call = "Repeat" -> Repeating(now)
                  [] call = "Unsettled" -> Unsettled(now)
                  [] OTHER -> Pressed(now, now)
  /\ open' = IF call = "Unsettled" THEN was ELSE "none"
  /\ toggled' = IF call = "Press" THEN toggled + 1 ELSE toggled
  /\ lastCall' = now
  /\ calls' = calls + 1

Init ==
  /\ now = 0
  /\ presses = Idle
  /\ key = "up"
  /\ due = 0
  /\ repeats = 0
  /\ twice = FALSE
  /\ lastCall = 0
  /\ pressed = 0
  /\ open = "none"
  /\ brief = 0
  /\ late = 0
  /\ toggled = 0
  /\ calls = 0

(* When a new press can be told from the calls before it: not at once after
   them, not while one of them is still open, with a short repeat delay not at
   the time of the last one's first repeat, and after a held chord's repeats
   only once those have gone silent. *)
CanPress ==
  CASE presses.state = "Idle" -> TRUE
    [] presses.state = "Pressed" ->
         /\ now - lastCall >= Train
         /\ Short => ~First(now - presses.at, Margin, Margin)
    [] presses.state = "Repeating" -> now - lastCall >= Max(Minus(Delay, Margin), Train)
    [] presses.state = "Unsettled" -> FALSE

PressChord ==
  /\ key = "up"
  /\ pressed < MaxPresses /\ calls < MaxCalls
  /\ CanPress
  /\ key' = "down"
  /\ \E extra \in 0..Late :
       /\ due' = now + Delay + extra
       /\ late' = IF extra > 0 THEN late + 1 ELSE late
  /\ repeats' = 0
  /\ twice' = TRUE
  /\ pressed' = pressed + 1
  /\ Call("press")
  /\ UNCHANGED <<now, brief>>

(* GNOME delivers the same press again, at once: before a repeat could come. *)
DeliverTwice ==
  /\ key = "down" /\ twice
  /\ calls < MaxCalls
  /\ now - presses.at < Train
  /\ now + Margin < presses.at + Delay
  /\ presses.state = "Pressed"
  /\ twice' = FALSE
  /\ Call("press")
  /\ UNCHANGED <<now, key, due, repeats, pressed, brief, late>>

(* GNOME's keyboard repeat, up to Jitter early or late. *)
RepeatChord ==
  /\ key = "down"
  /\ calls < MaxCalls
  /\ now + Jitter >= due
  /\ due' = now + Interval
  /\ repeats' = repeats + 1
  /\ twice' = FALSE
  /\ Call("repeat")
  /\ UNCHANGED <<now, key, pressed, brief, late>>

ReleaseChord ==
  /\ key = "down"
  /\ key' = "up"
  /\ brief' = IF repeats = 1 THEN brief + 1 ELSE brief
  /\ UNCHANGED <<now, presses, due, repeats, twice, lastCall, pressed, open, late, toggled, calls>>

(* Presses::settle: nothing followed the call left open. *)
Timer ==
  /\ presses.state = "Unsettled"
  /\ now >= presses.at + HoldBack
  /\ presses' = Pressed(presses.at, presses.at)
  /\ open' = "none"
  /\ toggled' = toggled + 1
  /\ UNCHANGED <<now, key, due, repeats, twice, lastCall, pressed, brief, late, calls>>

(* Time passes, but never past a repeat that GNOME owes a held chord, nor past
   a timer by more than it may run late. *)
Tick ==
  /\ now < MaxTime
  /\ key = "down" => now < due + Jitter
  /\ presses.state = "Unsettled" => now < presses.at + HoldBack + TimerLate
  /\ now' = now + 1
  /\ UNCHANGED <<presses, key, due, repeats, twice, lastCall, pressed, open, brief, late,
                 toggled, calls>>

Next == PressChord \/ DeliverTwice \/ RepeatChord \/ ReleaseChord \/ Timer \/ Tick

Spec == Init /\ [][Next]_vars

-----------------------------------------------------------------------------
TypeOK ==
  /\ presses.state \in {"Idle", "Pressed", "Repeating", "Unsettled"}
  /\ key \in {"up", "down"}
  /\ open \in {"none", "press", "repeat"}
  /\ presses.state = "Idle" <=> calls = 0
  /\ presses.state = "Unsettled" <=> open # "none"

(* The last call is the one the state remembers. *)
StateMatchesHistory ==
  presses.state # "Idle" => presses.seen = lastCall /\ presses.at <= presses.seen

(* A press still open toggles once its timer has run. *)
Owed == IF open = "press" THEN 1 ELSE 0

(* However long a chord is held, whether or not GNOME delivered its press
   twice, and however soon after the last one it is pressed, each press
   toggles once: with every repeat on time, `late` is 0.  Only a chord let go
   right after its first repeat, before a second could follow, may toggle once
   more: its calls are those of two presses.  With a short repeat delay, where
   that is a press like any other, not even that one does. *)
EveryPressTogglesOnce ==
  /\ pressed + late <= toggled + Owed
  /\ toggled + Owed <= pressed + late + (IF Short THEN 0 ELSE brief)

(* A first repeat that came late may toggle once more, and the train behind
   it never does: a held chord can't toggle for as long as it is held. *)
ALateRepeatTogglesAtMostOnce ==
  /\ pressed <= toggled + Owed
  /\ toggled + Owed <= pressed + late + brief
=============================================================================
