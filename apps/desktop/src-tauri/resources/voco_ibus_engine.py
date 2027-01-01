#!/usr/bin/python3
"""Persistent VOCO IBus shortcut engine.

IBus owns this process after the user explicitly enables the packaged VOCO
input source.  The VOCO app connects over a private same-user socket to poll
the dictation shortcut; protocol 6 rejects every text operation.  The engine
never changes the desktop's active input source, reads surrounding text, or
requests deletion from a target application.
"""

from __future__ import annotations

import signal
import secrets
import time
import unicodedata
from typing import Any, Optional

import gi

gi.require_version("IBus", "1.0")
from gi.repository import GLib, IBus  # noqa: E402

from voco_ibus_protocol import (  # noqa: E402
    PROTOCOL_VERSION,
    PrivateSocketServer,
    ProtocolError,
)


ENGINE_NAME = "voco"
ENGINE_BUS_NAME = "org.freedesktop.IBus.Voco"
ENGINE_PATH_PREFIX = "/org/freedesktop/IBus/Voco/Engine/"
SHORTCUT_MODIFIER_NAMES = {
    "ALT": "alt",
    "OPTION": "alt",
    "CONTROL": "control",
    "CTRL": "control",
    "COMMAND": "super",
    "CMD": "super",
    "SUPER": "super",
    "COMMANDORCONTROL": "control",
    "COMMANDORCTRL": "control",
    "CMDORCTRL": "control",
    "CMDORCONTROL": "control",
    "SHIFT": "shift",
}
SHORTCUT_KEY_NAMES = {
    "BACKQUOTE": "grave",
    "`": "grave",
    "BACKSLASH": "backslash",
    "\\": "backslash",
    "BRACKETLEFT": "bracketleft",
    "[": "bracketleft",
    "BRACKETRIGHT": "bracketright",
    "]": "bracketright",
    "PAUSE": "Pause",
    "PAUSEBREAK": "Pause",
    "COMMA": "comma",
    ",": "comma",
    "EQUAL": "equal",
    "=": "equal",
    "MINUS": "minus",
    "-": "minus",
    "PERIOD": "period",
    ".": "period",
    "QUOTE": "apostrophe",
    "'": "apostrophe",
    "SEMICOLON": "semicolon",
    ";": "semicolon",
    "SLASH": "slash",
    "/": "slash",
    "BACKSPACE": "BackSpace",
    "CAPSLOCK": "Caps_Lock",
    "ENTER": "Return",
    "SPACE": "space",
    "TAB": "Tab",
    "DELETE": "Delete",
    "END": "End",
    "HOME": "Home",
    "INSERT": "Insert",
    "PAGEDOWN": "Page_Down",
    "PAGEUP": "Page_Up",
    "PRINTSCREEN": "Print",
    "SCROLLLOCK": "Scroll_Lock",
    "ARROWDOWN": "Down",
    "DOWN": "Down",
    "ARROWLEFT": "Left",
    "LEFT": "Left",
    "ARROWRIGHT": "Right",
    "RIGHT": "Right",
    "ARROWUP": "Up",
    "UP": "Up",
    "NUMLOCK": "Num_Lock",
    "ESCAPE": "Escape",
    "ESC": "Escape",
}
MEDIA_SHORTCUT_KEYVALS = {
    "AUDIOVOLUMEDOWN": getattr(IBus, "KEY_AudioLowerVolume", 0),
    "VOLUMEDOWN": getattr(IBus, "KEY_AudioLowerVolume", 0),
    "AUDIOVOLUMEUP": getattr(IBus, "KEY_AudioRaiseVolume", 0),
    "VOLUMEUP": getattr(IBus, "KEY_AudioRaiseVolume", 0),
    "AUDIOVOLUMEMUTE": getattr(IBus, "KEY_AudioMute", 0),
    "VOLUMEMUTE": getattr(IBus, "KEY_AudioMute", 0),
    "MEDIAPLAY": getattr(IBus, "KEY_AudioPlay", 0),
    "MEDIAPAUSE": getattr(IBus, "KEY_AudioPause", 0),
    "MEDIAPLAYPAUSE": getattr(IBus, "KEY_AudioPlay", 0),
    "MEDIASTOP": getattr(IBus, "KEY_AudioStop", 0),
    "MEDIATRACKNEXT": getattr(IBus, "KEY_AudioNext", 0),
    "MEDIATRACKPREV": getattr(IBus, "KEY_AudioPrev", 0),
    "MEDIATRACKPREVIOUS": getattr(IBus, "KEY_AudioPrev", 0),
}
SHIFTED_KEYVAL_NAMES = {
    "exclam": "1",
    "at": "2",
    "numbersign": "3",
    "dollar": "4",
    "percent": "5",
    "asciicircum": "6",
    "ampersand": "7",
    "asterisk": "8",
    "parenleft": "9",
    "parenright": "0",
    "underscore": "minus",
    "plus": "equal",
    "braceleft": "bracketleft",
    "braceright": "bracketright",
    "bar": "backslash",
    "colon": "semicolon",
    "quotedbl": "apostrophe",
    "less": "comma",
    "greater": "period",
    "question": "slash",
    "asciitilde": "grave",
}
# The evdev codes, which IBus sends beside each keysym, of the keys that type
# these characters on a US keyboard, by the character's own keysym.
US_KEYCODES = {
    ord(character): code
    for first, row in ((2, "1234567890-="), (16, "qwertyuiop[]"), (30, "asdfghjkl;'`"), (43, "\\zxcvbnm,./"))
    for code, character in enumerate(row, first)
}
DIGIT_KEYVALS = range(ord("0"), ord("9") + 1)
LETTER_KEYVALS = range(ord("a"), ord("z") + 1)
# The signs that one-handed Dvorak and Colemak Wide have in the number row, with
# those digits on other keys. AZERTY's - and ' are on the digits' own keys.
MOVED_SIGN_KEYVALS = frozenset(map(ord, "[]=/"))
# The number pad's keysyms by evdev code. Settings names those keys by where
# they are: Num Lock, Shift and the layout change what they type. Each keysym
# is its character's code plus 0xff80.
NUMBER_PAD_KEYVALS = {
    code: 0xFF80 + ord(character)
    for first, row in ((55, "*"), (71, "789-456+1230."), (96, "\r"), (98, "/"), (117, "="))
    for code, character in enumerate(row, first)
}
SENSITIVE_INPUT_HINT_MASK = int(IBus.InputHints.PRIVATE) | int(
    getattr(IBus.InputHints, "HIDDEN_TEXT", 0)
)
# Older GI bindings may not expose the symbolic TERMINAL member even though
# the stable IBus enum value is 10. Comparing raw values keeps import working
# there while preserving fail-closed terminal handling.
_TERMINAL_INPUT_PURPOSE_VALUE = int(
    getattr(IBus.InputPurpose, "TERMINAL", 10)
)
DISALLOWED_PREEDIT_PURPOSE_VALUES = frozenset(
    {
        int(IBus.InputPurpose.PASSWORD),
        int(IBus.InputPurpose.PIN),
        _TERMINAL_INPUT_PURPOSE_VALUE,
    }
)
KNOWN_INPUT_HINT_MASK = SENSITIVE_INPUT_HINT_MASK
for _input_hint_name in (
    "SPELLCHECK",
    "NO_SPELLCHECK",
    "WORD_COMPLETION",
    "LOWERCASE",
    "UPPERCASE_CHARS",
    "UPPERCASE_WORDS",
    "UPPERCASE_SENTENCES",
    "INHIBIT_OSK",
    "VERTICAL_WRITING",
    "EMOJI",
    "NO_EMOJI",
):
    KNOWN_INPUT_HINT_MASK |= int(getattr(IBus.InputHints, _input_hint_name, 0))


