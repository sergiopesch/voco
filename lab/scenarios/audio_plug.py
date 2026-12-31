"""A second sound card, plugged in and pulled out as a USB microphone is: it becomes the default and is recorded, it is
pulled out in the middle of a dictation again and again at random moments and around the press that starts one, and it
comes and goes while VOCO records from the built-in microphone. Each time VOCO must close the microphone, say so, keep
the words said before, stay the same process and dictate from the built-in microphone at the next press."""
import random, time
import vmlib as L
from scenarios import audio_common as A


def home_again(home):
    A.unplug(0); L.wait("the card gone", lambda: not A.card_source(0), 12, .3)
    L.wait("the built-in microphone as the default", lambda: A.default_source() == home, 10, .4)


def default_changes(P, home, card):
    """The default microphone changed in the sound settings, while idle and in the middle of a dictation."""
    A.set_default(home)
    A.safe(A.mid, "another microphone made the default mid-dictation", lambda: L.me(f"pactl set-default-source {card}"), expect="continues", after=False)
    # The next dictation must hear the new default and not the old one, however many people speak.
    both = {"built-in": (A.OTHER, lambda i: L.play(L.clip(i))), "card": (A.CHOSEN, A.card_play)}
    for n in range(P.get("switches", 6)):
        want, source = [("card", card), ("built-in", home)][n % 2]; A.set_default(source); time.sleep([0, .3, 1.5][n % 3])
        r = A.which(both); L.check(f"the default changed while idle #{n + 1}: the next dictation hears the new default only", r["heard"] == [want], r)
    A.set_default(home)


def flaky(P, home):
    """The card pulled out at a random moment of a dictation, many times: a headset with a bad cable."""
    n = P.get("pulls", 12); rng = random.Random(11); bad, table = [], []; ref = L.reference(L.LONGER)
    for i in range(n):
        card = A.plug(0)
        if not card: bad.append((i, "the lab couldn't plug the card in again")); break
        A.set_default(card); A.rest(); pid, n0, before = L.voco_pid(), len(A.notes()), L.terminal_text(); at = round(rng.uniform(.1, 9), 2)
        L.toggle(); opened = A.wait_voco(True, 8); source = A.recorded_source(); speech = A.card_play(L.LONGER[0]); time.sleep(at)
        A.unplug(0); closed = A.wait_voco(False, 12); speech.wait(); time.sleep(1.5); told = A.said(n0)
        got = L.settle(L.terminal_text, before, seconds=6)[len(before):]; k, due = A.matched(ref, got), A.spoken(L.LONGER, max(0, at - 1.5))
        L.wait("the built-in microphone as the default", lambda: A.default_source() == home, 10, .4)
        b2, n1 = L.terminal_text(), len(A.notes()); L.toggle(); A.wait_voco(True, 8); L.say(L.SHORT); time.sleep(.7); L.toggle(); A.wait_voco(False, 9)
        again = L.good(L.reference(L.SHORT), L.settle(L.terminal_text, b2, seconds=9)[len(b2):])
        row = {"pulled after": at, "opened": opened, "from": source, "closed after": closed, "said": sorted(set(told)), "kept": k, "due": due, "next press works": again, "same process": L.voco_pid() == pid, "got": got}
        table.append(row); L.log("pull", i + 1, row)
        if opened is None or source != card or closed is None or not told or k < due - 6 or not again or L.voco_pid() != pid:
            bad.append(row); L.log("VOCO's log:\n" + A.log_tail(8)); L.log("said at the next press:", A.said(n1)); A.rest()
    slow = max((r["closed after"] or 99 for r in table), default=None)
    L.check(f"the microphone pulled out {n} times mid-dictation: VOCO closes it, says so, keeps the words before and dictates at the next press", not bad, f"{len(table) - len(bad)} of {n}; slowest to close {slow} s; bad: {bad}")


def around_the_press(P, home, card):
    """Pulled out a moment before and after the press that starts: the words said next come from the built-in microphone."""
    def ready():
        c = A.plug(0)
        if c: A.set_default(c)
    A.safe(A.race, "the microphone pulled out as a dictation starts", A.unplug_cmd(0), P.get("delays", [0, .05, .1, .2, .3, .5, .8]), "start", prepare=ready)
    home_again(home)


def comes_and_goes(P, home):
    """The card plugged in and pulled out every two seconds while VOCO records from the built-in microphone."""
    A.rest(); n0, before, pid = len(A.notes()), L.terminal_text(), L.voco_pid(); ref = L.reference(L.LONG); defaults = set()
    L.toggle(); opened = A.wait_voco(True, 8); source = A.recorded_source(); time.sleep(.5); times = 0
    import threading
    t = threading.Thread(target=L.say, args=(L.LONG,)); t.start()
    while t.is_alive():
        A.plug(0, wait=False); time.sleep(1.6); defaults.add(A.default_source()); A.unplug(0); time.sleep(1.2); times += 1
    t.join(); time.sleep(1); still = A.mic(); L.toggle(); A.wait_voco(False, 9); got = L.settle(L.terminal_text, before, seconds=10)[len(before):]
    L.check(f"another microphone plugged in and pulled out {times} times during a minute's dictation: the dictation goes on and its words arrive", opened is not None and still is True and L.good(ref, got) and not A.said(n0),
            f"from {source}; open until stopped: {still}; the defaults meanwhile: {sorted(defaults)}; wer={L.wer(ref, got):.2f} said={A.said(n0)} got={got[-300:]!r}")
    L.check("another microphone comes and goes: VOCO is the same process", L.voco_pid() == pid, f"{pid} -> {L.voco_pid()}"); A.works("after the comings and goings")


def run(P):
    if not A.begin(): return L.close_terminal()
    home = A.default_source(); card = A.cards_ready()
    if not card: return L.close_terminal()
    L.log("plugging the card in made the default", A.default_source()); only = P.get("only")
    for name, part, args in (("default", default_changes, (P, home, card)), ("flaky", flaky, (P, home)), ("race", around_the_press, (P, home, card)), ("unrelated", comes_and_goes, (P, home))):
        if only and name not in only: continue
        L.log("part", name); A.safe(part, *args); A.rest(); home_again(home)
        if name == "default": A.plug(0)
    home_again(home); A.works("after the second sound card"); L.note("streams at the end", A.streams()); L.close_terminal()
