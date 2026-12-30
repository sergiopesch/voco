#!/usr/bin/env python3
"""Offline XKB checks. Run from the repository root. Never sends any keys."""
import argparse
import collections
import ctypes as c
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from xml.etree import ElementTree

src = Path("apps/desktop/src-tauri/src/paste_keymap.rs")
xkb = c.CDLL("libxkbcommon.so.0")
ptr, uint, string = c.c_void_p, c.c_uint32, c.c_char_p
LEFT, RIGHT, INSERT, CAPS, NUM = 42, 54, 110, 58, 69  # evdev codes
choices = {LEFT: "left", RIGHT: "right", 0: "neither", -1: "unknown"}


def compile_probe(work):
    shutil.copyfile(src, work / src.name)
    shutil.copyfile(Path(__file__).with_name("probe.rs"), work / "probe.rs")
    rust = ["rustc", "--edition=2021", "probe.rs"]
    subprocess.run(rust + ["--test", "-o", "tests"], cwd=work, check=True)
    subprocess.run(["./tests", "--test-threads=1"], cwd=work, check=True)
    subprocess.run(rust + ["--crate-type", "cdylib", "-O", "-o", "probe.so"],
                   cwd=work, check=True)
    choose = c.CDLL(str(work / "probe.so")).choose
    choose.restype, choose.argtypes = c.c_int, [string, c.c_size_t]
    return choose


class Names(c.Structure):
    _fields_ = [(k, string) for k in ("rules", "model", "layout", "variant", "options")]


def api(name, ret, *args):
    f = getattr(xkb, "xkb_" + name)
    f.restype, f.argtypes = ret, args
    return f


ctx_new = api("context_new", ptr, c.c_int)
ctx_free = api("context_unref", None, ptr)
from_rules = api("keymap_new_from_names", ptr, ptr, c.POINTER(Names), c.c_int)
from_text = api("keymap_new_from_string", ptr, ptr, string, c.c_int, c.c_int)
serialize = api("keymap_get_as_string", ptr, ptr, c.c_int)
keymap_free = api("keymap_unref", None, ptr)
state_new = api("state_new", ptr, ptr)
state_free = api("state_unref", None, ptr)
step = api("state_update_key", uint, ptr, uint, c.c_int)
symbol = api("state_key_get_one_sym", uint, ptr, uint)
sym_name = api("keysym_get_name", c.c_int, uint, ptr, c.c_size_t)
mods = api("state_serialize_mods", uint, ptr, c.c_int)
group = api("state_serialize_layout", uint, ptr, c.c_int)
free = c.CDLL(None).free
free.restype, free.argtypes = None, [ptr]


def text_of(keymap):
    p = serialize(keymap, 1)  # XKB_KEYMAP_FORMAT_TEXT_V1
    if not p:
        raise RuntimeError("keymap serialization failed")
    try:
        return c.string_at(p)
    finally:
        free(p)


def make(ctx, model="pc105", layout="us,gb", variant="", option="", **replace):
    names = Names(*(s.encode() for s in ("evdev", model, layout, variant, option)))
    keymap = from_rules(ctx, c.byref(names), 0)
    if not replace or not keymap:
        return keymap
    text = text_of(keymap).decode()
    keymap_free(keymap)
    for key, body in replace.items():
        text, n = re.subn(r"key <" + key + r">\s*\{[^}]*\};",
                          f"key <{key}> {{ {body} }};", text)
        if n != 1:
            raise ValueError(f"expected one key named {key}")
    return from_text(ctx, text.encode(), 1, 0)


def replay(keymap, shift, taps=()):
    """Replay on the originating map, independently of Rust's re-parsed copy."""
    state = state_new(keymap)
    if not state:
        raise RuntimeError("state allocation failed")

    def name(key):
        out = c.create_string_buffer(128)
        if sym_name(symbol(state, key + 8), out, len(out)) < 0:
            raise ValueError("unrecognized keysym")
        return out.value.decode()

    def held():
        return mods(state, 8), group(state, 128)  # effective components

    try:
        for key in taps:
            step(state, key + 8, 1)
            step(state, key + 8, 0)
        before = held()
        first = name(shift)
        step(state, shift + 8, 1)
        second, during = name(INSERT), held()
        step(state, INSERT + 8, 1)
        step(state, INSERT + 8, 0)
        step(state, shift + 8, 0)
        return first, second, before, during, held()
    finally:
        state_free(state)


def describe(trace):
    first, second, before, during, after = trace
    return (f"{first} {second}  masks={before[0]:02x}/{during[0]:02x}/{after[0]:02x}"
            f"  groups={before[1]}/{during[1]}/{after[1]}")


def misses(trace):
    _, second, before, during, after = trace
    return second != "Insert" or during != (before[0] | 1, before[1]) or after != before


