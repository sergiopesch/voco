"""In gdb, on a core that ended in "corrupted ... list": the free chunks beside the damage, to see what was written there."""
import gdb
def q(a): return int.from_bytes(gdb.selected_inferior().read_memory(a, 8).tobytes(), "little")
def name(v):
    try: s = gdb.execute(f"info symbol {v}", to_string=True).strip()
    except gdb.error: return ""
    return "" if s.startswith("No symbol") else s
def dump(label, c, n=44):
    print("CHUNK", label, hex(c))
    try:
        for i in range(-4, n):
            v = q(c + i * 8); raw = v.to_bytes(8, "little")
            print(f"  {i * 8:+5x} {v:016x} {''.join(chr(b) if 32 <= b < 127 else '.' for b in raw)} {name(v)}")
    except gdb.MemoryError as e: print("  unreadable", e)
for t in gdb.selected_inferior().threads():
    t.switch(); f = gdb.newest_frame(); hit = None
    while f and not hit:
        if (f.name() or "") in ("_int_malloc", "_int_free", "malloc_consolidate", "unlink_chunk", "_int_free_merge_chunk", "_int_free_create_chunk", "_int_free_maybe_consolidate"): hit = f
        f = f.older()
    if not hit: continue
    hit.select(); print("THREAD", t.num, hit.name()); print(gdb.execute("info locals", to_string=True)); print(gdb.execute("info args", to_string=True))
    try: av = int(gdb.parse_and_eval("av"))
    except gdb.error as e: print(e); continue
    base = av + int(gdb.parse_and_eval("(long)&((struct malloc_state *)0)->bins"))
    for i in range(1, 127):
        b = base + (i - 1) * 16 - 16; c = q(b + 24); prev = b; seen = 0
        while c != b and seen < 3000:
            try: ok = q(c + 16) == prev and q(q(c + 24) + 16) == c
            except gdb.MemoryError: ok = False
            if not ok:
                print("BIN", i, "at", hex(b), "after", seen, "good chunks"); dump("before", prev); dump("damaged", c)
                try: dump("its bk", q(c + 24)); dump("its fd", q(c + 16))
                except gdb.MemoryError as e: print(e)
                break
            prev, c, seen = c, q(c + 24), seen + 1
