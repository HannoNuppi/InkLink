from __future__ import annotations

import threading
import unittest

from inklink.network import SessionClient, SessionServer, make_session_code, parse_session_code


class SessionCodeTests(unittest.TestCase):
    def test_round_trip(self) -> None:
        code = make_session_code("192.168.1.25", 47620, "A1B2C3D4E5")
        self.assertEqual(parse_session_code(code), ("192.168.1.25", 47620, "A1B2C3D4E5"))

    def test_rejects_malformed_code(self) -> None:
        with self.assertRaises(ValueError):
            parse_session_code("not-an-inklink-code")


class LobbyHandshakeTests(unittest.TestCase):
    def test_local_join_handshake(self) -> None:
        connected = threading.Event()
        errors: list[str] = []
        server = SessionServer("Test Host")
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
