---------------------------- MODULE UpdateInstall ----------------------------
(***************************************************************************)
(* Install update and the recognition sessions it excludes: `Install` and  *)
(* `Gate` in apps/desktop/src-tauri/src/update_install.rs.                 *)
(*                                                                         *)
(* An install downloads and checks a release and waits for dictation to    *)
(* end, which Cancel still stops, then closes the gate for the system's    *)
(* password prompt and the package manager.  From there nothing cancels it *)
(* and no recognition starts.                                              *)
(* Once the release is installed this VOCO only waits to be replaced.      *)
(***************************************************************************)
EXTENDS Naturals

CONSTANTS MaxInstalls,  \* bounds the model
          Patience      \* refusals for a dictation until DICTATION_WAIT is over

VARIABLES install,    \* Install: "Idle", "Fetching", "Installing", "Installed"
          cancelled,  \* the current install's Cancel was chosen
          accepted,   \* Cancel answered that the install will stop
          session,    \* a recognition session: "none", "fresh" or "stale"
          dictating,  \* the renderer reports dictation
          settling,   \* a session ran within AFTER_DICTATION
          refused,    \* how often a dictation kept this install from the prompt
          installs    \* how many installs have started

vars == <<install, cancelled, accepted, session, dictating, settling, refused, installs>>

Init ==
  /\ install = "Idle"
  /\ cancelled = FALSE
  /\ accepted = FALSE
  /\ session = "none"
  /\ dictating = FALSE
  /\ settling = FALSE
  /\ refused = 0
  /\ installs = 0

(* Gate::begin *)
Begin ==
  /\ install = "Idle"
  /\ installs < MaxInstalls
  /\ ~dictating
  /\ install' = "Fetching"
  /\ cancelled' = FALSE
  /\ accepted' = FALSE
  /\ refused' = 0
  /\ installs' = installs + 1
  /\ UNCHANGED <<session, dictating, settling>>

(* Gate::cancel: accepted only until the password prompt, so while the
   release downloads, is checked or waits for a dictation. *)
Cancel ==
  /\ install = "Fetching"
  /\ cancelled' = TRUE
  /\ accepted' = TRUE
  /\ UNCHANGED <<install, session, dictating, settling, refused, installs>>

(* Gate::abandon: the download failed, the install was cancelled, or it has
   waited for a dictation for as long as it does. *)
Abandon ==
  /\ install = "Fetching"
  /\ install' = "Idle"
  /\ UNCHANGED <<cancelled, accepted, session, dictating, settling, refused, installs>>

(* Gate::close: downloaded and checked, at the password prompt's door.  A
   refusal leaves the install where it is.  close_when_quiet asks again after
   one for a dictation, or for the moment after it, until Patience is over;
   otherwise the code abandons the install, once its download is cleared, and
   the model lets anything come first. *)
Close ==
  /\ install = "Fetching" /\ refused < Patience
  /\ settling' = (settling \/ dictating \/ session = "fresh")
  /\ install' = IF cancelled \/ settling' THEN "Fetching" ELSE "Installing"
  /\ refused' = IF install' = "Fetching" /\ ~cancelled THEN refused + 1 ELSE refused
  /\ UNCHANGED <<cancelled, accepted, session, dictating, installs>>

(* Gate::reopen: the helper failed and VOCO's program on disk is unchanged. *)
HelperFails ==
  /\ install = "Installing"
  /\ install' = "Idle"
  /\ UNCHANGED <<cancelled, accepted, session, dictating, settling, refused, installs>>

(* Gate::installed: the release's files are on disk, the helper having
   installed it or failed after the package manager replaced them. *)
HelperSucceeds ==
  /\ install = "Installing"
  /\ install' = "Installed"
  /\ UNCHANGED <<cancelled, accepted, session, dictating, settling, refused, installs>>

(* Gate::start: a speech `start`, refused at the prompt and after. *)
SessionStarts ==
  /\ install \in {"Idle", "Fetching"}
  /\ session' = "fresh"
  /\ UNCHANGED <<install, cancelled, accepted, dictating, settling, refused, installs>>

(* The renderer reports dictation soon after its session started.  The model
   assumes what FRESH_SESSION is for: the report lags the start by less than
   that, or never comes, the renderer having abandoned the session.  A report
   later than that would find the gate already closed; the restart after an
   install waits for dictation to end for that reason. *)
RendererReports ==
  /\ session = "fresh" /\ ~dictating
  /\ dictating' = TRUE
  /\ UNCHANGED <<install, cancelled, accepted, session, settling, refused, installs>>

(* FRESH_SESSION passes. *)
SessionAges ==
  /\ session = "fresh"
  /\ session' = "stale"
  /\ UNCHANGED <<install, cancelled, accepted, dictating, settling, refused, installs>>

(* Gate::end: the session finished, was cancelled, or failed to start. *)
SessionEnds ==
  /\ session # "none"
  /\ session' = "none"
  /\ dictating' = FALSE
  /\ settling' = TRUE
  /\ UNCHANGED <<install, cancelled, accepted, refused, installs>>

(* AFTER_DICTATION passes: the app has read the last paste. *)
Settles ==
  /\ settling
  /\ settling' = FALSE
  /\ UNCHANGED <<install, cancelled, accepted, session, dictating, refused, installs>>

Next ==
  \/ Begin \/ Cancel \/ Abandon \/ Close \/ HelperFails \/ HelperSucceeds
  \/ SessionStarts \/ RendererReports \/ SessionAges \/ SessionEnds \/ Settles

(* What close_when_quiet and the end of `run` promise: the gate is asked again
   every DICTATION_POLL, and an install that was cancelled or has waited long
   enough is abandoned.  Nothing promises that a dictation ends. *)
Spec ==
  /\ Init /\ [][Next]_vars
  /\ WF_vars(Close)
  /\ WF_vars((cancelled \/ refused = Patience) /\ Abandon)

-----------------------------------------------------------------------------
TypeOK ==
  /\ install \in {"Idle", "Fetching", "Installing", "Installed"}
  /\ session \in {"none", "fresh", "stale"}
  /\ dictating => session # "none"
  /\ settling \in BOOLEAN
  /\ refused \in 0..Patience

(* An install whose Cancel was accepted never reaches the password prompt. *)
AnAcceptedCancelStopsTheInstall ==
  accepted => install \in {"Idle", "Fetching"}

(* The prompt opens only when no session may be running, and from then on
   none starts: a session at the prompt or after it is one the renderer
   abandoned, already stale when the gate closed. *)
NoRecognitionWhileInstalling ==
  install \in {"Installing", "Installed"} => session # "fresh" /\ ~dictating

(* Nor does it take the keyboard from an app that is still reading a
   dictation's last paste. *)
GateClosesOnlyWhenQuiet ==
  [][install = "Fetching" /\ install' = "Installing" =>
       ~cancelled /\ ~dictating /\ session # "fresh" /\ ~settling]_vars

(* A wait for dictation ends, at the prompt or without an install, also when
   the dictation never does. *)
AWaitForDictationEnds == refused > 0 ~> install # "Fetching"

(* Nothing follows an install that succeeded: no other install, and the gate
   never reopens for this process. *)
InstalledIsFinal == [][install = "Installed" => install' = "Installed"]_vars

(* The stages follow each other in one order. *)
StagesInOrder ==
  [][/\ install' = "Installing" => install \in {"Fetching", "Installing"}
     /\ install' = "Installed" => install \in {"Installing", "Installed"}
     /\ install' = "Fetching" => install \in {"Idle", "Fetching"}]_vars
=============================================================================
