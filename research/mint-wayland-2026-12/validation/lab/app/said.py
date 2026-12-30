"""said.py LOG SPEECH: for each uninterrupted dictation, what the speech model recognized and what the window got."""
import ast, json, re, sys
got, field, was, void = [], "", "", []
for line in open(sys.argv[1]):
    if "toggle on" in line: got.append(b""); was = field
    elif "interrupted" in line: void.append(len(got) - 1)
    elif (m := re.search(r" pty \w+ (b['\"].*)", line)) and got: got[-1] += ast.literal_eval(m[1])
    elif (m := re.search(r" field (.*)", line)) and got: field = ast.literal_eval(m[1]); got[-1] = field[len(was):].encode()
got = [g for i, g in enumerate(got) if i not in void]
said = [json.loads(l.split(" ", 1)[1]) for l in open(sys.argv[2]) if l.startswith("finish")]
same = sum(g.decode() == s["text"] + " " for g, s in zip(got, said)) if len(got) == len(said) else "?"
print(f"{sys.argv[1].split('/')[-1]}: dictations {len(got)} (and {len(void)} interrupted) recognized {len(said)} arrived whole {same} plain Inserts {sum(g.count(b'\x1b[2~') for g in got)}")
for i, g in enumerate(got):
    text = said[i]["text"] if len(got) == len(said) else None
    if text is None or g.decode() != text + " ": print("   said", repr(text), "\n   got ", repr(g.decode()))
