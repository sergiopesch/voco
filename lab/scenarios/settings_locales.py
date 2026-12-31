"""VOCO started under other locales: Turkish (whose lower-case I is dotless), German, Arabic, Chinese, C and POSIX,
a locale that doesn't exist, and two that are not UTF-8. In each one a dictation must arrive, listed terms must be
written exactly as listed (upper-case I and a non-ASCII letter among them), British spelling must still apply, and
Settings must keep My words' caseless rule: what is a duplicate in one locale is a duplicate in every locale."""
import json, time
import vmlib as L
import scenarios.settings_common as S

PEPPER, DANCE, HONOR = ["1919-142785-0000"], L.LONGER, ["1673-143396-0000"]
WORDS = ["LongPepper", "ILLUSTRATION", "Dows\u00f6n", "\u0130stanbul", "\u6771\u4eac"]
LOCALES = ["C.UTF-8", "tr_TR.UTF-8", "de_DE.UTF-8", "ar_EG.UTF-8", "zh_CN.UTF-8", "C", "POSIX", "xx_YY.UTF-8", "tr_TR", "zh_CN.GB18030"]
GENERATE = r'''
if command -v locale-gen >/dev/null; then
  for l in "tr_TR.UTF-8 UTF-8" "de_DE.UTF-8 UTF-8" "ar_EG.UTF-8 UTF-8" "zh_CN.UTF-8 UTF-8" "tr_TR ISO-8859-9" "zh_CN.GB18030 GB18030"; do grep -qxF "$l" /etc/locale.gen 2>/dev/null || echo "$l" >> /etc/locale.gen; done
  locale-gen >/dev/null 2>&1; locale-gen tr_TR.UTF-8 de_DE.UTF-8 ar_EG.UTF-8 zh_CN.UTF-8 tr_TR zh_CN.GB18030 >/dev/null 2>&1
fi
locale -a | grep -i -e '^tr_TR' -e '^de_DE' -e '^ar_EG' -e '^zh_CN' -e '^C' -e POSIX | tr '\n' ' '
'''


def one(loc, have):
    label = f"{loc}{'' if have else ' (not installed)'}"
    S.stop_voco(); L.me(f"rm -rf {S.C}"); L.seed_config({"myWords": WORDS}); t0 = L.now()
    pid = S.start_voco(env={"LANG": loc, "LC_ALL": loc, "LANGUAGE": ""}); time.sleep(3)
    env = L.me("tr '\\0' '\\n' < /proc/$(pgrep -x voco | head -1)/environ | grep -E '^(LANG|LC_ALL|LANGUAGE)=' | tr '\\n' ' '; tr '\\0' '\\n' < /proc/$(pgrep -f 'stream_worker[.]py' | head -1)/environ | grep -E '^(LANG|LC_)' | tr '\\n' ' '")[1]
    L.check(f"{label}: VOCO and its speech worker start", bool(pid), f"{env} | {L.voco_log(6)[-300:]}")
    if not pid: return
    if L.open_terminal():
        S.dictate(PEPPER, f"{label}: listed terms are written as listed, an upper-case I included", expect=["ILLUSTRATION", "LongPepper"])
        S.dictate(DANCE, f"{label}: a listed name with a non-ASCII letter arrives letter for letter", expect=["Dows\u00f6n"])
        S.dictate(HONOR, f"{label}: British spelling applies", expect=["honour"])
        L.close_terminal()
    if S.open_settings("My words"):
        got = S.rows(); n = next((r["text"] for r in got if r["text"].endswith(" of 100")), "")
        listed = [r["name"][len("Remove "):] for r in got if r["role"] == "push button" and r["name"].startswith("Remove ")]
        L.check(f"{label}: Settings lists the entries as the file holds them", listed == WORDS, f"{n!r} {listed}")
        for text in ("ISTANBUL", "illustration", "dowson"):
            S.fill("Word or name*", text); S.press("Add", "push button", 0, 2.5); time.sleep(1.1); now = (S.read_config() or {}).get("myWords") or []
            L.check(f"{label}: {text!r} is refused as the entry it already is", text not in now, f"VOCO said {S.alerts()}; the file holds {now}")
        S.section("Updates"); time.sleep(1); L.q.shot("locale-" + loc.replace(".", "-")); L.log("Updates page:", S.said()[-400:])
        S.hide()
    c = S.read_config() or {}
    L.check(f"{label}: the settings file is still UTF-8 JSON with the same entries", c.get("myWords", [])[:len(WORDS)] == WORDS, json.dumps(c, ensure_ascii=False)[:300])
    bad = S.journal(t0, "rror|panic|Traceback|UnicodeDecode|UnicodeEncode|locale")
    if bad.strip(): L.log(f"{label}: VOCO said:\n{bad[-700:]}")


def run(P):
    rc, have = S.bash(GENERATE, root=True, timeout=300); L.log("locales in this computer:", have)
    for loc in P.get("locales", LOCALES):
        norm = loc.replace("UTF-8", "utf8").lower()
        one(loc, loc in ("C", "POSIX", "C.UTF-8") or any(norm == h.lower() or loc.lower() == h.lower() for h in have.split()))
    S.restore()