class VocoCoordinator:
    """Serializes one app connection, dictation lease, and input context."""

    def __init__(self) -> None:
        self.focused_engine: Optional[VocoEngine] = None
        self.focus_lost = False
        self.shortcut_armed_until = 0.0
        self.shortcut_specs = ()
        self.shortcut_config = None
        # While VOCO dictates it holds Shift for each paste, and a press that
        # lands there carries it: the shortcut counts with Shift too.
        self.dictating = False
        # The number of the key that last started a dictation. What it types
        # with Shift can be another key's symbol on another layout.
        self.start_keycode = 0
        self.trigger_to_deliver = None
        self.consumed_shortcut_keys: set[int] = set()

    def poll_trigger(self, hotkey: Any, dictating: Any = False) -> dict[str, Any]:
        if not isinstance(hotkey, str) or _parse_session_hotkey(hotkey) is None:
            raise ValueError("a valid modified dictation hotkey is required")
        if hotkey != self.shortcut_config:
            self.shortcut_specs = session_control_hotkey_specs(hotkey)
            self.shortcut_config = hotkey
            self.start_keycode = 0
            self.trigger_to_deliver = None
        self.dictating = dictating is True
        engine = self.focused_engine
        armed = bool(engine and engine.focus_active and engine.can_accept_preedit)
        # A negative poll is an explicit disarm acknowledgment to native. Do
        # not silently become consuming on later focus changes before renewal.
        self.shortcut_armed_until = time.monotonic() + 1.0 if armed else 0.0
        trigger = self.trigger_to_deliver
        self.trigger_to_deliver = None
        return {"armed": armed, "trigger": trigger}

    def consume_shortcut(
        self, engine: "VocoEngine", keyval: int, state: int, keycode: int = 0
    ) -> bool:
        keyval = NUMBER_PAD_KEYVALS.get(keycode, keyval)
        # A key held as VOCO's Shift comes or goes types something else, so its
        # number says that it is still the same press.
        key = keycode or int(IBus.keyval_to_lower(keyval))
        if int(state) & int(IBus.ModifierType.RELEASE_MASK):
            if key in self.consumed_shortcut_keys:
                self.consumed_shortcut_keys.discard(key)
                return True
            return False
        available = (time.monotonic() < self.shortcut_armed_until
                     and engine is self.focused_engine and engine.focus_active
                     and engine.can_accept_preedit)
        if key in self.consumed_shortcut_keys:
            if available and any(_matches_session_hotkey(keyval, state, hotkey, self.dictating, keycode,
                                                         self.start_keycode)
                                 for hotkey in self.shortcut_specs):
                return True  # A held matching chord must not create another toggle.
            # A lost release must never capture later ordinary typing, a changed
            # chord, or input after the client heartbeat has expired.
            self.consumed_shortcut_keys.discard(key)
        if not available:
            return False
        for hotkey in self.shortcut_specs:
            if _matches_session_hotkey(keyval, state, hotkey, self.dictating, keycode,
                                       self.start_keycode):
                token = secrets.token_hex(24)
                self.trigger_to_deliver = {"triggerId": token,
                                           "mode": "dictation"}
                self.consumed_shortcut_keys.add(key)
                if not self.dictating:
                    self.start_keycode = keycode
                return True
        return False

    def activate_engine(self, engine: "VocoEngine") -> None:
        if self.focused_engine is not None and self.focused_engine is not engine:
            self.consumed_shortcut_keys.clear()
            self.focus_lost = True
        self.focused_engine = engine

    def deactivate_engine(self, engine: "VocoEngine") -> None:
        if self.focused_engine is engine:
            self.consumed_shortcut_keys.clear()
            self.focused_engine = None

    def disconnect_client(self) -> None:
        self.shortcut_armed_until = 0.0
        self.dictating = False
        self.trigger_to_deliver = None


