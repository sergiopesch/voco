"""A person edits config.json by hand while VOCO runs, as the docs allow: with Settings closed, with Settings open,
slowly (an editor that writes the file in two halves), and with lists no window would accept (duplicates, too many,
too long, taught versions without their entry, tens of thousands of entries). An edit must never be lost without a
word, VOCO must never write over a file it read half of, and whatever the file holds VOCO must stay usable."""
import json, shlex, time
import vmlib as L
import scenarios.settings_common as S

C = S.C
PEPPER, HONOR = ["1919-142785-0000"], ["1673-143396-0000"]
EDIT = r'''
import json, os, sys
p = os.path.expanduser("~/.config/voco/config.json"); c = json.load(open(p)); patch = json.loads(sys.argv[1])
for k, v in patch.items():
    if v == "__delete__": c.pop(k, None)
    elif k.endswith("+"): c.setdefault(k[:-1], []).append(v)
    else: c[k] = v
t = p + ".editor"; open(t, "w").write(json.dumps(c, indent=2, ensure_ascii=False)); os.chmod(t, 0o600); os.replace(t, p)
print(json.dumps(c)[:200])
'''
SLOW = r'''
import os, sys, time
p = os.path.expanduser("~/.config/voco/config.json"); text = open(p).read(); half = len(text) // 2
f = open(p, "w"); f.write(text[:half]); f.flush(); os.fsync(f.fileno()); time.sleep(float(sys.argv[1])); f.write(text[half:]); f.close()
'''


def edit(patch):
    """An editor's save: the whole file written anew and moved into place."""
    rc, out = L.py(EDIT, args=shlex.quote(json.dumps(patch)))
    if rc: L.log("edit failed", out)
    return rc == 0
def words(): return (S.read_config() or {}).get("myWords") or []
def listed(got=None): return [r["name"][len("Remove "):] for r in (got if got is not None else S.rows()) if r["role"] == "push button" and r["name"].startswith("Remove ")]
def web_mb(): return max([m for n, t, m, f, th in L.procs().values() if n.startswith("WebKitWeb")] or [0])
def panel(got): return any("need attention" in (r["text"] + r["name"]) for r in got)


def closed():
    """Settings closed: the file gets a word and another spelling. Does the next dictation know?"""
    S.restore(); time.sleep(2)
    edit({"myWords": ["LongPepper"], "englishSpelling": "american"})
    if L.open_terminal():
        got = S.dictate(PEPPER, "hand edit, Settings closed: baseline dictation still works")
        L.check("A word added to the file by hand is used by the next dictation without a restart", "LongPepper" in got or None, repr(got))
        got = S.dictate(HONOR, "hand edit, Settings closed: second dictation still works")
        L.check("A spelling changed in the file by hand is used by the next dictation without a restart", ("honor" in got and "honour" not in got) or None, repr(got))
        L.close_terminal()
    c = S.read_config() or {}
    L.check("The hand edit is still in the file after two dictations", c.get("myWords") == ["LongPepper"] and c.get("englishSpelling") == "american", json.dumps(c)[:300])


def opened():
    """Settings open while the file changes under it."""
    if not S.open_settings("My words"): return L.check("hand edit: Settings opens", False)
    got = S.rows()
    L.check("Settings opened after a hand edit shows what the file holds", listed(got) == ["LongPepper"], f"{listed(got)}")
    edit({"myWords+": "Kubernetes", "updateChannel": "beta"}); time.sleep(3)
    seen = listed()
    L.note("A word added to the file while Settings is open", f"the window lists {seen} two seconds later; the file holds {words()}")
    S.fill("Word or name*", "Zebra"); S.press("Add", "push button", 0, 3); time.sleep(1.5); got = S.rows(); now = words()
    L.check("A word added to the file by hand while Settings is open survives the next word added in Settings", "Kubernetes" in now and "Zebra" in now, f"the file now holds {now}; the window lists {listed(got)}; VOCO said {S.alerts(got)}")
    L.q.shot("edit-lost-word")
    S.section("Settings"); S.press("British English", "radio button"); time.sleep(1.5); c = S.read_config() or {}
    L.check("Another setting changed in the file by hand survives a change made in Settings", c.get("updateChannel") == "beta" and c.get("englishSpelling") == "british", json.dumps(c)[:300])
    S.hide()


def cleared():
    """The person empties their list by deleting its lines. Does it stay deleted?"""
    S.restore({"myWords": ["LongPepper", "Kubernetes"], "myWordsHeard": [{"heard": "long paper", "writes": "LongPepper"}]}); time.sleep(2); S.stop_voco()
    edit({"myWords": "__delete__", "myWordsHeard": "__delete__"}); before = S.read_config()
    S.start_voco(); time.sleep(2); c = S.read_config() or {}
    L.check("A list deleted from the file by hand stays deleted after the next start", not c.get("myWords") and not c.get("myWordsHeard"), f"before the start: {json.dumps(before)[:200]}\nafter: {json.dumps(c)[:300]}\n{L.me(f'ls -la {C}')[1][-400:]}")


