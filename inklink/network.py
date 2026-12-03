from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import socket
import threading
from dataclasses import dataclass
from typing import Callable


PORT = 47620
BRIDGE_PORT = 47621
MAX_PLAYERS = 8


def detect_lan_ip() -> str:
    """Select the IPv4 address used for the default route without sending data."""
    probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        probe.connect(("192.0.2.1", 1))
        address = probe.getsockname()[0]
        if address and not address.startswith("127."):
            return address
    except OSError:
        pass
    finally:
        probe.close()
    return "127.0.0.1"


def make_session_code(host: str, port: int, bridge_port: int, token: str) -> str:
    return f"INK2-{host}-{port}-{bridge_port}-{token}"


def parse_session_code(code: str) -> tuple[str, int, int, str]:
    normalized = code.strip().upper().replace(" ", "")
    match = re.fullmatch(
        r"INK2-([A-Z0-9.-]{1,253})-(\d{1,5})-(\d{1,5})-([A-F0-9]{32})",
        normalized,
    )
    if not match:
        raise ValueError("Invalid InkLink code. Expected INK2-HOST-TCPPORT-UDPPORT-32HEX.")
    host, port_text, bridge_port_text, token = match.groups()
    if host.startswith(".") or host.endswith(".") or ".." in host:
        raise ValueError("The host address in this code is invalid.")
    port = int(port_text)
    bridge_port = int(bridge_port_text)
    if not 1 <= port <= 65535 or not 1 <= bridge_port <= 65535:
        raise ValueError("A port in this code is outside the valid range.")
    return host, port, bridge_port, token


def _tcp_auth_proof(token: str, challenge: str, player_name: str) -> str:
    """Prove session-code possession without sending the token over the TCP control channel."""
    try:
        secret = bytes.fromhex(token)
    except ValueError as exc:
        raise ValueError("The session token is malformed.") from exc
    message = f"InkLink:tcp-auth:v1:{challenge}:{player_name}".encode("utf-8")
    return hmac.new(secret, message, hashlib.sha256).hexdigest()


@dataclass(frozen=True)
class Player:
    name: str
    address: str


class SessionServer:
    """TCP lobby coordinator paired with the encrypted UDP frame relay."""

    def __init__(
        self,
        player_name: str,
        on_players: Callable[[list[Player]], None] | None = None,
        on_error: Callable[[str], None] | None = None,
        advertised_host: str | None = None,
    ) -> None:
        self.player_name = player_name.strip() or "Host"
        self.host = (advertised_host or "").strip() or detect_lan_ip()
        if not re.fullmatch(r"[A-Za-z0-9.-]{1,253}", self.host):
            raise ValueError("Enter a public IPv4 address, private IPv4 address, or DNS hostname.")
        self.port = PORT
        self.bridge_port = BRIDGE_PORT
        self.token = secrets.token_hex(16).upper()
        self.code = make_session_code(self.host, self.port, self.bridge_port, self.token)
        self._stop = threading.Event()
        self._socket: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._players: dict[socket.socket, Player] = {}
        self._lock = threading.Lock()
        self._on_players = on_players or (lambda _players: None)
        self._on_error = on_error or (lambda _message: None)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._socket.bind(("0.0.0.0", self.port))
        self.port = int(self._socket.getsockname()[1])
        self.code = make_session_code(self.host, self.port, self.bridge_port, self.token)
        self._socket.listen(MAX_PLAYERS)
        self._socket.settimeout(0.5)
        self._stop.clear()
        self._thread = threading.Thread(target=self._serve, name="InkLinkLobby", daemon=True)
        self._thread.start()

    def _emit_players(self) -> None:
        with self._lock:
            players = [] if self._stop.is_set() else [Player(self.player_name, self.host)] + list(self._players.values())
        self._on_players(players)

    def _serve(self) -> None:
        assert self._socket is not None
        while not self._stop.is_set():
            try:
                connection, address = self._socket.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            threading.Thread(
                target=self._handle_peer,
                args=(connection, address),
                daemon=True,
                name="InkLinkPeer",
            ).start()

    def _handle_peer(self, connection: socket.socket, address: tuple[str, int]) -> None:
        try:
            connection.settimeout(8.0)
            stream = connection.makefile("rwb")
            raw = stream.readline(4096)
            request = json.loads(raw.decode("utf-8")) if raw else {}
            name = str(request.get("name", "Guest"))[:24].strip() or "Guest"
            challenge = secrets.token_hex(16).upper()
            stream.write(json.dumps({"challenge": challenge}).encode("utf-8") + b"\n")
            stream.flush()

            auth_raw = stream.readline(4096)
            auth = json.loads(auth_raw.decode("utf-8")) if auth_raw else {}
            supplied = str(auth.get("proof", ""))
            expected = _tcp_auth_proof(self.token, challenge, name)
            if not secrets.compare_digest(supplied, expected):
                stream.write(b'{"ok":false,"error":"Session authentication failed"}\n')
                stream.flush()
                return
            with self._lock:
                if len(self._players) >= MAX_PLAYERS - 1:
                    stream.write(b'{"ok":false,"error":"Lobby is full"}\n')
                    stream.flush()
                    return
            connection.settimeout(1.0)
            with self._lock:
                self._players[connection] = Player(name, address[0])
            response = json.dumps({"ok": True, "host": self.host, "players": len(self._players) + 1})
            stream.write(response.encode("utf-8") + b"\n")
            stream.flush()
            self._emit_players()
            while not self._stop.is_set():
                try:
                    data = connection.recv(1024)
                    if not data:
                        break
                except socket.timeout:
                    continue
        except (OSError, ValueError, json.JSONDecodeError):
            pass
        finally:
            with self._lock:
                self._players.pop(connection, None)
            try:
                connection.close()
            except OSError:
                pass
            self._emit_players()

    def stop(self) -> None:
        self._stop.set()
        if self._socket:
            try:
                self._socket.close()
            except OSError:
                pass
            self._socket = None
        with self._lock:
            connections = list(self._players)
            self._players.clear()
        for connection in connections:
            try:
                connection.close()
            except OSError:
                pass
        self._emit_players()


