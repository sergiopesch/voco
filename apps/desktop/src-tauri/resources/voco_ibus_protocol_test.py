from __future__ import annotations

import json
import os
import re
import socket
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from voco_ibus_protocol import (
    MAX_REQUEST_BYTES,
    MAX_RESPONSE_BYTES,
    PROTOCOL_VERSION,
    JsonLineBuffer,
    PrivateSocketServer,
    ProtocolError,
    decode_request,
    encode_message,
    peer_uid,
    runtime_socket_path,
)


class ProtocolTests(unittest.TestCase):
    def test_protocol_version_matches_every_private_engine_peer(self) -> None:
        repository_root = Path(__file__).resolve().parents[4]
        rust_client = (repository_root / "apps/desktop/src-tauri/src/ibus_shortcut.rs").read_text()
        smoke_client = (repository_root / "scripts/test-private-ibus-engine.py").read_text()

        rust_match = re.search(r"const PROTOCOL_VERSION: u32 = (\d+);", rust_client)
        smoke_match = re.search(r"^PROTOCOL_VERSION = (\d+)$", smoke_client, re.MULTILINE)
        self.assertIsNotNone(rust_match)
        self.assertIsNotNone(smoke_match)
        self.assertEqual(PROTOCOL_VERSION, 6)
        self.assertEqual(int(rust_match.group(1)), PROTOCOL_VERSION)
        self.assertEqual(int(smoke_match.group(1)), PROTOCOL_VERSION)

    def test_request_bound_matches_the_rust_client(self) -> None:
        repository_root = Path(__file__).resolve().parents[4]
        rust_client = (repository_root / "apps/desktop/src-tauri/src/ibus_shortcut.rs").read_text()
        rust_match = re.search(r"const MAX_REQUEST_BYTES: usize = ([\d_]+);", rust_client)
        self.assertIsNotNone(rust_match)
        self.assertEqual(int(rust_match.group(1)), MAX_REQUEST_BYTES)

    def test_runtime_path_requires_an_absolute_xdg_runtime_directory(self) -> None:
        with self.assertRaises(ProtocolError):
            runtime_socket_path({})
        with self.assertRaises(ProtocolError):
            runtime_socket_path({"XDG_RUNTIME_DIR": "relative"})
        self.assertEqual(
            runtime_socket_path({"XDG_RUNTIME_DIR": "/run/user/1000"}),
            Path("/run/user/1000/voco/ibus-engine.sock"),
        )

    def test_buffer_handles_fragmented_and_coalesced_requests(self) -> None:
        buffer = JsonLineBuffer()
        self.assertEqual(buffer.feed(b'{"id":1'), ())
        self.assertEqual(
            buffer.feed(b'}\n{"id":2}\n'),
            (b'{"id":1}', b'{"id":2}'),
        )

    def test_buffer_rejects_empty_and_oversized_requests(self) -> None:
        with self.assertRaises(ProtocolError):
            JsonLineBuffer().feed(b"\n")
        with self.assertRaises(ProtocolError):
            JsonLineBuffer().feed(b"x" * (MAX_REQUEST_BYTES + 1))

    def test_decoder_rejects_non_objects_and_invalid_json(self) -> None:
        for value in (b"[]", b"not-json", b"\xff"):
            with self.subTest(value=value), self.assertRaises(ProtocolError):
                decode_request(value)

    def test_decoder_rejects_the_longest_lines_python_cannot_parse(self) -> None:
        # Nesting past the recursion limit, and a number past the digit limit:
        # neither is a JSONDecodeError, and neither may escape the engine's
        # socket callback, which would keep its one client slot taken.
        for value in (b"[" * (MAX_REQUEST_BYTES - 1), b'{"id":' + b"1" * 60_000 + b"}"):
            with self.subTest(length=len(value)), self.assertRaises(ProtocolError):
                decode_request(value)

    def test_encoder_does_not_escape_unicode_or_log_payloads(self) -> None:
        encoded = encode_message(
            {"version": PROTOCOL_VERSION, "id": 1, "text": "café 👩\u200d💻"},
            1_000,
        )
        self.assertEqual(
            json.loads(encoded),
            {"version": PROTOCOL_VERSION, "id": 1, "text": "café 👩\u200d💻"},
        )

    def test_encoder_refuses_a_message_it_cannot_write(self) -> None:
        # json.loads accepts a lone surrogate escape, and an error reply
        # echoes the request's id: the reply must fail as a protocol error,
        # which the engine answers by closing the client.
        echoed = json.loads('{"id":"\\ud800"}')["id"]
        for payload in ({"id": echoed}, {"error": f"bad {echoed}"}, {"id": object()}):
            with self.assertRaises(ProtocolError):
                encode_message(payload, MAX_RESPONSE_BYTES)

    def test_socket_is_private_and_accepts_only_same_user_peer(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            os.chmod(runtime, 0o700)
            server = PrivateSocketServer(runtime / "voco" / "ibus-engine.sock")
            listener = server.start()
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.connect(str(server.socket_path))
            accepted = server.accept()
            self.assertIsNotNone(accepted)
            self.assertEqual(peer_uid(accepted), os.geteuid())
            self.assertEqual(stat.S_IMODE(server.socket_path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(server.socket_path.parent.stat().st_mode), 0o700)
            client.close()
            server.close()
            listener.close()

    def test_second_client_is_rejected_without_replacing_the_owner(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            os.chmod(runtime, 0o700)
            server = PrivateSocketServer(runtime / "voco" / "ibus-engine.sock")
            server.start()
            first = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            first.connect(str(server.socket_path))
            owner = server.accept()
            second = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            second.settimeout(1)
            second.connect(str(server.socket_path))
            self.assertIsNone(server.accept())
            rejection = json.loads(second.makefile("rb").readline())
            self.assertFalse(rejection["ok"])
            self.assertIs(server.client, owner)
            first.close()
            second.close()
            server.close()

    def test_failed_peer_credential_lookup_closes_the_accepted_socket(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            runtime = Path(temporary)
            os.chmod(runtime, 0o700)
            server = PrivateSocketServer(runtime / "voco" / "ibus-engine.sock")
            server.start()
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.connect(str(server.socket_path))
            with patch(
                "voco_ibus_protocol.peer_uid",
                side_effect=ProtocolError("synthetic credential failure"),
            ):
                with self.assertRaisesRegex(ProtocolError, "credential failure"):
                    server.accept()
            self.assertIsNone(server.client)
            client.close()
            server.close()

    def test_unstarted_or_failed_server_cannot_unlink_the_active_owner(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "voco" / "ibus-engine.sock"
            owner = PrivateSocketServer(path)
            owner.start()
            self.addCleanup(owner.close)
            second = PrivateSocketServer(path)
            second.close()
            self.assertTrue(path.exists())
            with self.assertRaisesRegex(ProtocolError, "already running"):
                second.start()
            second.close()
            self.assertTrue(path.exists())

    def test_close_preserves_a_replacement_socket_and_is_idempotent(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "voco" / "ibus-engine.sock"
            previous = PrivateSocketServer(path)
            previous.start()
            path.unlink()
            replacement = PrivateSocketServer(path)
            replacement.start()
            self.addCleanup(replacement.close)
            previous.close()
            previous.close()
            self.assertTrue(path.exists())
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self.addCleanup(client.close)
            client.connect(str(path))
            self.assertIsNotNone(replacement.accept())
            replacement.close()
            self.assertFalse(path.exists())

    def test_start_failure_after_binding_removes_only_its_socket(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "voco" / "ibus-engine.sock"
            server = PrivateSocketServer(path)
            with patch("voco_ibus_protocol.os.chmod", side_effect=OSError("fixture")):
                with self.assertRaisesRegex(OSError, "fixture"):
                    server.start()
            self.assertFalse(path.exists())
            server.close()


if __name__ == "__main__":
    unittest.main()
