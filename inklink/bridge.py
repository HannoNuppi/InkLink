from __future__ import annotations

import hashlib
import os
import socket
import threading
import time
from collections import defaultdict
from typing import Callable

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.hashes import SHA256
from cryptography.hazmat.primitives.kdf.hkdf import HKDF


MAGIC = b"ILB1"
SERVER_PEER_ID = b"\x00" * 8
DEFAULT_BRIDGE_PORT = 47621
MAX_FRAME_SIZE = 4096
FRAGMENT_DATA_SIZE = 900
MAX_FRAGMENTS = 5
PEER_TIMEOUT_SECONDS = 45.0


def _derive_key(token: str) -> bytes:
    try:
        token_bytes = bytes.fromhex(token)
    except ValueError as exc:
        raise ValueError("The session token is malformed.") from exc
    if len(token_bytes) < 16:
        raise ValueError("The session token must contain at least 128 bits.")
    return HKDF(
        algorithm=SHA256(),
        length=32,
        salt=b"InkLink-L2-bridge-v1",
        info=b"authenticated-frame-relay",
    ).derive(token_bytes)


def _encode_message(key: bytes, peer_id: bytes, body: bytes) -> bytes:
    if len(peer_id) != 8:
        raise ValueError("Peer IDs must be exactly 8 bytes.")
    nonce = os.urandom(12)
    header = MAGIC + peer_id
    ciphertext = AESGCM(key).encrypt(nonce, body, header)
    return header + nonce + ciphertext


def _decode_message(key: bytes, packet: bytes) -> tuple[bytes, bytes]:
    if len(packet) < 4 + 8 + 12 + 16 or packet[:4] != MAGIC:
        raise ValueError("Invalid InkLink bridge datagram.")
    peer_id = packet[4:12]
    nonce = packet[12:24]
    body = AESGCM(key).decrypt(nonce, packet[24:], packet[:12])
    return peer_id, body


class ReplayWindow:
    """Small sliding replay window that tolerates normal UDP reordering."""

    def __init__(self, width: int = 128) -> None:
        self.width = width
        self.highest = -1
        self.seen: set[int] = set()

    def accept(self, sequence: int) -> bool:
        if sequence < 0:
            return False
        if self.highest >= 0 and sequence <= self.highest - self.width:
            return False
        if sequence in self.seen:
            return False
        self.seen.add(sequence)
        if sequence > self.highest:
            self.highest = sequence
            cutoff = self.highest - self.width
            self.seen = {value for value in self.seen if value > cutoff}
        return True


class BridgeRelay:
    """Token-authenticated UDP relay. It forwards encrypted frames without inspecting them."""

    def __init__(
        self,
        token: str,
        host: str = "0.0.0.0",
        port: int = DEFAULT_BRIDGE_PORT,
        max_peers: int = 8,
        on_status: Callable[[str], None] | None = None,
    ) -> None:
        self.key = _derive_key(token)
        self.host = host
        self.port = port
        self.max_peers = max_peers
        self.on_status = on_status or (lambda _message: None)
        self._stop = threading.Event()
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._peers: dict[bytes, tuple[str, int, float]] = {}
        self._replay: dict[bytes, ReplayWindow] = defaultdict(ReplayWindow)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((self.host, self.port))
        self.port = int(sock.getsockname()[1])
        sock.settimeout(0.5)
        self._socket = sock
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="InkLinkBridgeRelay", daemon=True)
        self._thread.start()
        self.on_status(f"Packet relay listening on UDP {self.port}")

    def _send_ack(self, address: tuple[str, int], peer_count: int) -> None:
        if not self._socket:
            return
        packet = _encode_message(self.key, SERVER_PEER_ID, b"A" + bytes([min(peer_count, 255)]))
        try:
            self._socket.sendto(packet, address)
        except OSError:
            pass

    def _serve(self) -> None:
        assert self._socket is not None
        while not self._stop.is_set():
            try:
                packet, address = self._socket.recvfrom(65535)
            except socket.timeout:
                self._expire_peers()
                continue
            except OSError:
                break
            try:
                peer_id, body = _decode_message(self.key, packet)
            except (ValueError, Exception):
                continue
            if peer_id == SERVER_PEER_ID or not body:
                continue

            message_type = body[:1]
            now = time.monotonic()
            if message_type == b"H":
                with self._lock:
                    if peer_id not in self._peers and len(self._peers) >= self.max_peers:
                        full = True
                    else:
                        full = False
                        self._peers[peer_id] = (address[0], address[1], now)
                        count = len(self._peers)
                if full:
                    self._send_ack(address, 0)
                else:
                    self._send_ack(address, count)
                    self.on_status(f"{count} packet-bridge peer(s) connected")
                continue

            with self._lock:
                existing = self._peers.get(peer_id)
                if existing is None:
                    continue
                self._peers[peer_id] = (address[0], address[1], now)

            if message_type == b"P":
                with self._lock:
                    count = len(self._peers)
                self._send_ack(address, count)
                continue

            if message_type == b"B":
                with self._lock:
                    self._peers.pop(peer_id, None)
                    self._replay.pop(peer_id, None)
                    count = len(self._peers)
                self.on_status(f"{count} packet-bridge peer(s) connected")
                continue

            if message_type != b"D" or len(body) < 9:
                continue
            sequence = int.from_bytes(body[1:9], "big")
            with self._lock:
                accepted = self._replay[peer_id].accept(sequence)
                targets = [
                    (peer_address, peer_port)
                    for other_id, (peer_address, peer_port, _last_seen) in self._peers.items()
                    if other_id != peer_id
                ]
            if not accepted:
                continue
            for target in targets:
                try:
                    self._socket.sendto(packet, target)
                except OSError:
                    pass

    def _expire_peers(self) -> None:
        now = time.monotonic()
        with self._lock:
            expired = [
                peer_id
                for peer_id, (_host, _port, last_seen) in self._peers.items()
                if now - last_seen > PEER_TIMEOUT_SECONDS
            ]
            for peer_id in expired:
                self._peers.pop(peer_id, None)
                self._replay.pop(peer_id, None)
            count = len(self._peers)
        if expired:
            self.on_status(f"{count} packet-bridge peer(s) connected")

    def stop(self) -> None:
        self._stop.set()
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)
        with self._lock:
            self._peers.clear()
            self._replay.clear()
        self.on_status("Packet relay stopped")