class VocoEngine(IBus.Engine):
    def __init__(
        self,
        bus: IBus.Bus,
        object_path: str,
        coordinator: VocoCoordinator,
    ) -> None:
        kwargs: dict[str, Any] = {
            "connection": bus.get_connection(),
            "object_path": object_path,
        }
        if hasattr(IBus.Engine.props, "has_focus_id"):
            kwargs["has_focus_id"] = True
        super().__init__(**kwargs)
        self.coordinator = coordinator
        self.context_revision = 0
        self.focus_active = False
        self.focus_identity: Optional[tuple[str, ...]] = None
        self._voco_target_identity: Optional[tuple[str, ...]] = None
        self._voco_target_capabilities = 0
        # With a global IBus engine, one engine instance is reused across real
        # input contexts and IBus's internal client="fake" proxy. Content type
        # and capability proof therefore belongs to one exact real focus epoch,
        # not to this Python object or to the proxy. IBus also synthesizes the
        # default FREE_FORM/NONE tuple for an untyped context, which is
        # indistinguishable from an explicit default at this callback. Every
        # focus epoch must first provide fresh non-default, known, safe metadata;
        # an ambiguous default always revokes proof, even within that epoch.
        self._voco_input_purpose = IBus.InputPurpose.FREE_FORM
        self._voco_input_hints = int(IBus.InputHints.NONE)
        self._voco_content_type_observed = False
        self._voco_content_type_known = False
        self._voco_content_type_established = False
        self._voco_content_type_revision: Optional[int] = None
        self._voco_destroyed = False

    def do_process_key_event(self, keyval: int, keycode: int, state: int) -> bool:
        return self.coordinator.consume_shortcut(self, keyval, state, keycode)

    def do_focus_in(self) -> None:
        self._enter_focus(("legacy",))
        self.coordinator.activate_engine(self)

    def do_focus_in_id(self, object_path: str, client: str) -> None:
        self._enter_focus(("id", object_path, client))
        self.coordinator.activate_engine(self)

    def do_focus_out(self) -> None:
        self._leave_focus()
        self.coordinator.deactivate_engine(self)

    def do_focus_out_id(self, _object_path: str) -> None:
        self._leave_focus()
        self.coordinator.deactivate_engine(self)

    def _enter_focus(self, identity: tuple[str, ...]) -> None:
        if not self.focus_active:
            self._adopt_focus_target(identity)
            self.context_revision += 1
            self.focus_active = True
            self.focus_identity = identity
            self._clear_content_type_observation()
            return
        if self.focus_identity == ("legacy",) and identity[0] == "id":
            # Some clients deliver the legacy callback immediately before the
            # ID-bearing callback for the same focus transition.
            self._adopt_focus_target(identity)
            self.focus_identity = identity
            return
        if identity == ("legacy",) or identity == self.focus_identity:
            return

        self._replace_focus_identity(identity)

    def _replace_focus_identity(self, identity: tuple[str, ...]) -> None:
        # A target changed without a matching focus-out. Revoke the old
        # context's content proof before it can arm another shortcut.
        self.context_revision += 1
        self.focus_identity = identity
        self._adopt_focus_target(identity)
        self._clear_content_type_observation()
        self.coordinator.deactivate_engine(self)

    def _adopt_focus_target(self, identity: tuple[str, ...]) -> None:
        if self._is_fake_focus(identity):
            return
        if identity != self._voco_target_identity:
            self._voco_target_identity = identity
            # Capabilities are engine transport state. IBus deduplicates equal
            # SetCapabilities values across contexts; fresh content metadata,
            # identity and revision independently establish target eligibility.
            self._clear_content_type_observation()

    @staticmethod
    def _is_fake_focus(identity: Optional[tuple[str, ...]]) -> bool:
        return bool(
            identity is not None
            and len(identity) >= 3
            and identity[0] == "id"
            and identity[2] == "fake"
        )

    def _focus_routes_to_target(self) -> bool:
        # IBus's internal client="fake" context represents background or
        # desktop focus, not an alias for the last real editor. Retain the real
        # target identity and capability cache across that transition, but
        # require new content proof before routing preedit after focus returns.
        return (
            self._voco_target_identity is not None
            and self.focus_identity == self._voco_target_identity
        )

    def _leave_focus(self) -> None:
        if self.focus_active:
            self.context_revision += 1
        self.focus_active = False
        self.focus_identity = None
        self._clear_content_type_observation()

    def do_enable(self) -> None:
        pass

    def do_disable(self) -> None:
        self._leave_focus()
        self.coordinator.deactivate_engine(self)

    def do_destroy(self) -> None:
        if self._voco_destroyed:
            return
        self._voco_destroyed = True
        try:
            self._leave_focus()
            self.coordinator.deactivate_engine(self)
        finally:
            super().destroy()

    @property
    def can_accept_preedit(self) -> bool:
        preedit_supported = bool(
            self._voco_target_capabilities & int(IBus.Capabilite.PREEDIT_TEXT)
        )
        purpose_is_disallowed = (
            self._voco_input_purpose is not None
            and int(self._voco_input_purpose)
            in DISALLOWED_PREEDIT_PURPOSE_VALUES
        )
        sensitive_hint = bool(int(self._voco_input_hints) & SENSITIVE_INPUT_HINT_MASK)
        content_type_is_current = (
            self._voco_content_type_revision == self.context_revision
        )
        return (
            self._focus_routes_to_target()
            and preedit_supported
            and content_type_is_current
            and self._voco_content_type_observed
            and self._voco_content_type_known
            and self._voco_content_type_established
            and not purpose_is_disallowed
            and not sensitive_hint
        )

    def do_set_capabilities(self, capabilities: int) -> None:
        if not self._is_fake_focus(self.focus_identity):
            self._voco_target_capabilities = int(capabilities)

    def do_set_content_type(self, purpose: int, hints: int) -> None:
        raw_hints = int(hints)
        self._voco_content_type_observed = True
        raw_purpose = int(purpose)
        try:
            self._voco_input_purpose = IBus.InputPurpose(raw_purpose)
            self._voco_content_type_known = not bool(
                raw_hints & ~KNOWN_INPUT_HINT_MASK
            )
        except (TypeError, ValueError, OverflowError):
            self._voco_input_purpose = None
            self._voco_content_type_known = False
        self._voco_input_hints = raw_hints
        callback_has_target_provenance = (
            self.focus_active
            and self.focus_identity == self._voco_target_identity
        )
        is_synthesized_default = (
            raw_purpose == int(IBus.InputPurpose.FREE_FORM)
            and raw_hints == int(IBus.InputHints.NONE)
        )
        metadata_is_safe = (
            self._voco_content_type_known
            and self._voco_input_purpose is not None
            and int(self._voco_input_purpose)
            not in DISALLOWED_PREEDIT_PURPOSE_VALUES
            and not raw_hints & SENSITIVE_INPUT_HINT_MASK
        )
        if (
            not metadata_is_safe
            or not callback_has_target_provenance
            or is_synthesized_default
        ):
            # Metadata delivered outside the real target context cannot renew
            # that target's proof. In particular, the internal fake proxy must
            # never turn its own defaults into authority for an editor. Unsafe
            # or ambiguous metadata also revokes establishment so a later
            # default cannot launder an unverified or sensitive context.
            self._voco_content_type_established = False
        else:
            self._voco_content_type_established = True
        self._voco_content_type_revision = (
            self.context_revision
            if (
                self.focus_active
                and self._voco_content_type_established
                and metadata_is_safe
            )
            else None
        )

    def _clear_content_type_observation(self) -> None:
        self._voco_content_type_observed = False
        self._voco_content_type_known = False
        self._voco_content_type_established = False
        self._voco_content_type_revision = None


