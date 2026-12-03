from __future__ import annotations

import threading
import unittest

from inklink.network import SessionClient, SessionServer, make_session_code, parse_session_code


TOKEN = "0123456789ABCDEF0123456789ABCDEF"


class SessionCodeTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        code = make_session_code("192.168.1.25", 47620, 47621, TOKEN)
        self.assertEqual(parse_session_code(code), ("192.168.1.25", 47620, 47621, TOKEN))

    def test_round_trip_with_hostname(self) -> None:
        code = make_session_code("lan.example.net", 47620, 47621, TOKEN)
        self.assertEqual(parse_session_code(code), ("LAN.EXAMPLE.NET", 47620, 47621, TOKEN))

    def test_rejects_malformed_code(self) -> None:
        with self.assertRaises(ValueError):
            parse_session_code("not-an-inklink-code")

    def test_rejects_short_token(self) -> None:
        with self.assertRaises(ValueError):
            parse_session_code("INK2-127.0.0.1-47620-47621-ABCDEF")


class LobbyHandshakeTests(unittest.TestCase):
    def test_local_join_handshake(self) -> None:
        connected = threading.Event()
        errors: list[str] = []
        server = SessionServer("Test Host", advertised_host="127.0.0.1")
        server.port = 0  # Ask the OS for an unused test port.
        try:
            server.start()
            client = SessionClient(
                server.code,
                "Test Guest",
                on_connected=lambda _info: connected.set(),
                on_error=errors.append,
            )
            client.start()
            self.assertTrue(connected.wait(4), f"Client did not connect: {errors}")
            client.stop()
        finally:
            server.stop()


if __name__ == "__main__":
    unittest.main()
