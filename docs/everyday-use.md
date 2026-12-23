# Everyday use

This guide covers dictating, VOCO's controls, Review and what VOCO keeps on
your computer. To set VOCO up, see [Install VOCO](install.md).

## Dictate

1. Click where you want the text.
2. Press `Super+X` and wait until VOCO shows **Listening**. Super is the key
   with the Windows or logo symbol.
3. Speak. Your words appear a phrase at a time, with punctuation and capital
   letters.
4. Press `Super+X` again to finish.

You can also start and stop from the tray menu. The GNOME panel replaces the
tray icon and can stop a dictation, but you start with the shortcut. If a VOCO
window is open when you press the shortcut, VOCO hides it instead of starting.
Click in your app and press the shortcut again.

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
behind it. The [platform notes](platform/README.md#known-limits) list the
lockers VOCO sees, with a lock script for any other.

## Where your words go

VOCO pastes each phrase into the window that has keyboard focus. It puts the
phrase on the clipboard and the primary selection, then presses Shift+Insert.

- Text follows focus. If you switch windows while you speak, the next phrase
  goes to the new window.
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

VOCO shows **VOCO stopped typing** and keeps listening. When you stop, it
copies the words it didn't type to the clipboard and shows
**Dictation copied to clipboard**. Some words may already be in the field, so
check it first, then press Shift+Insert or Ctrl+V. If the copy also fails,
VOCO saves the text in [Review](#review) and shows **Dictation saved in Review**.

## Controls

| Control | What it does |
| --- | --- |
| Shortcut | Starts and stops dictation. It is `Super+X` unless you changed it; a setup from before `Super+X` became the default keeps its shortcut. |
| Tray menu | Open the tray icon's menu for **Open VOCO**, **Start dictation** or **Stop dictation**, **Settings**, **Review**, **Change shortcut** and **Quit VOCO**. |
| GNOME panel | Seven bars move with your voice. Click to stop while you dictate, or to open Settings. |
| GNOME panel menu | Right-click or middle-click the panel, or press Menu or Shift+F10 on it, for **Settings**, **Review**, **Stop dictation** and **Quit VOCO**. |
| Popover | Shows VOCO's status, your shortcut and your microphone, with **Help** and **Hide to tray**. |

On GNOME the tray icon needs an AppIndicator extension. Ubuntu includes one;
Debian 13 and Fedora 44 don't turn one on, so there the GNOME panel is VOCO's
place in the top bar.

Settings has five pages: **Settings** for your microphone, spelling and
[whether VOCO starts when you sign in](#start-when-you-sign-in), **My words**,
**Shortcut**, **Updates** and **Help**, which has setup steps and runtime checks. Opening
VOCO from your app menu shows the popover, even when VOCO wasn't running, except
while you dictate. Started from a terminal or by your desktop's startup apps,
VOCO stays in the tray. To quit, choose **Quit VOCO** in the tray or panel
menu; the panel offers it only while you aren't dictating.

## Microphone

VOCO uses your system's default microphone unless you choose another on the
**Settings** page.

- **Wayland, and X11 with PipeWire:** choose from **Microphone**. Until you
  choose, it shows **System default (current device)**, which follows your
  system setting: each dictation records from the input that is your system's
  default when it starts, so a headset you connect later is used once your
  system switches to it. A microphone you choose stays until you quit VOCO or
  it is disconnected. **Refresh devices** updates the list, and **Retry
  capture setup** checks microphone access again.
- **X11 with PulseAudio itself:** VOCO's window records there, and Settings
  shows **Input device** instead. Until you choose, VOCO records from your
  system's default input, as long as the list offers it; virtual inputs
  aren't offered. **Test microphone** opens a sound check with a live level.
  If the chosen microphone is missing, VOCO uses the system default and shows
  **Microphone changed**.

The supported systems run PipeWire, whose PulseAudio service VOCO records
from. `pactl info` shows `Server Name: PulseAudio (on PipeWire …)` there.

VOCO has no volume control, so set the input level in your system's sound
settings. If the microphone disconnects or stops sending audio while you
dictate, VOCO stops and tells you.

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
- Type an ordinary word in lower case, like "router", so it keeps its usual
  capitals. VOCO still capitalises it at the start of a sentence.
- A word that sounds exactly like another, such as Stephen and Steven, can still
  come out as the other, and so can a word VOCO hears as a different one.
- Spelling never changes a word on your list.
- A word that might still become part of a listed name waits for the next word,
  so with New Zealand on your list, "New" appears once the next word does.
- The list stays in your settings file on this computer. VOCO never logs it or
  sends it anywhere.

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
- If what VOCO heard is made only of everyday words, such as "tiger" for Tadhg,
  VOCO asks you to say it again first: teaching it would change those words every
  time you say them. **Teach anyway** teaches it.
- VOCO keeps up to five versions of each word, under **Heard as**. Choose ×
  beside one to forget it. Removing a word removes its versions.
- VOCO can't learn a version that is one of your other words, or another
  word's version.
- The versions VOCO learns stay in your settings file with the list.

## Fix what VOCO typed

When VOCO gets a word wrong, press **Super+Z** and say the right words with a
word or two either side, the way you said them the first time. If VOCO typed
"meet me at the beach on Friday" and you said pier, press Super+Z, wait until
VOCO shows **Listening**, and say "at the pier on". VOCO finds where those words
belong in what it just typed and changes only that.

- Press Super+Z while you're still dictating and VOCO finishes typing first,
  then listens for the fix. It stops listening when you stop speaking, or at
  once when you press Super+Z or your dictation shortcut.
- The words either side tell VOCO where the change goes, so a fix with them
  works most often. When the words could fit in two places, VOCO doesn't guess.
  You can say the whole sentence again.
- You can start the way you'd tell a person: "no, at the pier on", "I meant at
  the pier on", "it should be at the pier on", or end with "at the pier on
  Friday, not beach". VOCO types none of that. If you slip, begin again: "at
  the, at the pier on".
- Less is enough when the wrong word sounds like the right one, which is mostly
  why VOCO got it wrong. If it typed "send the draft" and you said graph, say
  "send the graph" or "No, graph". The word alone, "graph", is enough when the two
  sound very much alike.
- You can also name both words: "change beach to pier", or "pier, not beach".
- If VOCO keeps mishearing an everyday word, spell it after such a start: "It's
  P, I, E, R".
- When your fix ends with the new word, VOCO waits two seconds for more; press
  Super+Z again to go on at once.
- Words that sound the same, such as sales and sails, are heard the same. When
  VOCO typed the wrong one, say it with the words around it. VOCO says that your
  text already has those words. Press Super+Z and say it once more, and VOCO
  writes the other one. "Change sales to sails" works the same way. VOCO can do
  that only when the word has a single everyday twin.
  "A" and "the" are heard as each other too, so say a fix from one to the other
  twice as well.
- VOCO may mishear the fix as well. If the word still isn't right, press Super+Z
  and say it again.
- VOCO fixes only its last dictation, in the field you dictated into, with the
  cursor still at the end of it and nothing selected. If you've clicked
  elsewhere, typed after it or selected text, it changes nothing and says why.
- Wait a moment before you type on: when you type while VOCO is changing the
  text, it can't be sure of the result and asks you to check it. If a key you
  pressed replaced words, VOCO mostly puts them back and says so; otherwise
  undo in the app does.
- A notification says what happened, without repeating your words. VOCO
  doesn't speak. [Troubleshooting](troubleshooting.md#a-fix-changed-nothing)
  lists what each one means.
- VOCO can't fix text in a terminal, also one on a web page, and never changes a
  field that says it holds a password.
- To take a fix back, use the app's own undo. It may take two steps: one for the
  new word and one for the old. GNOME's search has no undo, and in the box where
  GNOME Files renames a file, undo can't take a fix back.

### Apps VOCO can fix text in

VOCO reads and changes the field through your desktop's accessibility service,
so it can fix text only in apps that share their text there, unless you let it
[use the clipboard](#fix-text-with-the-clipboard).

| App | What it needs |
| --- | --- |
| Most GNOME apps, LibreOffice and Evolution | Nothing. |
| Chrome, Chromium and Electron apps | Nothing on Ubuntu and Debian; elsewhere, the switch below. |
| Firefox and Thunderbird | The switch below. |
| Qt apps, KDE's among them | The switch below on Wayland, and for some on X11. Apps built on Qt 5 mostly keep their text to themselves on Wayland even then. |
| VS Code's editor | Its own `editor.accessibilitySupport` setting set to `on`, and its status bar showing, where VOCO checks the cursor. That setting is VS Code's screen reader support, and also changes a few other things in the editor. |
| Pages that draw their text themselves, such as Google Docs | They keep it to themselves. The clipboard below reaches some of them; VOCO wasn't tested in Google Docs itself. |
| Code editors on web pages | CodeMirror 6 works. Monaco does in its older form where long lines don't wrap; its newer one, Ace and CodeMirror 5 keep their text to themselves. |
| Java apps built on Swing | Java's bridge to the accessibility service, `libatk-wrapper-java-jni` on Ubuntu and Debian, turned on for the Java the app runs on. A field with an emoji in it can't be fixed. |
| Terminals, and editors that keep their text to themselves | VOCO can't fix text there. It says so and changes nothing. |

The switch here is **Fix text in more apps** in VOCO's settings. Turn it on.
Some apps, Firefox among them, notice when you come back to them; close the
others, such as Chrome, and open them again. The switch turns on your desktop's own
accessibility support:

- Every app that supports accessibility then shares its text with the programs
  you run, which costs it some processor time and memory.
- It stays on, also if you remove VOCO, until you turn it off there.
- While a screen reader is on, VOCO leaves it on.

To turn it on in Firefox alone, open `about:config` instead, set
`accessibility.force_disabled` to `-1` and restart Firefox.

### Fix text with the clipboard

Where an app shares nothing even so, VOCO can do what you would do by hand.
**Fix text with the clipboard** in VOCO's settings allows that; it is off until
you turn it on. In an app that hides its text, VOCO then selects the text before
the cursor and copies it. Only when that ends with exactly what it typed does it
select the wrong words and paste over them. Then it copies the text again to check.

- Text before the cursor, up to 16 pages of it, is on the clipboard for a
  moment. If you use a clipboard history, it may keep that text. VOCO doesn't,
  and leaves your last dictation on the clipboard, or, where it isn't sure of the
  result, sometimes only the words it was changing.
- You may see text selected for a moment. Don't type until the notification
  comes: a key you press can replace what is selected. VOCO then says it isn't
  sure, and undo brings the words back.
- When the field holds something else, VOCO changes no text, but the cursor may
  have moved.
- It works in GNOME's Wayland session with the VOCO panel from version 27, in
  X11 sessions, KDE Plasma, Sway and Hyprland. The snap can't do it.

| Where, with the switch on | What VOCO does |
| --- | --- |
| Terminals, also on a web page, and password fields | Refuses. In Chrome's Secure Shell a few stray characters may appear first. |
| Remote desktops, virtual machines, games, spreadsheets, also on a web page, Emacs and Vim | Refuses. In a spreadsheet on a web page, another cell may be chosen afterwards. |
| Kate, KWrite and LibreOffice Writer | Fixes, more slowly: allow about six seconds, or ten for a long dictation. Over 1,200 characters, or with an emoji in the dictation, it refuses. |
| Impress and LibreOffice's other apps | Refuses on KDE. On GNOME and in X11 sessions LibreOffice shares its text, so it needs no switch. |
| One-line fields in Chrome and Electron apps | Refuses. **Fix text in more apps** helps there. |
| Apps and pages where Shift+Page Up doesn't select text. Discord is likely one: that is its shortcut for the oldest unread message. | Refuses. **Fix text in more apps** helps in those that share their text then. |
| CodeMirror 6, the editor of Obsidian and of many pages, where your dictation's line is the whole text | Refuses: a terminal on a page can look the same. With another line in the text, it fixes. |
| Text that runs from right to left | May refuse. |

### The fix shortcut on your desktop

- **GNOME on Wayland:** VOCO's panel takes Super+Z along with your dictation
  shortcut, from panel version 26. After an update, sign out and back in once.
  Until then VOCO says so once each time it starts, and Super+Z reaches your app
  instead, where some apps type a z.
- **X11:** VOCO listens for Super+Z itself.
- **KDE Plasma on Wayland:** Plasma holds Super+Z for VOCO. You can give it
  another key under **VOCO** in System Settings → Keyboard → Shortcuts.
- **Other Wayland desktops:** bind a key to `voco --fix` the way you bound
  `voco --toggle`. [Install VOCO](install.md#wayland-compositor-shortcuts) gives
  the lines.
- **The snap:** it isn't allowed to read other apps' text, so it can't fix any
  and leaves Super+Z to your apps. Use the `.deb` or RPM to fix text.

When something else on your desktop already uses Super+Z, such as the Forge
tiling extension for GNOME, VOCO tells you once: bind another key to
`voco --fix`, one no app acts on. If your dictation shortcut is Super+Z, it stays
that, and fixing needs a key bound to `voco --fix`.

## Shortcut

To change the shortcut, choose **Change shortcut** in the tray menu, then
**Super+X**, **Alt+D**, **Alt+Shift+D** or **Custom shortcut…**. On the
**Shortcut** page, choose **Change shortcut** and press the keys you want:
VOCO saves them at once. A shortcut needs Alt, Ctrl or Super plus another key.
To type a shortcut instead, press Esc, type it and choose **Apply shortcut**;
**Record keys** records again.
Recording names the key you press rather than the symbol it types, so
Ctrl+Shift+1 records as `Ctrl+Shift+1`, and a letter on a non-Latin layout as
its Latin key. Keys your desktop already uses for something else, such as
Super+L, don't reach VOCO, so they can't be recorded.
If your saved shortcut isn't valid, VOCO sets it back to `Super+X` and shows
**Shortcut reset**. VOCO never changes a valid shortcut you saved.

In the snap on GNOME, GNOME's keyboard shortcuts keep the shortcut for VOCO:
setup adds an entry named VOCO, and a change in VOCO moves it at once, with
nothing to confirm. You can see it in GNOME's **Settings** → **Keyboard** →
**View and Customize Shortcuts** → **Custom Shortcuts**, and a change you make
there shows in VOCO too. When another of GNOME's shortcuts already uses the
keys, VOCO says which and keeps your earlier shortcut. If you remove VOCO's
entry there, the **Shortcut** page says so and offers **Add** with your
shortcut.

`Super+X` is the default because a shortcut made of Alt and a letter can lose
words: when GNOME keeps the letter from your app, the app sees Alt pressed and
released on its own, and Firefox, Thunderbird, LibreOffice and VS Code then open
their menu bar, which takes the pastes that follow. If you chose `Alt+D` or
`Alt+Shift+D` and words go missing in those apps, switch to `Super+X`; see
[Words go missing in Firefox, Thunderbird, LibreOffice or VS Code](troubleshooting.md#words-go-missing-in-firefox-thunderbird-libreoffice-or-vs-code).

| Desktop | How the shortcut reaches VOCO |
| --- | --- |
| X11 | VOCO registers the shortcut with the desktop. |
| GNOME 46, 48, 50 or 51 on Wayland | The [VOCO panel](install.md#gnome-panel) handles a `Super+X`, `Alt+D` or `Alt+Shift+D` shortcut and keeps it from the app you are typing in. |
| KDE Plasma on Wayland, with the `.deb` or RPM | Plasma holds any shortcut for VOCO and keeps it from your apps. Change it in VOCO or in System Settings → Keyboard → Shortcuts, and the other follows. |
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

1. Click the extension's toolbar button in the tab. Each new page needs this.
2. Click in a text field and press `Alt+Shift+V`.
3. Speak, then press `Alt+Shift+V` again to finish.

It works in multi-line text boxes and in text, search, URL and phone number
fields on the main page, with no text selected. It rejects password, one-time
code and card fields, rich text editors, fields inside frames and incognito
tabs.

If focus leaves the field, VOCO stops writing into it but keeps listening. At
Stop, it copies any words the field didn't take to the clipboard. Closing or
leaving the page stops dictation. Browser undo may not remove dictated text. To
turn the extension off for the tab, click its toolbar button again.

## Review

Review keeps text that didn't reach your app: a dictation that was running when
VOCO closed unexpectedly, or one VOCO could neither paste nor copy. Choose
**Review** in the tray menu or the GNOME panel menu. Each
**Interrupted dictation** has **Copy transcript** and **Discard**, and some of
its words may already be in your app. VOCO keeps the five most recent entries
until you discard them.

## What VOCO keeps

| Location | Contents |
| --- | --- |
| `~/.config/voco/` | Settings and a copy of them, the last update check, and a backup of old settings if you reset them |
| `~/.config/autostart/voco-login.desktop` | The entry that starts VOCO when you sign in, while that's on |
| `~/.local/state/voco/crash-recovery/` | A copy of the text while you dictate, deleted when the dictation ends normally, and Review entries |
| `~/.local/state/voco/` | Diagnostic logs, only if you turn them on (see [Performance logs](troubleshooting.md#performance-logs)) |
| `~/.local/share/com.sergiopesch.voco/` | Data and cache for VOCO's window |

The snap keeps the same files in its own folder, `~/snap/voco`: for example,
its settings are in `~/snap/voco/current/.config/voco/config.json` and its logs
in `~/snap/voco/current/.local/state/voco/`. Beside its settings it keeps
GNOME's answer, `remote-desktop-token`, which lets it type without asking
GNOME again, and `gnome-shortcut`, which notes that it added its shortcut to
GNOME's keyboard shortcuts, where the shortcut itself lives. It never reads
the packages' folders, and they never read its.

Only your account can read VOCO's settings and recovery files. VOCO doesn't
save audio in normal use. It also uses private sockets in your session's runtime
folder, which your system clears when you sign out.

With the `.deb` or RPM, VOCO's only network request asks GitHub which releases
exist. It runs when VOCO starts, reusing an answer for up to six hours, and
when you choose **Check for updates**. To check only when you choose, open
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
  above about 56 kHz.
- When it pastes, VOCO can't tell a password field from other fields, so don't
  dictate into one. The Chromium extension refuses password fields.
- VOCO fixes only its last dictation, and not in every app. See
  [Fix what VOCO typed](#fix-what-voco-typed).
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
- On Wayland, typing needs access to `/dev/uinput`, which the package gives only
  the user of the active local session. Outside GNOME 46, 48, 50 and 51, the
  shortcut also needs a desktop binding. The snap types on Wayland only on
  GNOME, through GNOME's Remote Desktop permission or the optional VOCO panel.
  While it types through GNOME's permission, GNOME shows an orange icon in the
  top bar, and its Stop ends the dictation.
- Apps that remap Shift+Insert, remote desktops and virtual machines may not
  accept the paste.