class SessionClient:
    def __init__(
        self,
        code: str,
        player_name: str,
        on_connected: Callable[[dict], None],
        on_error: Callable[[str], None],
        on_disconnected: Callable[[], None] | None = None,
    ) -> None:
        self.host, self.port, self.bridge_port, self.token = parse_session_code(code)
        self.player_name = (player_name.strip() or "Guest")[:24]
        self._on_connected = on_connected
        self._on_error = on_error
        self._on_disconnected = on_disconnected or (lambda: None)
        self._stop = threading.Event()
        self._socket: socket.socket | None = None
        self._thread = threading.Thread(target=self._run, daemon=True, name="InkLinkJoin")

    def start(self) -> None:
        self._thread.start()

    def _run(self) -> None:
        connection = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._socket = connection
        try:
            connection.settimeout(8.0)
            connection.connect((self.host, self.port))
            request = json.dumps({"name": self.player_name})
            connection.sendall(request.encode("utf-8") + b"\n")
            stream = connection.makefile("rwb")
            challenge_line = stream.readline(4096)
            challenge_payload = json.loads(challenge_line.decode("utf-8")) if challenge_line else {}
            challenge = str(challenge_payload.get("challenge", ""))
            if not re.fullmatch(r"[A-F0-9]{32}", challenge):
                raise RuntimeError("The host did not provide a valid authentication challenge.")
            proof = _tcp_auth_proof(self.token, challenge, self.player_name)
            stream.write(json.dumps({"proof": proof}).encode("utf-8") + b"\n")
            stream.flush()
            line = stream.readline(4096)
            reply = json.loads(line.decode("utf-8")) if line else {}
            if not reply.get("ok"):
                raise RuntimeError(str(reply.get("error", "The host rejected the connection.")))
            connection.settimeout(1.0)
            self._on_connected(reply)
            while not self._stop.is_set():
                try:
                    data = connection.recv(1024)
                    if not data:
                        break
                except socket.timeout:
                    continue
        except (OSError, ValueError, json.JSONDecodeError, RuntimeError) as exc:
            if not self._stop.is_set():
                self._on_error(str(exc))
        finally:
            try:
                connection.close()
            except OSError:
                pass
            if not self._stop.is_set():
                self._on_disconnected()

    def stop(self) -> None:
        self._stop.set()
        if self._socket:
            try:
                self._socket.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._socket.close()
            except OSError:
                pass
