# Speech for the fix cases

Synthetic speech, not a person's: flite 2.2's `slt` voice, 16 kHz mono, of these
made-up sentences. The `fix` case of `scripts/test-native-full-app.py` and
`scripts/test-fix-gnome.py` play them into a virtual microphone.

| Clip | Words |
| --- | --- |
| `dictation.wav` | Let's meet at the station on Thursday afternoon. |
| `library.wav` | at the library on Thursday |
| `stadium.wav` | No, the stadium. |
| `change.wav` | Change stadium to library. |
| `museum.wav` | at the museum on Thursday |
| `meant.wav` | No, I meant at the museum on Thursday. |
| `evening.wav` | library on Thursday evening. |
| `dictation2.wav` | Please send the draft report to Martin. |
| `final.wav` | send the final report to Martin |
| `elsewhere.wav` | paint the kitchen window blue |

flite's voices are Carnegie Mellon University's, under its permissive licence,
which puts no terms on the speech they make. A synthetic voice says nothing about
how well VOCO hears people: these clips prove the path, not recognition.

`everyday.json` holds made-up dictations for `evaluate-fix-speech.py --everyday`,
each with `{typed|wanted}` where the recognizer might have been wrong, by what the
fix has to do: `mid` changes a word, `first` and `last` the text's ends, `two` two
words, and the rest inserts, deletes, or fixes a number or a name.
