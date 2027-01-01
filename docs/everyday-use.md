# Everyday use

This guide covers dictating, VOCO's controls, Review and what VOCO keeps on
your computer. To set VOCO up, see [Install VOCO](install.md).

## Dictate

1. Click where you want the text.
2. Press `Super+X` and wait until VOCO shows **Listening**. Super is the key
   with the Windows or logo symbol.
3. Speak. Your words appear a phrase at a time, with punctuation and capital
   letters.
4. Press `Super+X` again to finish. VOCO types the last words, which takes up
   to a second.

You can also start and stop from the tray menu. The GNOME panel replaces the
tray icon and can stop a dictation, but you start with the shortcut. If a VOCO
window is open when you press the shortcut, VOCO hides it instead of starting.
Click in your app and press the shortcut again. In an X11 session the small
window that VOCO's launcher opens closes as you press the shortcut, so there
VOCO starts at once and types in the app you used before.

You can press the shortcut again while VOCO still types your last words. The
next dictation starts as soon as they are in, so wait for **Listening** before
you speak. Another press before then takes it back. If VOCO tells you that those
words went to the clipboard or to [Review](#review), that the dictation was
interrupted or that it heard nothing, it doesn't start the next one: see to your
words or your microphone, then press the shortcut again. Nor does it when the last words took more than 10 seconds, as
they can while the speech model [still loads](#limits). A notification says so.

When VOCO ends a dictation by itself, at its time limit or because something
went wrong, a press while it still types your last words, or within a second and
a half after them, counts as your stop. VOCO then starts nothing and shows
**Dictation had already stopped**. Press the shortcut again to start.

Locking your screen stops a dictation, and VOCO shows **Dictation stopped**.
Words it hadn't typed go to the clipboard, as when you stop. While the screen
is locked, the shortcut doesn't start VOCO. Switching to another user or to a
text console does the same. That holds on GNOME, KDE Plasma,
Xfce, Cinnamon and MATE. The Xfce, Cinnamon and MATE lock screens empty the clipboard
when they ask for your password, so there the words VOCO hadn't typed are gone,
and a word or two said in the moment the lock screen appears can still land in
it. With the `.deb` and RPM it also holds for the lockers people start
themselves, such as swaylock, hyprlock, i3lock and slock: VOCO stops within a
second of the lock. VOCO can't
see every screen locker, and from the snap it sees none of those and none of
the Xfce, Cinnamon and MATE ones: stop dictation before you lock there, or
VOCO keeps listening, and what you say is typed into the lock screen or lost
behind it. If you start VOCO over SSH rather than from the desktop, it can't
always tell which desktop it is on, so it starts nothing while any desktop it
could be on is locked, and tells you so. The
[platform notes](platform/README.md#known-limits) list the
lockers VOCO sees, with a lock script for any other.

## Where your words go

VOCO pastes each phrase into the window that has keyboard focus. It puts the
phrase on the clipboard and the primary selection, then presses Shift+Insert.

- Text follows focus. If you switch windows while you speak, the next phrase
  goes to the new window.
- In a spreadsheet, open the cell for editing first, with F2 or a double-click.
  In a cell that is only selected, each phrase replaces the one before it.
- You can use the keyboard while VOCO types. On GNOME with the VOCO panel, unless
  the Orca screen reader runs, and in an X11 session your keys stay as you type
  them. Elsewhere on Wayland a letter
  you type just as a phrase arrives can come out as a capital, because VOCO holds
  Shift for that moment, and Super+L may
  [not lock the screen](troubleshooting.md#superl-doesnt-lock-the-screen-while-voco-types).
- In an X11 session, and on GNOME with the VOCO panel, your words wait while no
  app has the keyboard, as before the first window opens or after the last one
  closes. After about 3 seconds VOCO
  shows **VOCO is waiting to type**. The words go to the next window that gets the
  keyboard. If you stop first, or your microphone fails, VOCO copies what still
  waits. The desktop counts as no app, and a text box on it, such as a note or a
  file's new name, may get no words: stop, then press Shift+Insert or Ctrl+V
  there. In an X11 session with no window open, a launcher such as rofi or dmenu
  may get no words either.
- While you speak, the last letter waits for your next words, and appears on
  its own when you pause for about a second. Each paste ends inside your words,
  so browser address bars, which strip the spaces at the edges of a paste, keep
  every space, and rich-text fields get an ordinary space between words. After
  a pause the next space is pasted on its own, which a rich-text field can make
  a no-break space: at most one for each pause.
- When a dictation ends a sentence and VOCO typed all of it, Stop adds one
  space after it, so your next dictation or typing starts apart, as in "…
  friend. Go do you hear? ". Rich-text fields may keep that space as a no-break
  space.
- Dictation replaces what you copied last. The clipboard keeps the last piece
  VOCO pasted, often the space after a sentence, and clipboard managers may keep
  copies.
- VOCO never presses Enter. It turns line breaks and tabs into spaces, so a
  phrase can't run a terminal command. Read terminal text before you press
  Enter.
- Don't dictate while a terminal program is waiting for an answer, such as a
  coding agent's permission prompt. The terminal passes your words to the
  program, and unless the program turns on bracketed paste, it reads them as
  typed keys: a phrase that starts with "y" or a digit can answer the prompt.
  Some prompts take a short paste as an answer even with bracketed paste on.

### If a paste fails

VOCO shows **VOCO stopped typing** and keeps listening. When you stop, or your
microphone fails, it copies the words it didn't type to the clipboard and shows
**Dictation copied to clipboard**. Some words may already be in the field, so
check it first, then press Shift+Insert or Ctrl+V. If the copy also fails,
VOCO saves the text in [Review](#review) and shows **Dictation saved in Review**.

If an app is busy, VOCO waits for it. When no app has taken a phrase after
about 3 seconds, VOCO shows **VOCO is waiting to type** and holds back your next
words until an app takes that phrase. What to do depends on why:

- **The app hangs:** wait. The phrase appears once the app responds, and VOCO
  types the rest after it. If you paste the phrase while the app hangs, it
  appears twice. Paste it only if the app responds without it, as the foot and
  kitty terminals can on KDE Plasma if you switch to another window meanwhile.
- **You weren't in a text field:** click in one and press Shift+Insert or Ctrl+V.
  VOCO types the rest after the phrase. Clicking alone isn't enough, because
  VOCO never types a phrase again by itself.

If you stop first, or your microphone fails, VOCO copies the phrase and all the
words after it to the clipboard and shows **Dictation copied to clipboard**. The
same two rules apply.
If you copy something else while VOCO waits, your words wait until you stop.
Until you paste them they are only on the clipboard, so copying something else
after you stop, or dictating again, replaces them, even if the app was only busy.
Quitting VOCO leaves them there, but if VOCO crashes on KDE Plasma, Sway,
Hyprland or a similar desktop, they may be gone.

On GNOME, a menu of the top bar, a dialog of GNOME's own or the overview takes
the keyboard while it's open. With [VOCO's panel](install.md#gnome-panel) turned
on, your words wait and go into your text field once you close it. After about 3
seconds VOCO shows **VOCO is waiting to type** and says what to close. Your
shortcut still stops VOCO while one of them is open, and so does a click on the
panel, except in a dialog; VOCO then copies the words to the clipboard instead.
On Wayland you can start with a menu open too, but not in a dialog, which may ask
for a password. Without the panel, words said then can be lost, so close the menu
before you go on.

In an X11 session, such as Xfce's or MATE's, an open menu of an app, a panel or a
window gets what VOCO types too. Your words wait for it in the same way, and your
shortcut still stops VOCO, but with most menus it starts nothing until you close
them. VOCO can't see Cinnamon's own menus, those of apps built with GTK 4, or a
menu that an app draws inside its window: close them before you go on, or the
words you say can be lost.

With a clipboard manager running, and on a few less common Wayland desktops,
VOCO often can't tell whether an app took a phrase. It may then go on typing and
show nothing, so an app that hangs can miss words, and so can a dictation with
no text field in use. Check that your words appear as you speak. Klipper, which
comes with KDE Plasma, doesn't get in the way.

## Controls

| Control | What it does |
| --- | --- |
| Shortcut | Starts and stops dictation. It is `Super+X` unless you changed it; a setup from before `Super+X` became the default keeps its shortcut. |
| Tray menu | Open the tray icon's menu for **Open VOCO**, **Start dictation** or **Stop dictation**, **Settings**, **Review**, **Change shortcut** and **Quit VOCO**. |
| GNOME panel | Seven bars move with your voice. Click to stop while you dictate, or to open Settings. |
| GNOME panel menu | Right-click or middle-click the panel, or press Menu or Shift+F10 on it, for **Settings**, **Review**, **Stop dictation** and **Quit VOCO**. |
| Popover | Shows VOCO's status, your shortcut and your microphone, with **Help** and **Hide to tray**, and **Review** while words wait there. |

On GNOME the tray icon needs an AppIndicator extension. Ubuntu includes one;
Debian 13 and Fedora 44 don't turn one on, so there the GNOME panel is VOCO's
place in the top bar.

Settings has five pages: **Settings** for your microphone, spelling and
[whether VOCO starts when you sign in](#start-when-you-sign-in), **My words**,
**Shortcut**, **Updates** and **Help**, which has setup steps and runtime checks. Opening
VOCO from your app menu shows the popover, even when VOCO wasn't running, except
while you dictate. Started from a terminal or by your desktop's startup apps,
VOCO stays in the tray. To quit, choose **Quit VOCO** in the tray or panel
menu; the panel offers it only while you aren't dictating. If your desktop shows
neither, run `pkill -x voco`.

## Microphone

VOCO uses your system's default microphone unless you choose another on the
**Settings** page.

- **Wayland, and X11 with PipeWire:** choose from **Microphone**. Until you
  choose, it shows **System default (current device)**, which follows your
  system setting: each dictation records from the input that is your system's
  default when it starts, so a headset you connect later is used once your
  system switches to it. A microphone you choose stays until you quit VOCO or
  it is disconnected. The next time it listens, VOCO then uses the system
  default and shows **Microphone changed**. If VOCO can't verify the input, it
  stops before recording and asks you to choose it again. **Refresh devices**
  updates the list, and **Retry capture setup** checks microphone access again.
- **X11 with PulseAudio itself:** VOCO's window records there, and Settings
  shows **Input device** instead. Until you choose, VOCO records from your
  system's default input, as long as the list offers it; virtual inputs
  aren't offered. **Test microphone** opens a sound check with a live level,
  which closes when the screen locks.
  If the chosen microphone is missing, VOCO uses the system default and shows
  **Microphone changed**.

The supported systems run PipeWire, whose PulseAudio service VOCO records
from. `pactl info` shows `Server Name: PulseAudio (on PipeWire …)` there.

VOCO has no volume control, so set the input level in your system's sound
settings. If the microphone disconnects or stops sending audio while you
dictate, VOCO stops, copies the words it hadn't typed yet to the clipboard and
tells you. A muted microphone only sends silence, so VOCO keeps listening and
says **VOCO heard nothing** once you stop.

Where VOCO's window records, on X11 with PulseAudio itself, VOCO can miss a
microphone that disconnects or a sound server that stops: your system may go on
with another input, or with silence. A microphone your system reports as muted
ends the dictation there after three seconds.

## Spelling

VOCO writes British spelling unless you choose otherwise, at setup or on the
**Settings** page: **British English** (colour, organise, travelling),
**American English** (color, organize, traveling) or **Leave spelling as
recognised**, the recognizer's own mix. A change applies from your next
dictation.

- Only words spelled one way in each variety change. Words whose spelling
  depends on meaning stay as recognised, such as program, check, practice,
  licence, kerb, storey and gray. American English still turns cheque into
  check, tyre into tire and metre into meter, because American spells each of
  them one way in every meaning.
- Names stay too. A word with a capital letter never changes, because it may
  be a name, so Pearl Harbor stays. That includes the first word of a sentence:
  a sentence that starts with "Color" keeps that spelling.
- Words that sound different in each variety stay as you said them, such as
  aluminium, maths and learnt.
- VOCO pastes a word only once its spelling can't change, so the end of a word
  such as "recognise" can appear a moment after the rest. The most common words,
  such as a, he, must and will, never wait. For that, a few rare words keep the
  recognizer's spelling: British English leaves hemoglobin and the other hem-
  words, mustache and willful as recognised, and American English leaves
  aetiology and callisthenics.

## Start when you sign in

Once setup is complete, VOCO starts when you sign in, without opening a window,
so your shortcut works straight away. To open VOCO yourself instead, turn off
**Start VOCO when you sign in** on the **Settings** page.

While the switch is on, VOCO keeps one startup entry,
`~/.config/autostart/voco-login.desktop`. It removes the entry when you turn the
switch off, and until setup is complete again after **Run setup again** or a
reset. The snap keeps its entry in `~/snap/voco/current/.config/autostart`,
where snapd finds it. A VOCO built from source has no switch and never starts
at login.

GNOME, KDE Plasma and other desktops that run startup apps start VOCO from the
entry. Sway and Hyprland run no startup apps, so there VOCO shows no switch:
setup's last screen and the **Settings** page give the line to add to their
configuration instead. It is `exec voco` in Sway; in Hyprland
`exec-once = voco` in `hyprland.conf`, or
`hl.on("hyprland.start", function () hl.exec_cmd("voco") end)` in
`hyprland.lua`. Where a session manager such as uwsm runs startup apps for
them, VOCO keeps its switch.

## My words

On the **My words** page, list the names and words you want VOCO to write your
way. Add each one as you want it written, with its capitals and accents, up to
three on a letter. The list holds up to 100 entries of up to four words each,
and a change applies from your next dictation. Setup offers the full name on your account as the first
one, after the voice test; you can change it, add more, or skip it.

- VOCO listens out for the words on your list and writes each one as listed,
  whether it hears "git hub", "Github" or "GitHub". It joins letters you spell
  out, so "G T K" becomes GTK, and it writes the accents you typed, so "Zoe"
  becomes Zoë.
- The small words every sentence uses stay as you said them. With Isa on your
  list, "this is a test" keeps its "is a", and with Justin, "just in time" stays
  too. So does "stand up", even when you mean the standup on your list. To have
  VOCO join the two every time, teach it with [Say it](#say-it). Only in, on, up
  and the like join a word after them: with Onboard on your list, "on board"
  becomes Onboard.
- Other everyday words that spell an entry are written as listed, even when you
  mean the words: "one note" becomes OneNote. A capital inside an entry does the
  same for a small word beside another one, so "we work" becomes WeWork, but not
  for small words alone: with ToDo on your list, "to do" stays.
- Type an ordinary word in lower case, like "router", so it keeps its usual
  capitals. VOCO still capitalises it at the start of a sentence.
- A word that sounds exactly like another, such as Stephen and Steven, can still
  come out as the other, and so can a word VOCO hears as a different one.
- Spelling never changes a word on your list.
- A word that might still become part of a listed name waits for the next word,
  so with New Zealand on your list, "New" appears once the next word does.
- The list stays in your settings file on this computer. VOCO never logs it or
  sends it anywhere. If you edit the file yourself and the list has more than
  100 entries, VOCO uses 100 of them, and the page shows the first 100 with
  how many there are.

### Say it

Choose **Say it** beside a word and say it the way you usually do. VOCO stops
listening when you stop speaking, or when you choose **Done** or press your
shortcut, and shows what it heard. It shows it only in its own window: nothing
is typed or copied, and your spelling choice doesn't apply.

- **VOCO writes** with your word means dictation writes it as listed.
- If VOCO heard something else, choose **Teach VOCO**. From then on VOCO writes
  your word wherever it hears that version. When only one word of a longer entry
  came out wrong, VOCO learns that word, so it's fixed when you say it on its
  own too. Say it again to check: VOCO may hear a word differently another time,
  and you can teach it each version.
- If what VOCO heard is made only of everyday words, such as "tiger" for Tadhg
  or "stand up" for standup, VOCO asks you to say it again first: teaching it
  would change those words every time you say them. **Teach anyway** teaches it.
- VOCO keeps up to five versions of each word, under **Heard as**. Choose ×
  beside one to forget it. Removing a word removes its versions.
- VOCO can't learn a version that is one of your other words, or another
  word's version.
- The versions VOCO learns stay in your settings file with the list.

## Shortcut

To change the shortcut, choose **Change shortcut** in the tray menu, then
**Super+X**, **Alt+D**, **Alt+Shift+D** or **Custom shortcut…**. On the
**Shortcut** page, choose **Change shortcut** and press the keys you want:
VOCO saves them at once. A shortcut needs Alt, Ctrl or Super plus another key.
To type a shortcut instead, press Esc, type it and choose **Apply shortcut**;
**Record keys** records again.
Recording names the key you press rather than the symbol it types, so
Ctrl+Shift+1 records as `Ctrl+Shift+1`, and a letter on a non-Latin layout as
its Latin key. Accented letters such as Ü, and the Turkish ı and İ, can't be
part of a shortcut, but one on a number key, such as the French é, records as
the number. Some symbols record as the letter a US keyboard has on their key:
French Ctrl+Shift+? becomes `Ctrl+Shift+M`, which is then your own M key, so
choose another key instead. A number pad key records as itself, such as
`Ctrl+Numpad7`, with Num Lock on or off; the snap on GNOME Wayland can't use one,
and says so. Keys your desktop already uses for something else, such as Super+L,
don't reach VOCO, so they can't be recorded. In an X11 session VOCO says when your
desktop or another program holds the shortcut you typed, and keeps your earlier
one.
If your saved shortcut isn't valid, VOCO sets it back to `Super+X` and shows
**Shortcut reset**. VOCO never changes a valid shortcut you saved.

In the snap on GNOME, GNOME's keyboard shortcuts keep the shortcut for VOCO:
setup adds an entry named VOCO, and a change in VOCO moves it at once, with
nothing to confirm. You can see it in GNOME's **Settings** → **Keyboard** →
**View and Customize Shortcuts** → **Custom Shortcuts**, and a change you make
there shows in VOCO too. If you change the shortcut in an X11 session, where
VOCO holds it by itself, the entry goes, and comes back with the new keys the
next time VOCO starts in a Wayland session. When another of GNOME's shortcuts
already uses the keys, VOCO says which and keeps your earlier shortcut. If you
remove VOCO's entry there, the **Shortcut** page says so and offers **Add** with
your shortcut.

`Super+X` is the default because a shortcut made of Alt and a letter can lose
words: when GNOME keeps the letter from your app, the app sees Alt pressed and
released on its own, and Firefox, Thunderbird, LibreOffice and VS Code then open
their menu bar, which takes the pastes that follow. If you chose `Alt+D` or
`Alt+Shift+D` and words go missing in those apps, switch to `Super+X`; see
[Words go missing in Firefox, Thunderbird, LibreOffice or VS Code](troubleshooting.md#words-go-missing-in-firefox-thunderbird-libreoffice-or-vs-code).

| Desktop | How the shortcut reaches VOCO |
| --- | --- |
| X11 | VOCO registers the shortcut with the desktop. With more than one keyboard layout, the shortcut is the key that types its letter in the layout you are using, and it moves when you switch. If none of your layouts has the letter, it is that letter's key on a US keyboard. On a Turkish keyboard, `Ctrl+Alt+I` is the i key, and `Ctrl+Shift+I` the ı key, which types I with Shift. |
| GNOME 46, 48, 50 or 51 on Wayland | The [VOCO panel](install.md#gnome-panel) handles a `Super+X`, `Alt+D` or `Alt+Shift+D` shortcut and keeps it from the app you are typing in. |
| Other Wayland desktops | Bind a key to `voco --toggle`, as described in [Wayland compositor shortcuts](install.md#wayland-compositor-shortcuts). |

On Wayland without the panel, VOCO can still watch for `Super+X`, `Alt+D` and
`Alt+Shift+D` if your account can read keyboard devices, but the key press also
reaches your app. See
[The shortcut also reaches your app, or does nothing](troubleshooting.md#the-shortcut-also-reaches-your-app-or-does-nothing)
for fixes.

## Browser fields

With the optional [Chromium extension](install.md#chromium-extension), VOCO
writes straight into one text field in Google Chrome or Chromium instead of
pasting.

1. Click the extension's toolbar button in the tab. Do this again whenever the
   tab loads another page.
2. Click in a text field and press `Alt+Shift+V`.
3. Speak, then press `Alt+Shift+V` again to finish. Wait until your last words
   are in before you press it for the next dictation: a press before then starts
   nothing.

It works in multi-line text boxes and in text, search, URL and phone number
fields on the main page, with no text selected. It rejects password, one-time
code and card fields, rich text editors, fields inside frames and incognito
tabs.

If focus leaves the field, VOCO stops writing into it but keeps listening. At
Stop, it copies any words the field didn't take to the clipboard. Closing the
tab or loading another page stops dictation. On sites that change page without
loading a new one, the extension stays on, but a new address stops dictation
unless your field still has the keyboard and text in it. Browser undo may not
remove dictated text. To turn the extension off for the tab, click its toolbar
button again.

## Review

Review keeps text that didn't reach your app: a dictation that was running when
VOCO closed, or one VOCO could neither paste nor copy. VOCO can close during a
dictation because it crashed, or because you quit it, signed out or shut down
before you stopped dictating. The next time it starts, it shows **Dictation
saved in Review**. If an update of the snap goes in while you dictate and VOCO
can't type any more, it stops listening, keeps what you said there and shows
**VOCO was updated**: quit it and open it again.

While something waits there, VOCO's own window offers **Review** at the top. On
every desktop, opening VOCO from your app menu shows that window, and so does
`voco` in a terminal while VOCO runs. If no window opens, VOCO had only just
started: open it once more. The tray menu and the GNOME panel menu have
**Review** too, and so does **Help**, under **My words are not appearing**. VOCO
shows none of your words until you choose it.

Each **Interrupted dictation** has **Copy transcript** and **Discard**, and some of
its words may already be in your app. VOCO keeps the five most recent entries
until you discard them.

## What VOCO keeps

| Location | Contents |
| --- | --- |
| `~/.config/voco/` | Settings and a copy of them, the last update check, and a backup of old settings if you reset them |
| `~/.config/autostart/voco-login.desktop` | The entry that starts VOCO when you sign in, while that's on |
| `~/.local/state/voco/crash-recovery/` | A copy of the text while you dictate, deleted when the dictation ends normally and kept for Review when VOCO closes first, and Review entries |
| `~/.local/state/voco/` | Diagnostic logs, only if you turn them on (see [Performance logs](troubleshooting.md#performance-logs)) |
| `~/.local/share/com.sergiopesch.voco/` | Data and cache for VOCO's window |

The snap keeps the same files in its own folder, `~/snap/voco`: for example,
its settings are in `~/snap/voco/current/.config/voco/config.json` and its logs
in `~/snap/voco/current/.local/state/voco/`. Your words and Review are in
`~/snap/voco/common/voco/crash-recovery/`, which an update of the snap leaves
alone. Beside its settings it keeps
GNOME's answer, `remote-desktop-token`, which lets it type without asking
GNOME again, and `gnome-shortcut`, which notes that it added its shortcut to
GNOME's keyboard shortcuts, where the shortcut itself lives. It never reads
the packages' folders, and they never read its.

Only your account can read VOCO's settings and recovery files. VOCO doesn't
save audio in normal use. It also uses private sockets in your session's runtime
folder, which your system clears when you sign out. The window's data goes there
too when VOCO can't make its folder, as when your disk is full or
`~/.local/share` belongs to another user.

With the `.deb` or RPM, VOCO's only network request asks GitHub which releases
exist. It runs when VOCO starts, reusing an answer for up to six hours, and
when you choose **Check for updates**. Where no answer comes, as before your
network is up, it runs again every ten minutes until one does. To check only
when you choose, open
**Update settings** on the **Updates** page and set **Update checks** to
**Only when I choose**. When a newer release exists, **Install update** on the
**Updates** page downloads it from GitHub, checks it was signed with VOCO's
release key, asks for your password and installs it, then restarts VOCO. You
can cancel while it downloads. It waits while you dictate, and never runs on
its own. See
[Upgrade](install.md#upgrade). The snap makes no network requests at all: it
has no network access, and the Snap Store updates it instead (see
[Snap Store](install.md#snap-store)).

After you [remove VOCO](install.md#remove), delete its folders to remove your
data:

```bash
rm -rf ~/.config/voco ~/.local/state/voco ~/.local/share/com.sergiopesch.voco
rm -f ~/.config/autostart/voco-login.desktop
```

`sudo snap remove --purge voco` removes the snap and its data together.

## Limits

- VOCO recognizes English only.
- A dictation stops after 10 minutes, or sooner if your microphone records
  above about 56 kHz. VOCO types what it heard and says why it stopped; press
  your shortcut to carry on.
- When it pastes, VOCO can't tell a password field from other fields, so don't
  dictate into one. The Chromium extension refuses password fields.
- VOCO only adds text. It can't correct words after it pastes them.
- The speech model usually writes a comma or full stop only once it hears the
  next word. Where you pause between sentences, the full stop often comes a word
  late or not at all, with no capital after it; in public test speech, about 6
  to 7 in 10 such pauses got a sentence end. VOCO doesn't add one where you
  pause, because it would also end sentences where you only pause to think
  ([the measurements](../research/pause-sentence-ends-2026-10/README.md)).
- If recognition falls more than three seconds behind, or revises words it has
  already given, VOCO types the words it had already recognised, stops
  listening and shows **Dictation interrupted**. What you say after that isn't
  heard, so start again.
- Right after VOCO starts, after its speech recognition stopped, or when other
  programs keep the computer busy, the speech model loads first. You can dictate
  meanwhile: VOCO keeps up to a minute of what you say and types it once the
  model has loaded, wherever the keyboard is then. When that takes more than
  three seconds, a notification says so. After you stop, VOCO goes on typing what
  waited for about as long as it took you to say. If the model takes longer than
  a minute, or the computer is too slow to catch up, VOCO stops and shows
  **Dictation interrupted**. If VOCO closes first, what still waited is lost:
  Review keeps only words VOCO had recognised, because VOCO never saves your
  voice.
- On Wayland, typing needs access to `/dev/uinput`, which the package gives only
  the user of the active local session. Outside GNOME 46, 48, 50 and 51, the
  shortcut also needs a desktop binding. The snap types on Wayland only on
  GNOME, through GNOME's Remote Desktop permission or the optional VOCO panel.
  While it types through GNOME's permission, GNOME shows an orange icon in the
  top bar, and its Stop ends the dictation.
- Apps that remap Shift+Insert, remote desktops and virtual machines may not
  accept the paste.