def slow_save():
    """An editor that writes the file in two halves, three seconds apart, with Settings open."""
    S.restore({"myWords": ["LongPepper"]})
    if not S.open_settings(): return L.check("slow save: Settings opens", False)
    L.me("cat > /tmp/lab-slow.py", stdin=SLOW); whole = S.digest(f"{C}/config.json"); S.notices_start(); t0 = L.now()
    L.app("python3 /tmp/lab-slow.py 7", "lab-slow"); time.sleep(3)
    mid, got = L.me(f"cat {C}/config.json | head -c 300")[1], S.rows()
    half_seen = panel(got); L.q.shot("edit-half-written")
    time.sleep(7); after = S.digest(f"{C}/config.json")
    L.check("VOCO leaves a half-written file alone until the editor has finished it", after == whole, f"whole {whole} -> {after}; in the middle the file held {mid[:120]!r}")
    time.sleep(3); got = S.dump("after the slow save"); told = S.notices()
    L.check("Once the editor has finished the file, VOCO is back by itself", not panel(got), f"while half written the recovery panel showed={half_seen}; afterwards={panel(got)}; told: {told[:300]}; journal: {S.journal(t0, 'settings|config')[-300:]}")
    if panel(got): S.press("Retry loading settings", "push button", 0, 5); time.sleep(2)
    S.hide(); time.sleep(1)
    L.toggle(); time.sleep(2.5); rec = L.recording()
    if rec: L.toggle(); time.sleep(3)
    L.check("After the slow save the shortcut opens the microphone", rec, L.voco_log(6)[-400:])


def odd_lists():
    """Lists no window would accept, written by hand."""
    odd = ["Zo\u00eb", "Zoe", "LongPepper", "longpepper", "five words in one entry here", "\U0001F600", "x" * 60, "", "  ", "C++"]
    S.restore({"myWords": odd, "myWordsHeard": [{"heard": "long paper", "writes": "Gone"}, {"heard": "zoe", "writes": "Zo\u00eb"}]}); t0 = L.now(); time.sleep(2)
    c = S.read_config() or {}
    opened = S.open_settings("My words"); got = S.dump("My words with a list written by hand"); L.q.shot("edit-odd-list")
    L.note("A hand-written list with duplicates, an emoji, empty and overlong entries", f"file after the start holds {c.get('myWords')} and {c.get('myWordsHeard')}; recovery panel={panel(got)}; window lists {listed(got)}; says {S.alerts(got)}; journal {S.journal(t0, 'words|settings|config')[-300:]}")
    if opened and not panel(got):
        S.fill("Word or name*", "Kubernetes"); S.press("Add", "push button", 0, 3); time.sleep(1.5); got = S.rows()
        L.check("With an odd hand-written list a new entry can still be added in Settings", "Kubernetes" in words(), f"VOCO said {S.alerts(got)}; the file holds {words()}")
        for name in ("\U0001F600", "five words in one entry here"):
            ok = S.press(f"Remove {name}", "push button", 0, 4); time.sleep(1.2)
            L.check(f"An entry no window would accept ({name!r}) can be removed in Settings", ok and name not in words(), f"VOCO said {S.alerts()}; the file holds {words()}")
    S.hide(); time.sleep(1)
    if L.open_terminal(): S.dictate(PEPPER, "With an odd hand-written list dictation works and a listed term is written as listed", expect=["LongPepper"]); L.close_terminal()


def long_lists(sizes):
    """Thousands of entries by hand: VOCO must start, dictate, and open My words without taking the computer down."""
    for n in sizes:
        S.restore({"myWords": [f"Glossary{i:06d}" for i in range(n)]}) if n <= 2000 else None
        if n > 2000:
            S.stop_voco(); L.me(f"rm -rf {C}; mkdir -p {C}; chmod 700 {C}")
            L.py(f"import json, os; json.dump({{'onboardingCompleted': True, 'englishSpelling': 'british', 'myWords': ['Glossary%06d' % i for i in range({n})]}}, open(os.path.expanduser('~/.config/voco/config.json'), 'w'))")
            S.start_voco()
        time.sleep(3); base = web_mb()
        if L.open_terminal(): S.dictate(L.SHORT, f"{n} entries by hand: dictation works"); L.close_terminal()
        S.present(); S.shows("Hide to tray", 20); S.press("Settings", "push button", 0, 8); S.shows("Settings sections", 10); time.sleep(1)
        t = time.monotonic(); S.ax("press", "My words", "push button", 0, 5, timeout=40)
        shown = None
        while time.monotonic() - t < 90:
            rc, r = S.ax("wait", f"{n} of 100", 3, timeout=45)
            if rc == 0: shown = time.monotonic() - t; break
            if web_mb() > 5000: break
        mb = web_mb(); L.q.shot(f"edit-{n}-entries")
        L.check(f"{n} entries by hand: My words opens and the window stays usable", shown is not None and shown < 20 and mb < 2500, f"{'never showed its count' if shown is None else f'{shown:.0f} s'}; the window's process holds {mb} MB (before: {base} MB)")
        if shown is None or mb > 2500:
            L.log(L.usage(5)); S.stop_voco(); continue
        ok = S.press("Remove Glossary000000", "push button", 0, 10); time.sleep(3)
        L.note(f"{n} entries by hand: Remove", f"pressed={ok}; the file holds {len(words())}; VOCO said {S.alerts()[:3]}")
        S.hide()


def run(P):
    only = P.get("only")
    if not only or "closed" in only: closed(); opened()
    if not only or "cleared" in only: cleared()
    if not only or "slow" in only: slow_save()
    if not only or "odd" in only: odd_lists()
    if not only or "long" in only: long_lists(P.get("sizes", [1000, 20000]))
    S.restore()
