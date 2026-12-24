---
paths:
  - "runtime/speech/**"
  - "runtime/native/**"
  - "apps/desktop/src-tauri/src/{speech_stream,worker_sandbox,processor}.rs"
  - "apps/desktop/src/lib/{dictationStream,myWords,myWords.test,englishSpelling,everydayWords}.ts"
  - "apps/desktop/src/lib/everyday-words.txt"
  - "apps/desktop/src/components/{MyWords,WordCheck}.tsx"
  - "apps/desktop/src/hooks/useWordCheck.ts"
  - "scripts/generate-{spelling-table,everyday-words}.py"
  - "scripts/{check-speech.sh,speech-check-summary.mjs}"
  - "tests/fixtures/mywords/**"
---

# Speech

The recognizer, its worker, spelling and My words. The lean words of a fix are
in [fixing text](fixing-text.md), and the microphone is in
[capture](capture.md).

## The worker

- The default worker count is at most four threads and leaves one CPU of the
  process affinity free for the desktop (minimum one); keep explicit research
  overrides and record the actual count.
- Warm the selected worker before reporting readiness; imports don't start it.
- Start the worker as `python3 -E -s -B`, never `-I`, which drops the script's
  directory and with it the worker's own modules.
  - `worker_sandbox.rs` marks every descriptor beyond its standard streams
    close-on-exec and installs a seccomp filter that refuses every socket,
    socket pair and io_uring; a step that fails fails the spawn.
  - The worker starts with only the variables it reads (`ENVIRONMENT` in
    `worker_sandbox.rs`), never the session bus, display, runtime directory or
    an agent socket.
  - Never give the worker a network path, not even a Unix socket, which reaches
    services that can start unconfined processes, or a Unix datagram pair, which
    can still address other sockets.
- Flush Stop audio into the same live stream before finishing; never copy or
  replay a whole recording. Recreate a dead worker only at a session boundary.
- Keep bounded queues, deadlines and sequence/sample accounting. Worker IPC
  groups 100 ms of audio and Stop flushes the partial packet. Keep the
  three-second backlog bound and account for every sample. A fix may fall behind
  by all it can say, 15 s: it types nothing meanwhile, so on a busy machine it
  finishes late instead of failing.
  - A packet's samples travel as little-endian float32 in base64 (`audio_f32`),
    the same samples bit for bit as a JSON list of numbers in a quarter of the
    bytes; the worker still takes that list (`audio`) from fixtures and research
    tools, and a push names exactly one of the two.
  - `peek`, which only a fix sends, feeds 1.12 s of silence, answers with the
    words so far as `finish` writes them, and never counts as a push's text
    (fixing-text.md).
- `libvoco_fix.so` (`fix_search.cpp`) reads the C++ classes inside
  `libnemo_speech_asr.so`, so build it only with `runtime/native/build_fix.py`,
  from the headers of the commit that library was built from. It never changes
  the shipped libraries: ordinary dictation keeps its bytes and its words.
- VOCO never recognizes audio a second time. A failed recording notifies and
  returns to idle; the voice test's "Test again" records anew. A desktop or
  browser dictation ends the moment recognition fails, without waiting for a
  Stop or for the worker, which may never answer: VOCO never shows that it
  listens while nothing is recognized. The full-app `recognition-failure` case
  covers it.

## Spelling

- Spelling never breaks append-only delivery. `speech_stream.rs` adds the saved
  spelling to each session start, and a start without one is as recognized.
  - The worker converts the whole hypothesis (`spelling.py`), a push returns
    only text no later hypothesis can change, and finish converts the final
    text, which extends every push.
  - Generate `spelling-varcon.tsv` only with
    `scripts/generate-spelling-table.py` from the pinned VarCon file, and keep
    its notices and those in `vendor/THIRD-PARTY-NOTICES.txt`.

## My words

- Say it checks one entry: VOCO listens once and shows, in its own window only,
  what it heard.
  - When it heard the entry wrong, the user can teach VOCO that version, without
    the punctuation around it: up to five for each entry, each at most four
    words and 40 characters of letters, digits, apostrophes, single spaces and
    hyphens.
  - A version never spans a pause's comma, which the worker doesn't match
    across; VOCO asks the user to say it again instead.
  - Whichever is saved second, a version that matches an entry or another
    version, or an entry that matches a version, is refused before it is saved,
    so no text has two spellings.
  - The worker then writes the entry, or the one word of it VOCO misheard,
    wherever the recognizer writes a taught version, matching it as it matches
    the entry.
  - Taught versions are never boosted, and VOCO warns before teaching one made
    only of everyday words, which it would then change whenever the user says
    them. The list and its taught versions stay in the owner-only config and
    never reach logs, metrics, the crash journal or Review.
- The My words rules exist three times: `config.rs` checks a save,
  `runtime/speech/mywords.py` decides what the worker uses, and `myWords.ts`
  checks what the user types. Keep them one rule, Unicode's letters and digits
  with up to three combining marks each, and change all three with
  `tests/fixtures/mywords/entries.json`, which each suite runs.
- My words never breaks append-only delivery either. `speech_stream.rs` adds the
  saved list and its taught versions to each session start, and a start without
  them is as recognized.
  - The worker boosts the listed phrases in the recognizer at a pinned strength
    and writes listed occurrences and taught versions into the whole hypothesis.
  - A push holds back any word that a later word could still join to a listed
    term or a taught version, and finish rewrites the final text, which extends
    every push.
  - Boosting needs the model's own SentencePiece tokenizer: the shipped model is
    NVIDIA's pinned file with only that metadata key added, and its other
    entries and every tensor copied unchanged.
- Generate `everyday-words.txt` only with `scripts/generate-everyday-words.py`
  from the pinned 12dicts files, and keep its notices and those in
  `vendor/THIRD-PARTY-NOTICES.txt`.
- Before a change to the boost, the phrases sent to the recognizer or the list
  limits ships, rerun the My words gates on public audio with
  `scripts/check-speech.sh`. An empty list must give identical output. Listed
  words must gain. Wrong words, wrong capitals and invented terms must stay
  within the pinned bar. Taught versions never change what the recognizer hears,
  and a list without them gives the output it gave before.