def focused(ctx, choose):
    failures = []
    def check(label, expected, candidate=LEFT, taps=(), **opts):
        km = make(ctx, **opts)
        if not km:
            raise ValueError(f"failed to compile {label}")
        try:
            wire = text_of(km) + b"\0"
            result = choose(wire, len(wire))
            tested = result if result > 0 else candidate
            trace = replay(km, tested, taps)
            print(f"{label}: choice={choices[result]} replay={choices[tested]} {describe(trace)}")
            if expected is not None and result != expected:
                raise AssertionError(f"{label} expected {choices[expected]}")
            if result > 0 and misses(trace):
                failures.append(label)
            if label == "shift:both_capslock_cancel, Caps on":
                print("  right candidate:", describe(replay(km, RIGHT, taps)))
        finally:
            keymap_free(km)

    check("stock", LEFT)
    check("left switches groups", RIGHT, option="grp:lshift_toggle")
    check("both switch groups", 0, option="grp:lshift_toggle,grp:rshift_toggle")
    check("left types t", RIGHT, LFSH="symbols[1]=[ t ], actions[1]=[ NoAction() ]")
    check("left is inert", RIGHT, LFSH="symbols[1]=[ Shift_L ], actions[1]=[ NoAction() ]")
    check("right holds Control", 0, candidate=RIGHT, option="grp:lshift_toggle",
          RTSH="symbols[1]=[ Shift_R ], actions[1]=[ SetMods(modifiers=Control) ]")
    check("second layout types t", RIGHT, LFSH="[ Shift_L ], [ t ]")
    check("Insert remapped", 0, INS="[ Delete ]")
    if choose(b"invalid", 7) != -1:
        raise AssertionError("malformed map should return unknown")
    print("malformed input: choice=unknown")
    print("Lock-state observations")
    check("stock, Caps on", None, taps=(CAPS,))
    for option in ("shift:both_capslock_cancel", "shift:breaks_caps"):
        check(option + ", Caps off", None, option=option)
        check(option + ", Caps on", None, option=option, taps=(CAPS,))
    check("custom letter, Caps on", None, taps=(CAPS,),
          LFSH='type="ALPHABETIC", symbols[1]=[ Shift_L, t ], '
               'actions[1]=[ SetMods(modifiers=Shift), NoAction() ]')

    for label, taps in (("off", ()), ("on", (CAPS,))):
        check("custom Insert, Caps " + label, None, taps=taps,
              INS='type="ALPHABETIC", [ Delete, Insert ]')
    print("Accepted gestures missing Shift+Insert or changing state:", failures)
    return failures


def stock_rules():
    cases = {}
    for base in ("evdev", "evdev.extras"):
        xml = ElementTree.parse(f"/usr/share/X11/xkb/rules/{base}.xml")
        for node in xml.findall(".//layoutList/layout"):
            layout = node.findtext("configItem/name")
            for variant in [""] + [v.text for v in node.findall("variantList/variant/configItem/name")]:
                cases[f"layout {layout} {variant}".rstrip()] = dict(layout=layout, variant=variant)
        for option in xml.findall(".//option/configItem/name"):
            for layout in ("us", "us,gb"):
                cases[f"option {layout} {option.text}"] = dict(layout=layout, option=option.text)
        for model in xml.findall(".//modelList/model/configItem/name"):
            cases[f"model {model.text}"] = dict(layout="us", model=model.text)
    return cases


def sweep(ctx, choose):
    counts, errors = collections.Counter(), collections.Counter()
    for label, args in stock_rules().items():
        keymap = make(ctx, **args)
        if not keymap:
            counts["unavailable"] += 1
            print("unavailable", label)
            continue
        try:
            wire = text_of(keymap) + b"\0"
            shift = choose(wire, len(wire))
            counts[choices[shift]] += 1
            if shift != LEFT:
                print(choices[shift], label)
            if shift <= 0:
                continue
            for taps in ((), (CAPS,), (NUM,), (CAPS, NUM)):
                trace = replay(keymap, shift, taps)
                if misses(trace):
                    errors[label, describe(trace)] += 1
        finally:
            keymap_free(keymap)
    print(f"{sum(counts.values())} cases", dict(counts))
    print(f"{sum(errors.values())} replays changed state or missed Shift+Insert")
    for (label, trace), n in sorted(errors.items()):
        print(f"{n}x {label} {trace}")
    return errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock", action="store_true", help="also scan installed evdev rules")
    parser.add_argument("--strict", action="store_true", help="fail on accepted gestures that miss")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        choose = compile_probe(Path(tmp))
        ctx = ctx_new(3)  # no user include paths or environment-supplied names
        if not ctx:
            raise RuntimeError("context allocation failed")
        api("context_set_log_level", None, ptr, c.c_int)(ctx, 10)
        try:
            include = api("context_include_path_append", c.c_int, ptr, string)
            if not include(ctx, b"/usr/share/X11/xkb"):
                raise RuntimeError("system XKB rules unavailable")
            failed = bool(focused(ctx, choose))
            if args.stock:
                failed |= bool(sweep(ctx, choose))
            if args.strict and failed:
                raise SystemExit(1)
        finally:
            ctx_free(ctx)