class VocoFactory(IBus.Factory):
    def __init__(self, bus: IBus.Bus, coordinator: VocoCoordinator) -> None:
        super().__init__(connection=bus.get_connection(), object_path=IBus.PATH_FACTORY)
        self.bus = bus
        self.coordinator = coordinator
        self.next_engine_id = 1

    def do_create_engine(self, engine_name: str) -> VocoEngine:
        if engine_name != ENGINE_NAME:
            raise RuntimeError("unknown VOCO engine")
        path = f"{ENGINE_PATH_PREFIX}{self.next_engine_id}"
        self.next_engine_id += 1
        return VocoEngine(self.bus, path, self.coordinator)


def is_positive_integer(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _shortcut_keyval(raw_name: str) -> Optional[int]:
    name = raw_name.strip().upper()
    if len(name) == 1 and (name.isalpha() or name.isdigit()):
        keyval = IBus.keyval_from_name(name.lower())
    elif name.startswith("KEY") and len(name) == 4 and name[-1].isalpha():
        keyval = IBus.keyval_from_name(name[-1].lower())
    elif name.startswith("DIGIT") and len(name) == 6 and name[-1].isdigit():
        keyval = IBus.keyval_from_name(name[-1])
    elif name.startswith("F") and name[1:].isdigit() and 1 <= int(name[1:]) <= 24:
        keyval = IBus.keyval_from_name(name)
    elif name in MEDIA_SHORTCUT_KEYVALS:
        keyval = MEDIA_SHORTCUT_KEYVALS[name]
    else:
        numpad_names = {
            **{f"NUMPAD{digit}": f"KP_{digit}" for digit in range(10)},
            **{f"NUM{digit}": f"KP_{digit}" for digit in range(10)},
            "NUMPADADD": "KP_Add",
            "NUMADD": "KP_Add",
            "NUMPADPLUS": "KP_Add",
            "NUMPLUS": "KP_Add",
            "NUMPADDECIMAL": "KP_Decimal",
            "NUMDECIMAL": "KP_Decimal",
            "NUMPADDIVIDE": "KP_Divide",
            "NUMDIVIDE": "KP_Divide",
            "NUMPADENTER": "KP_Enter",
            "NUMENTER": "KP_Enter",
            "NUMPADEQUAL": "KP_Equal",
            "NUMEQUAL": "KP_Equal",
            "NUMPADMULTIPLY": "KP_Multiply",
            "NUMMULTIPLY": "KP_Multiply",
            "NUMPADSUBTRACT": "KP_Subtract",
            "NUMSUBTRACT": "KP_Subtract",
        }
        keysym_name = numpad_names.get(name, SHORTCUT_KEY_NAMES.get(name))
        if keysym_name is None:
            return None
        keyval = IBus.keyval_from_name(keysym_name)
    if not keyval or keyval == int(getattr(IBus, "KEY_VoidSymbol", 0xFFFFFF)):
        return None
    return int(IBus.keyval_to_lower(keyval))


def _parse_session_hotkey(value: str) -> Optional[tuple[frozenset[str], int]]:
    parts = [part.strip() for part in value.split("+")]
    if not parts or any(not part for part in parts):
        return None
    modifiers: set[str] = set()
    for part in parts[:-1]:
        modifier = SHORTCUT_MODIFIER_NAMES.get(part.upper())
        if modifier is None:
            return None
        modifiers.add(modifier)
    if modifiers.isdisjoint({"alt", "control", "super"}):
        return None
    if parts[-1].upper() in SHORTCUT_MODIFIER_NAMES:
        return None
    keyval = _shortcut_keyval(parts[-1])
    if keyval is None:
        return None
    return frozenset(modifiers), keyval


def _event_shortcut_modifiers(state: int) -> Optional[frozenset[str]]:
    state = int(state)
    # MOD3/MOD5 commonly carry layout-specific modifiers (for example
    # AltGr). They are not accepted by VOCO's shortcut parser and must not
    # make a normal text key look like a control shortcut.
    unsupported_mask = int(IBus.ModifierType.MOD3_MASK) | int(
        IBus.ModifierType.MOD5_MASK
    )
    if state & unsupported_mask:
        return None
    modifiers: set[str] = set()
    if state & int(IBus.ModifierType.SHIFT_MASK):
        modifiers.add("shift")
    if state & int(IBus.ModifierType.CONTROL_MASK):
        modifiers.add("control")
    if state & int(IBus.ModifierType.MOD1_MASK):
        modifiers.add("alt")
    super_mask = (
        int(IBus.ModifierType.MOD4_MASK)
        | int(getattr(IBus.ModifierType, "SUPER_MASK", 0))
        | int(getattr(IBus.ModifierType, "HYPER_MASK", 0))
        | int(getattr(IBus.ModifierType, "META_MASK", 0))
    )
    if state & super_mask:
        modifiers.add("super")
    return frozenset(modifiers)


def _event_shortcut_keyval(keyval: int) -> int:
    keysym_name = IBus.keyval_name(keyval)
    base_name = SHIFTED_KEYVAL_NAMES.get(keysym_name)
    if base_name is not None:
        keyval = IBus.keyval_from_name(base_name)
    return int(IBus.keyval_to_lower(keyval))


def _types_other_script_on(keyval: int, keycode: int, expected_keyval: int) -> bool:
    """A layout without Latin letters types its own on the shortcut's key, and
    the armed engine keeps every other route from taking it there. A Latin
    layout names its keys itself, wherever they are."""
    if keycode != US_KEYCODES.get(expected_keyval):
        return False
    character = IBus.keyval_to_unicode(keyval)
    return (
        len(character) == 1
        and unicodedata.category(character)[0] in "LMN"
        and not character.isascii()
        and not unicodedata.name(character, "LATIN").startswith("LATIN")
        # Latin layouts have ² and º on the keys of US signs. Greek starts here.
        and (chr(expected_keyval).isalnum() or character >= "\u0370")
    )


def _is_shortcut_key(
    keyval: int, keycode: int, state: int, expected_keyval: int
) -> bool:
    shifted = int(state) & int(IBus.ModifierType.SHIFT_MASK)
    # What a digit's key types differs by layout: AZERTY types 1 only with
    # Shift, and German types ( on the 8 where US types it on the 9. The key's
    # place says which digit it is, unless it types a digit itself, or a letter
    # or sign that the shortcut is recorded as. With Shift, German types / and =
    # on its 7 and 0.
    if keycode and expected_keyval in DIGIT_KEYVALS:
        if keyval in DIGIT_KEYVALS:
            return keyval == expected_keyval
        if (int(IBus.keyval_to_lower(keyval)) in LETTER_KEYVALS
                or not shifted and keyval in MOVED_SIGN_KEYVALS):
            return False
        return keycode == US_KEYCODES[expected_keyval]
    return (_event_shortcut_keyval(keyval) == expected_keyval
            or _types_other_script_on(keyval, keycode, expected_keyval))


def session_control_hotkey_specs(
    dictation_hotkey: str,
) -> tuple[tuple[frozenset[str], int], ...]:
    specification = _parse_session_hotkey(dictation_hotkey)
    return () if specification is None else (specification,)


def _matches_session_hotkey(
    keyval: int,
    state: int,
    expected: tuple[frozenset[str], int],
    shift_may_be_vocos: bool = False,
    keycode: int = 0,
    start_keycode: int = 0,
) -> bool:
    actual_modifiers = _event_shortcut_modifiers(state)
    if actual_modifiers is None:
        return False
    expected_modifiers, expected_keyval = expected
    if actual_modifiers != expected_modifiers:
        if not shift_may_be_vocos or actual_modifiers != expected_modifiers | {"shift"}:
            return False
        if keycode and keycode == start_keycode:
            return True
    return _is_shortcut_key(keyval, keycode, state, expected_keyval)


EXACT_FIELD_REQUIRED = (
    "Automatic IBus delivery is disabled because the original text field cannot be verified. "
    "Recording remains available; review and copy the transcript in VOCO."
)


def dispatch_command(
    coordinator: VocoCoordinator,
    command: dict[str, Any],
) -> dict[str, Any]:
    operation = command.get("operation")
    # IBus authenticates an input context, which can span multiple editable
    # elements. No public mutation may infer element ownership from that context.
    # Keep the coordinator's pure policy separate from this transport boundary.
    if operation in {"start", "update", "commit", "checkpoint", "finish-canonical", "cancel"}:
        raise RuntimeError(EXACT_FIELD_REQUIRED)
    if operation == "poll-trigger":
        return coordinator.poll_trigger(command.get("hotkey"), command.get("dictating"))
    if operation in {"hello", "status"}:
        # Protocol 6 has no insertion session. Earlier protocol 6 apps decode
        # these keys and require ready, engineActive and focusLost; this app
        # reads only ready.
        return {
            "ready": False,
            "setupState": "safety-disabled",
            "sessionId": None,
            "engineActive": False,
            "focusLost": coordinator.focus_lost,
            "progressiveCommitActive": False,
            "committedCharacterCount": 0,
            "ownershipIntact": False,
            "finalizationOutcome": None,
            "error": EXACT_FIELD_REQUIRED,
        }
    raise ValueError("unsupported operation")


def main() -> int:
    IBus.init()
    loop = GLib.MainLoop()
    bus = IBus.Bus()
    if not bus.is_connected():
        return 1

    coordinator = VocoCoordinator()
    _factory = VocoFactory(bus, coordinator)
    name_reply = IBus.BusRequestNameReply(bus.request_name(ENGINE_BUS_NAME, 0))
    if name_reply not in {
        IBus.BusRequestNameReply.PRIMARY_OWNER,
        IBus.BusRequestNameReply.ALREADY_OWNER,
    }:
        return 1

    server = PrivateSocketServer()
    try:
        listener = server.start()
    except (OSError, ProtocolError):
        return 1

    def disconnect_client() -> None:
        coordinator.disconnect_client()
        server.disconnect()

    def handle_client(_source: Any, condition: GLib.IOCondition) -> bool:
        if condition & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            disconnect_client()
            return GLib.SOURCE_REMOVE
        try:
            commands = server.receive()
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except (EOFError, OSError, ProtocolError):
            disconnect_client()
            return GLib.SOURCE_REMOVE

        for command in commands:
            request_id = command.get("id")
            close_after_response = False
            try:
                if not is_positive_integer(request_id):
                    close_after_response = True
                    raise ProtocolError("request id must be a positive integer")
                if (
                    not isinstance(command.get("version"), int)
                    or isinstance(command.get("version"), bool)
                    or command.get("version") != PROTOCOL_VERSION
                ):
                    close_after_response = True
                    raise ProtocolError("unsupported VOCO input method protocol version")
                if not server.negotiated:
                    if command.get("operation") != "hello":
                        close_after_response = True
                        raise ProtocolError("protocol hello must be the first request")
                    server.negotiated = True
                result = dispatch_command(coordinator, command)
                server.send(
                    {
                        "version": PROTOCOL_VERSION,
                        "id": request_id,
                        "ok": True,
                        "result": result,
                    }
                )
            except Exception as error:
                try:
                    server.send(
                        {
                            "version": PROTOCOL_VERSION,
                            "id": request_id,
                            "ok": False,
                            "error": str(error),
                        }
                    )
                except (OSError, ProtocolError):
                    close_after_response = True
            if close_after_response:
                disconnect_client()
                return GLib.SOURCE_REMOVE
        return GLib.SOURCE_CONTINUE

    def handle_listener(_source: Any, condition: GLib.IOCondition) -> bool:
        if condition & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            loop.quit()
            return GLib.SOURCE_REMOVE
        try:
            client = server.accept()
        except BlockingIOError:
            return GLib.SOURCE_CONTINUE
        except (OSError, ProtocolError):
            return GLib.SOURCE_CONTINUE
        if client is not None:
            GLib.io_add_watch(
                client.fileno(),
                GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
                handle_client,
            )
        return GLib.SOURCE_CONTINUE

    def stop() -> None:
        try:
            coordinator.disconnect_client()
        finally:
            server.close()
            loop.quit()

    GLib.io_add_watch(
        listener.fileno(),
        GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
        handle_listener,
    )
    bus.connect("disconnected", lambda *_args: stop())
    signal.signal(signal.SIGTERM, lambda *_args: stop())
    signal.signal(signal.SIGINT, lambda *_args: stop())
    loop.run()
    server.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
