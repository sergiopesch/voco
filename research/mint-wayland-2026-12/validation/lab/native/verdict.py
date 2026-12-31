"""verdict.py PASTES WINDOW COUNT: how many texts arrived once and whole, and what else did."""
import ast, re, sys
pastes = open(sys.argv[1]).read(); window = open(sys.argv[2]).read(); count = int(sys.argv[3])
sent = len(re.findall(r"dispatched", pastes))
got = b"".join(ast.literal_eval(m) for m in re.findall(r" pty \w+ (b['\"].*)", window))
if not got and " field " in window:
    got = ast.literal_eval(re.findall(r" field (.*)", window)[-1]).encode()
whole = sum(got.count(b"voco-%03d." % n) == 1 for n in range(count))
rest = re.sub(rb"voco-\d{3}\.", b"", got)
missing = [n for n in range(count) if b"voco-%03d." % n not in got]
print(f"asked {count} dispatched {sent} arrived {whole} missing {missing} plain-insert {got.count(b'\x1b[2~')} other {rest.replace(b'\x1b[2~', b'')!r}")
