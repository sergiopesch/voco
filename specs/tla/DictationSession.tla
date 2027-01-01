--------------------------- MODULE DictationSession ---------------------------
(***************************************************************************)
(* One recording at a time in the renderer: the session of                 *)
(* apps/desktop/src/lib/dictationSession.ts, driven by the recorder in     *)
(* dictationRecording.ts, the hook's `toggle` in useDictation.ts and the   *)
(* request handler in App.tsx.                                             *)
(*                                                                         *)
(* Start and Stop are asynchronous.  Start checks its prerequisites before *)
(* it shows "starting", so for a moment only the session knows a           *)
(* recording has begun.  The shortcut toggles; the screen lock, the tray   *)
(* and a browser tab ask for Stop only; a failed microphone cancels, and   *)
(* VOCO ends a recording by itself at its limit.  A press that comes while *)
(* the last words go out asks for the next dictation, which waits for them.*)
(* One that comes just after VOCO ended a recording by itself is the Stop  *)
(* the person no longer needs, and starts nothing.                         *)
(*                                                                         *)
(* Assumed: Rust sends no press while the screen is locked, and the lock   *)
(* reaches the renderer before any press that follows it.                  *)
(***************************************************************************)
EXTENDS Naturals

CONSTANT MaxSessions  \* bounds the model

VARIABLES phase,      \* "idle", "starting", "recording", "error", and
                      \* "stopping" once the person asked, "ending" by itself
          queued,     \* queuedAction: "none", a "stop" asked for while
                      \* starting, or a "start" asked for while stopping
          status,     \* what the store shows: idle, starting, recording, processing, error
          cancelled,  \* cancelledRef: this session was cancelled
          asked,      \* a Stop was asked of this session, and not taken back
          sessions,   \* sessionId
          locked,     \* the screen is locked
          unseen      \* endedByItselfAtMs is less than LATE_STOP_MS ago: VOCO
                      \* ended the last recording by itself, and the person
                      \* can't have seen it

vars == <<phase, queued, status, cancelled, asked, sessions, locked, unseen>>

Active == phase \in {"starting", "recording", "stopping", "ending"}

Init ==
  /\ phase = "idle"
  /\ queued = "none"
  /\ status = "idle"
  /\ cancelled = FALSE
  /\ asked = FALSE
  /\ sessions = 0
  /\ locked = FALSE
  /\ unseen = FALSE

(* startRecording: startSession, with nothing shown yet. *)
Start ==
  /\ phase \in {"idle", "error"}
  /\ sessions < MaxSessions
  /\ phase' = "starting"
  /\ sessions' = sessions + 1
  /\ queued' = "none"
  /\ cancelled' = FALSE
  /\ asked' = FALSE
  /\ unseen' = FALSE
  /\ UNCHANGED <<status, locked>>

(* finishRecording: requestStop, and "processing" shown at once. *)
BeginStop(end) ==
  /\ phase' = end
  /\ status' = "processing"
  /\ queued' = "none"

(* requestToggle for a session that is starting or recording. *)
AskStop ==
  /\ asked' = TRUE
  /\ IF phase = "starting"
     THEN queued' = "stop" /\ UNCHANGED <<phase, status>>
     ELSE BeginStop("stopping")
  /\ UNCHANGED <<cancelled, sessions, unseen>>

(* requestToggle for a session that is starting with a Stop queued: the press
   takes it back.  A Stop from the tray or a tab never does. *)
TakeBackStop ==
  /\ phase = "starting" /\ queued = "stop"
  /\ queued' = "none" /\ asked' = FALSE
  /\ UNCHANGED <<phase, status, cancelled, sessions, locked, unseen>>

(* requestToggle for a session that is stopping, or over with a start that
   waits: each press flips whether the next dictation starts. *)
FlipNextStart ==
  /\ queued' = IF queued = "start" THEN "none" ELSE "start"
  /\ UNCHANGED <<phase, status, cancelled, asked, sessions, locked, unseen>>

(* requestToggle for a session VOCO ends by itself.  The person can't have
   heard yet, so the press is the Stop of that session. *)
StopWhileEnding ==
  /\ phase' = "stopping" /\ asked' = TRUE
  /\ UNCHANGED <<status, queued, cancelled, sessions, locked, unseen>>

(* consumeLateStop, which App.tsx asks before it starts anything: the press is
   the Stop of the recording VOCO has just ended by itself. *)
LateStop ==
  /\ phase = "idle" /\ unseen
  /\ unseen' = FALSE
  /\ UNCHANGED <<phase, queued, status, cancelled, asked, sessions, locked>>

(* LATE_STOP_MS have passed. *)
Seen == unseen /\ unseen' = FALSE
        /\ UNCHANGED <<phase, queued, status, cancelled, asked, sessions, locked>>

(* The shortcut: start, stop, queue a Stop for a start in flight, or a start
   for a Stop in flight. *)
Toggle ==
  /\ ~locked
  /\ \/ queued # "start" /\ ~unseen /\ Start
     \/ LateStop
     \/ phase \in {"starting", "recording"} /\ queued = "none" /\ AskStop /\ UNCHANGED locked
     \/ TakeBackStop
     \/ phase = "stopping" /\ FlipNextStart
     \/ phase = "idle" /\ queued = "start" /\ FlipNextStart
     \/ phase = "ending" /\ StopWhileEnding

(* takeQueuedStart in App.tsx, once the session is over and Rust was told. *)
StartQueued == phase = "idle" /\ queued = "start" /\ Start

(* dropQueuedStart: a Stop from VOCO's menus or the lock, with nothing left
   to stop, takes back the start that waits. *)
DropQueuedStart ==
  /\ queued' = IF queued = "start" THEN "none" ELSE queued
  /\ UNCHANGED <<phase, status, cancelled, asked, sessions, unseen>>

(* The tray's Stop or a tab's: App.tsx counts a session that has begun as
   active even before "starting" is shown, so this Stop is queued, never
   dropped.  With no session, or one already stopping, there is nothing to
   stop but a start that waits. *)
StopOnly ==
  /\ IF phase \in {"starting", "recording"} THEN AskStop ELSE DropQueuedStart
  /\ UNCHANGED locked

(* The screen lock stops a recording as StopOnly does.  A session still
   starting it cancels where it stands, so that start never reaches its
   microphone. *)
Lock ==
  /\ ~locked /\ locked' = TRUE
  /\ IF phase = "starting"
     THEN cancelled' = TRUE /\ UNCHANGED <<phase, queued, status, asked, sessions, unseen>>
     ELSE IF phase = "recording" THEN AskStop ELSE DropQueuedStart

Unlock == locked /\ locked' = FALSE
          /\ UNCHANGED <<phase, queued, status, cancelled, asked, sessions, unseen>>

(* Start's checks passed: "starting" is shown. *)
StartShown ==
  /\ phase = "starting" /\ status \in {"idle", "error"}
  /\ status' = "starting"
  /\ UNCHANGED <<phase, queued, cancelled, asked, sessions, locked, unseen>>

(* The microphone is live: markRecording, then consumeQueuedStop.  Every
   await of a start is followed by assertOutputAllowed, so a cancelled start
   never gets here. *)
StartSucceeds ==
  /\ phase = "starting" /\ status = "starting" /\ ~cancelled
  /\ IF queued = "stop"
     THEN BeginStop("stopping")
     ELSE phase' = "recording" /\ status' = "recording" /\ queued' = "none"
  /\ UNCHANGED <<cancelled, asked, sessions, locked, unseen>>

(* A start that fails ends idle, where it was refused or cancelled with
   nothing recorded, or in error. *)
StartFails ==
  /\ phase = "starting"
  /\ \E end \in {"idle", "error"} : phase' = end /\ status' = end
  /\ queued' = "none"
  /\ UNCHANGED <<cancelled, asked, sessions, locked, unseen>>

(* endRecording: the recording limit (stopAtLimit), or recognition that failed. *)
EndsByItself ==
  /\ phase = "recording" /\ BeginStop("ending")
  /\ UNCHANGED <<cancelled, asked, sessions, locked, unseen>>

(* cancelRecording: a lost microphone or an interrupted capture. *)
Cancel ==
  /\ Active /\ ~cancelled
  /\ cancelled' = TRUE
  /\ IF phase = "recording" THEN BeginStop("ending") ELSE UNCHANGED <<phase, status, queued>>
  /\ UNCHANGED <<asked, sessions, locked, unseen>>

(* refuseQueuedStart: the Stop has to say that words went to the clipboard or
   to Review, or that the microphone sent only silence, or it took so long that
   the microphone would open long after the press, so the start that waits is
   refused, and the notice says so.  A press may still come before the session is
   over. *)
WordsLeft ==
  /\ phase \in {"stopping", "ending"} /\ queued = "start"
  /\ DropQueuedStart /\ UNCHANGED locked

(* Stop finished with nothing new to tell: finalizeIdleState. *)
StopCompletes ==
  /\ phase \in {"stopping", "ending"}
  /\ phase' = "idle" /\ status' = "idle"
  /\ unseen' = (phase = "ending")
  /\ UNCHANGED <<queued, cancelled, asked, sessions, locked>>

(* interruptRecording: the notice refuses the start that waits.  Only setup's
   voice test and Say it end in error. *)
StopInterrupted ==
  /\ phase \in {"stopping", "ending"}
  /\ \E end \in {"idle", "error"} :
       /\ phase' = end /\ status' = end
       /\ unseen' = (phase = "ending" /\ end = "idle")
  /\ queued' = "none"
  /\ UNCHANGED <<cancelled, asked, sessions, locked>>

Next ==
  \/ Toggle \/ StopOnly \/ StartQueued \/ StartShown \/ StartSucceeds \/ StartFails
  \/ Lock \/ Unlock \/ EndsByItself \/ Cancel \/ Seen
  \/ WordsLeft \/ StopCompletes \/ StopInterrupted

Spec ==
  /\ Init /\ [][Next]_vars
  /\ WF_vars(StartShown)
  /\ WF_vars(StartSucceeds \/ StartFails)
  /\ WF_vars(StopCompletes \/ StopInterrupted)
  /\ WF_vars(StartQueued)

-----------------------------------------------------------------------------
TypeOK ==
  /\ phase \in {"idle", "starting", "recording", "stopping", "ending", "error"}
  /\ status \in {"idle", "starting", "recording", "processing", "error"}
  /\ queued \in {"none", "stop", "start"}
  /\ cancelled \in BOOLEAN /\ asked \in BOOLEAN /\ locked \in BOOLEAN
  /\ unseen \in BOOLEAN

(* A Stop waits only for a start in flight. *)
StopQueuedOnlyWhileStarting == queued = "stop" => phase = "starting"

(* A start waits only for a Stop the person asked for, so a press that comes
   as VOCO ends a dictation by itself never starts one. *)
StartQueuedOnlyAfterAStop ==
  queued = "start" => phase \in {"stopping", "idle"} /\ asked

(* Until the person can have seen that VOCO ended a recording by itself, or
   has pressed, nothing starts: the press was the Stop of that recording. *)
NothingStartsUnseen == [][unseen => sessions' = sessions]_vars

(* Nothing is unseen after a Stop the person asked for. *)
UnseenOnlyAfterVocoEndedIt == unseen => phase = "idle" /\ ~asked /\ queued = "none"

(* The store shows the session's phase, but for a start not shown yet. *)
StatusFollowsPhase ==
  /\ status = "recording" <=> phase = "recording"
  /\ status = "processing" <=> phase \in {"stopping", "ending"}
  /\ status = "starting" => phase = "starting"
  /\ phase = "idle" => status = "idle"
  /\ phase = "error" => status = "error"

(* Once a Stop was asked of a session, it never records: asked while it
   started, the Stop runs the moment the microphone is live. *)
AStopNeverLeavesItsSessionRecording == asked => phase # "recording"

(* A cancelled session never records either. *)
ACancelledSessionNeverRecords == cancelled => phase # "recording"

(* Behind the lock nothing records, and nothing waits to. *)
NothingRunsBehindTheLock ==
  locked => /\ phase # "recording" /\ queued # "start"
            /\ phase = "starting" => cancelled

(* And each ends: no session is left starting or stopping for ever. *)
AStopEndsItsSession == (asked /\ Active) ~> (~Active \/ ~asked)
ACancelEndsItsSession == (cancelled /\ Active) ~> ~Active

(* A press while stopping is never forgotten: its dictation starts, unless
   another press, a Stop, the lock or a notice of how the Stop went drops it.
   The bound on sessions ends the model, not a start that waits. *)
AStartNeverWaitsForEver ==
  (queued = "start" /\ sessions < MaxSessions) ~> (queued # "start")
=============================================================================
