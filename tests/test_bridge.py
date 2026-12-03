from __future__ import annotations

import socket
import unittest

from inklink.bridge import BridgeRelay, ReplayWindow, _decode_message, _derive_key, _encode_message


TOKEN = "0123456789ABCDEF0123456789ABCDEF"


class BridgeCryptoTests(unittest.TestCase):
    def test_authenticated_message_round_trip(self) -> None:
        key = _derive_key(TOKEN)
        peer_id = b"peer0001"
        packet = _encode_message(key, peer_id, b"hello bridge")
        self.assertEqual(_decode_message(key, packet), (peer_id, b"hello bridge"))

    def test_tampering_is_rejected(self) -> None:
        key = _derive_key(TOKEN)
        packet = bytearray(_encode_message(key, b"peer0001", b"secret"))
        packet[-1] ^= 0x01
        with self.assertRaises(Exception):
            _decode_message(key, bytes(packet))

    def test_replay_window_accepts_reordering_once(self) -> None:
        window = ReplayWindow(width=8)
        self.assertTrue(window.accept(4))
        self.assertTrue(window.accept(6))
        self.assertTrue(window.accept(5))
        self.assertFalse(window.accept(5))
        self.assertFalse(window.accept(-1))


class BridgeRelayTests(unittest.TestCase):
    def test_relay_forwards_only_authenticated_peers(self) -> None:
        key = _derive_key(TOKEN)
        relay = BridgeRelay(TOKEN, host="127.0.0.1", port=0)
        left = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        right = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        left.bind(("127.0.0.1", 0))
        right.bind(("127.0.0.1", 0))
        left.settimeout(2.0)
        right.settimeout(2.0)
        try:
            relay.start()
            for sock, peer_id in ((left, b"left0001"), (right, b"right001")):
                sock.sendto(
                    _encode_message(key, peer_id, b"Htest"),
                    ("127.0.0.1", relay.port),
                )
                response, _ = sock.recvfrom(1024)
                sender, body = _decode_message(key, response)
                self.assertEqual(sender, b"\x00" * 8)
                self.assertEqual(body[:1], b"A")
                self.assertGreaterEqual(body[1], 1)

            original = _encode_message(
                key,
                b"left0001",
                b"D" + (1).to_bytes(8, "big") + b"frame-id" + bytes([0, 1]) + (17).to_bytes(2, "big") + b"test-frame-data",
            )
            left.sendto(original, ("127.0.0.1", relay.port))
            forwarded, _ = right.recvfrom(2048)
            self.assertEqual(forwarded, original)
        finally:
            left.close()
            right.close()
            relay.stop()


if __name__ == "__main__":
    unittest.main()