def list_capture_interfaces() -> list[str]:
    """Return Npcap/Scapy interfaces. Windows requires Npcap to be installed."""
    try:
        from scapy.all import get_if_list
    except Exception as exc:
        raise RuntimeError(
            "Scapy could not load its packet-capture backend. Install Npcap, then restart InkLink."
        ) from exc
    interfaces = sorted(set(get_if_list()))
    if not interfaces:
        raise RuntimeError("No packet-capture interfaces were found. Check the Npcap installation.")
    return interfaces


class BridgePeer:
    """Captures ARP/UDP frames on one dedicated adapter and tunnels them unchanged."""

    def __init__(
        self,
        host: str,
        port: int,
        token: str,
        interface: str,
        player_name: str,
        on_status: Callable[[str], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.key = _derive_key(token)
        self.interface = interface
        self.player_name = (player_name.strip() or "Player")[:24]
        self.on_status = on_status or (lambda _message: None)
        self.on_error = on_error or (lambda _message: None)
        self.peer_id = os.urandom(8)
        self._stop = threading.Event()
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._sniffer = None
        self._send_lock = threading.Lock()
        self._sequence = 0
        self._last_send = 0.0
        self._replay: dict[bytes, ReplayWindow] = defaultdict(ReplayWindow)
        self._fragments: dict[tuple[bytes, bytes], dict] = {}
        self._echo_guard: dict[bytes, float] = {}
        self._echo_lock = threading.Lock()

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="InkLinkBridgePeer", daemon=True)
        self._thread.start()

    def _send_body(self, body: bytes) -> None:
        if not self._socket:
            return
        packet = _encode_message(self.key, self.peer_id, body)
        with self._send_lock:
            self._socket.sendto(packet, (self.host, self.port))
            self._last_send = time.monotonic()

    def _run(self) -> None:
        try:
            from scapy.all import AsyncSniffer, ARP, Ether, IP, UDP, sendp

            self._socket = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            self._socket.settimeout(0.5)
            self._socket.bind(("0.0.0.0", 0))
            hello = b"H" + self.player_name.encode("utf-8", errors="replace")
            deadline = time.monotonic() + 10.0
            acknowledged = False
            while not self._stop.is_set() and time.monotonic() < deadline:
                self._send_body(hello)
                try:
                    packet, _address = self._socket.recvfrom(4096)
                    sender, body = _decode_message(self.key, packet)
                    if sender == SERVER_PEER_ID and body[:1] == b"A":
                        if body[1:2] == b"\x00":
                            raise RuntimeError("The relay is full or rejected the peer.")
                        acknowledged = True
                        break
                except socket.timeout:
                    continue
            if not acknowledged:
                raise TimeoutError("The packet relay did not respond. Check the host address and UDP port 47621.")

            self._sniffer = AsyncSniffer(
                iface=self.interface,
                filter="arp or udp",
                store=False,
                prn=self._on_captured_frame,
            )
            self._sniffer.start()
            self.on_status(f"Encrypted packet bridge active on {self.interface}")

            while not self._stop.is_set():
                try:
                    packet, _address = self._socket.recvfrom(65535)
                    self._handle_remote_packet(packet, Ether, sendp)
                except socket.timeout:
                    if time.monotonic() - self._last_send > 15.0:
                        self._send_body(b"P")
                except OSError:
                    if not self._stop.is_set():
                        raise
        except Exception as exc:
            if not self._stop.is_set():
                self.on_error(str(exc))
        finally:
            self._stop_sniffer()
            if self._socket:
                try:
                    self._socket.close()
                except OSError:
                    pass
                self._socket = None
            self.on_status("Packet bridge stopped")

    def _next_sequence(self) -> int:
        with self._send_lock:
            self._sequence += 1
            return self._sequence

    def _on_captured_frame(self, packet) -> None:
        try:
            from scapy.all import ARP, IP, UDP

            if not (packet.haslayer(ARP) or (packet.haslayer(IP) and packet.haslayer(UDP))):
                return
            frame = bytes(packet)
            if len(frame) < 14 or len(frame) > MAX_FRAME_SIZE:
                return
            digest = hashlib.blake2s(frame, digest_size=12).digest()
            now = time.monotonic()
            with self._echo_lock:
                expiry = self._echo_guard.pop(digest, 0.0)
                for key in [key for key, value in self._echo_guard.items() if value < now]:
                    self._echo_guard.pop(key, None)
            if expiry >= now:
                return
            self._send_frame(frame)
        except Exception as exc:
            self.on_error(f"Could not forward a captured frame: {exc}")

    def _send_frame(self, frame: bytes) -> None:
        frame_id = os.urandom(8)
        total = (len(frame) + FRAGMENT_DATA_SIZE - 1) // FRAGMENT_DATA_SIZE
        if total < 1 or total > MAX_FRAGMENTS:
            return
        for index in range(total):
            part = frame[index * FRAGMENT_DATA_SIZE : (index + 1) * FRAGMENT_DATA_SIZE]
            sequence = self._next_sequence()
            body = (
                b"D"
                + sequence.to_bytes(8, "big")
                + frame_id
                + bytes([index, total])
                + len(frame).to_bytes(2, "big")
                + part
            )
            try:
                self._send_body(body)
            except OSError:
                if not self._stop.is_set():
                    self.on_error("The UDP bridge connection was interrupted.")
                return

    def _handle_remote_packet(self, packet: bytes, ether_type, sendp) -> None:
        try:
            peer_id, body = _decode_message(self.key, packet)
        except Exception:
            return
        if peer_id in (SERVER_PEER_ID, self.peer_id) or not body or body[:1] != b"D":
            return
        if len(body) < 1 + 8 + 8 + 1 + 1 + 2:
            return
        sequence = int.from_bytes(body[1:9], "big")
        frame_id = body[9:17]
        fragment_index = body[17]
        fragment_count = body[18]
        frame_size = int.from_bytes(body[19:21], "big")
        fragment = body[21:]
        if not 1 <= fragment_count <= MAX_FRAGMENTS:
            return
        if fragment_index >= fragment_count or not 14 <= frame_size <= MAX_FRAME_SIZE:
            return
        if len(fragment) > FRAGMENT_DATA_SIZE:
            return
        if not self._replay[peer_id].accept(sequence):
            return

        now = time.monotonic()
        for key in [key for key, value in self._fragments.items() if value["expires"] < now]:
            self._fragments.pop(key, None)
        fragment_key = (peer_id, frame_id)
        item = self._fragments.setdefault(
            fragment_key,
            {
                "parts": {},
                "count": fragment_count,
                "size": frame_size,
                "expires": now + 2.0,
            },
        )
        if item["count"] != fragment_count or item["size"] != frame_size:
            self._fragments.pop(fragment_key, None)
            return
        item["parts"][fragment_index] = fragment
        if len(item["parts"]) != fragment_count:
            return
        frame = b"".join(item["parts"][index] for index in range(fragment_count))
        self._fragments.pop(fragment_key, None)
        if len(frame) != frame_size:
            return
        try:
            parsed_frame = ether_type(frame)
            digest = hashlib.blake2s(frame, digest_size=12).digest()
            with self._echo_lock:
                self._echo_guard[digest] = time.monotonic() + 0.8
            sendp(parsed_frame, iface=self.interface, verbose=False)
        except Exception as exc:
            self.on_error(f"Could not inject a received frame: {exc}")

    def _stop_sniffer(self) -> None:
        if self._sniffer is not None:
            try:
                self._sniffer.stop(join=True)
            except Exception:
                pass
            self._sniffer = None

    def stop(self) -> None:
        try:
            self._send_body(b"B")
        except OSError:
            pass
        self._stop.set()
        self._stop_sniffer()
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass
        if self._thread and self._thread.is_alive() and self._thread is not threading.current_thread():
            self._thread.join(timeout=1.5)
