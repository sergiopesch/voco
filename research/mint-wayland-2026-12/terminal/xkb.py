"""Map VOCO's Linux keys through stock evdev rules. No keyboard/session used."""

import collections
import xml.etree.ElementTree as ET
from ctypes import (
    CDLL,
    POINTER,
    Structure,
    byref,
    c_char_p,
    c_int,
    c_size_t,
    c_uint,
    c_void_p,
    create_string_buffer,
)

x = CDLL("libxkbcommon.so.0")
P = c_void_p
I = c_int
U = c_uint
S = c_char_p


class Names(Structure):
    _fields_ = [(v, S) for v in ("rules", "model", "layout", "variant", "options")]


def api(name, ret, *args):
    fun = getattr(x, "xkb_" + name)
    fun.restype = ret
    fun.argtypes = list(args)
    return fun


ctx = api("context_new", P, I)(2)  # no environment names
api("context_set_log_level", None, P, I)(ctx, 10)
compile_keymap = api("keymap_new_from_names", P, P, POINTER(Names), I)
make_state = api("state_new", P, P)
symbol = api("state_key_get_one_sym", U, P, U)
change = api("state_update_key", U, P, U, I)
release_state = api("state_unref", None, P)
release_keymap = api("keymap_unref", None, P)
active = api("state_mod_name_is_active", I, P, S, U)
keysym_name = api("keysym_get_name", I, U, P, c_size_t)


def name(sym):
    buf = create_string_buffer(128)
    keysym_name(sym, buf, len(buf))
    return buf.value.decode()


def probe(model="pc105", layout="us", variant="", option=""):
    names = Names(
        b"evdev", model.encode(), layout.encode(), variant.encode(), option.encode()
    )
    key = compile_keymap(ctx, byref(names), 0)
    if not key:
        return ("Unavailable", "", "")
    st = make_state(key)
    try:
        shift = 42 + 8
        ins = 110 + 8
        one = name(symbol(st, shift))
        change(st, shift, 1)
        two = name(symbol(st, ins))
        flags = (
            "+".join(
                n
                for n in ("Shift", "Control", "Mod1", "Mod4", "Mod5", "Lock")
                if active(st, n.encode(), 8)
            )
            or "none"
        )
        change(st, ins, 1)
        change(st, ins, 0)
        change(st, shift, 0)
        return one, two, flags
    finally:
        release_state(st)
        release_keymap(key)


trials = {}
for base in ("evdev", "evdev.extras"):
    xml = ET.parse("/usr/share/X11/xkb/rules/" + base + ".xml")
    for l in xml.findall(".//layoutList/layout"):
        layout = l.findtext("configItem/name")
        for v in [""] + [
            e.text for e in l.findall("variantList/variant/configItem/name")
        ]:
            trials["layout " + layout + " " + v] = probe(layout=layout, variant=v)
    for opt in xml.findall(".//option/configItem/name"):
        for layout in ["us", "us,gb"]:
            trials["option " + layout + " " + opt.text] = probe(
                layout=layout, option=opt.text
            )
    for model in xml.findall(".//modelList/model/configItem/name"):
        trials["model " + model.text] = probe(model=model.text)
results = collections.Counter(trials.values())
print("cases", len(trials))
print(results)
for k, v in trials.items():
    if v != ("Shift_L", "Insert", "Shift"):
        print(k, v)
print("leading printable t", sum(v[0] == "t" for v in trials.values()))
