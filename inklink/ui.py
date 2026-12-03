from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThread, QThreadPool, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QPixmap
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QComboBox,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSplitter,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from .bridge import BridgePeer, BridgeRelay, list_capture_interfaces
from .catalog import COLLECTIONS, Collection
from .network import Player, SessionClient, SessionServer, detect_lan_ip
from .wiki import fetch_collection, fetch_image_bytes


APP_STYLE = """
QMainWindow, QWidget { background: #10131d; color: #eef2f8; font-family: 'Segoe UI'; font-size: 10pt; }
QTabWidget::pane { border: 1px solid #293044; border-radius: 12px; top: -1px; background: #151a27; }
QTabBar::tab { background: #202638; color: #aeb8ca; padding: 12px 24px; margin-right: 6px; border-top-left-radius: 9px; border-top-right-radius: 9px; font-weight: 700; }
QTabBar::tab:selected { background: #d7f326; color: #111522; }
QLineEdit { background: #0e121c; border: 1px solid #343d54; border-radius: 8px; padding: 10px 12px; color: #f5f7fb; selection-background-color: #b7d51a; }
QLineEdit:focus { border: 1px solid #d7f326; }
QPushButton { background: #2a3247; color: #f5f7fb; border: 1px solid #3b4660; border-radius: 8px; padding: 10px 14px; font-weight: 700; }
QPushButton:hover { background: #39445d; }
QPushButton:disabled { color: #717b8d; background: #202638; border-color: #293044; }
QPushButton#primary { background: #d7f326; color: #121725; border: 0; }
QPushButton#primary:hover { background: #e4ff39; }
QPushButton#quiet { background: transparent; border: 1px solid #39445d; }
QListWidget { background: #111622; border: 1px solid #293044; border-radius: 10px; outline: 0; padding: 6px; }
QListWidget::item { padding: 10px; border-radius: 7px; color: #d5dbea; }
QListWidget::item:selected { background: #d7f326; color: #121725; }
QScrollArea { border: 0; background: transparent; }
QFrame#panel { background: #1a2030; border: 1px solid #2c354b; border-radius: 14px; }
QFrame#entryCard { background: #1a2030; border: 1px solid #303a50; border-radius: 12px; }
QFrame#entryCard:hover { border: 1px solid #d7f326; }
QLabel#muted { color: #9da9bd; }
QLabel#eyebrow { color: #d7f326; font-size: 9pt; font-weight: 800; letter-spacing: 1px; }
QLabel#hero { color: #ffffff; font-size: 24pt; font-weight: 800; }
QLabel#code { color: #d7f326; font-family: Consolas, monospace; font-size: 20pt; font-weight: 800; }
"""


class TaskSignals(QObject):
    loaded = Signal(str, object)
    failed = Signal(str, str)


class CollectionTask(QThread):
    def __init__(self, collection: Collection) -> None:
        super().__init__()
        self.collection = collection
        self.signals = TaskSignals()

    def run(self) -> None:
        try:
            entries = fetch_collection(self.collection)
            self.signals.loaded.emit(self.collection.id, entries)
        except Exception as exc:
            self.signals.failed.emit(self.collection.id, str(exc))


class ImageSignals(QObject):
    loaded = Signal(str, bytes)
    failed = Signal(str)


class ImageTask(QRunnable):
    def __init__(self, entry_id: str, url: str) -> None:
        super().__init__()
        self.entry_id = entry_id
        self.url = url
        self.signals = ImageSignals()

    @Slot()
    def run(self) -> None:
        try:
            self.signals.loaded.emit(self.entry_id, fetch_image_bytes(self.url))
        except Exception:
            self.signals.failed.emit(self.entry_id)


class NetworkSignals(QObject):
    players = Signal(object)
    status = Signal(str)
    error = Signal(str)
    connected = Signal(object)
    disconnected = Signal()
    bridge_status = Signal(str)


class CustomPlayPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self.signals = NetworkSignals()
        self.server: SessionServer | None = None
        self.client: SessionClient | None = None
        self.bridge_relay: BridgeRelay | None = None
        self.bridge_peer: BridgePeer | None = None
        self._bridge_target: tuple[str, int, str] | None = None
        self._build_ui()
        self.signals.players.connect(self._show_players)
        self.signals.status.connect(self._set_status)
        self.signals.error.connect(self._show_error)
        self.signals.connected.connect(self._joined)
        self.signals.disconnected.connect(self._lost_connection)
        self.signals.bridge_status.connect(self._set_bridge_status)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(26, 24, 26, 24)
        outer.setSpacing(18)

        header = QHBoxLayout()
        heading = QVBoxLayout()
        eyebrow = QLabel("INKLINK NETWORK")
        eyebrow.setObjectName("eyebrow")
        title = QLabel("Custom Play")
        title.setObjectName("hero")
        subtitle = QLabel("Create a PC lobby or join one with a session code.")
        subtitle.setObjectName("muted")
        heading.addWidget(eyebrow)
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading)
        header.addStretch(1)
        self.status_badge = QLabel("●  NOT CONNECTED")
        self.status_badge.setStyleSheet(
            "color:#9da9bd; font-weight:800; padding:8px 12px; background:#202638; border-radius:8px;"
        )
        header.addWidget(self.status_badge, 0, Qt.AlignmentFlag.AlignTop)
        outer.addLayout(header)

        warning = QLabel(
            "PRIVATE LOBBY BRIDGE · This tunnels ARP and UDP frames unchanged from one dedicated Switch-facing "
            "Ethernet adapter. Npcap and administrator rights are required. Do not select your normal home-LAN adapter."
        )
        warning.setWordWrap(True)
        warning.setStyleSheet(
            "background:#292719; color:#e7d99a; border:1px solid #554b27; padding:12px; border-radius:9px;"
        )
        outer.addWidget(warning)

        bridge_panel = QFrame()
        bridge_panel.setObjectName("panel")
        bridge_layout = QHBoxLayout(bridge_panel)
        bridge_layout.setContentsMargins(14, 10, 14, 10)
        bridge_controls = QVBoxLayout()
        bridge_label = QLabel("SWITCH-FACING ETHERNET ADAPTER")
        bridge_label.setObjectName("eyebrow")
        self.adapter_combo = QComboBox()
        self.adapter_combo.setMinimumWidth(300)
        self.adapter_combo.setPlaceholderText("Select a dedicated adapter…")
        self.refresh_adapters_button = QPushButton("Refresh")
        self.refresh_adapters_button.setObjectName("quiet")
        self.refresh_adapters_button.clicked.connect(self._refresh_adapters)
        bridge_controls.addWidget(bridge_label)
        bridge_controls.addWidget(self.adapter_combo)
        bridge_layout.addLayout(bridge_controls, 1)
        bridge_layout.addWidget(self.refresh_adapters_button)
        bridge_actions = QVBoxLayout()
        self.bridge_button = QPushButton("Start packet bridge")
        self.bridge_button.setObjectName("primary")
        self.bridge_button.setEnabled(False)
        self.bridge_button.clicked.connect(self._start_bridge)
        self.bridge_stop_button = QPushButton("Stop bridge")
        self.bridge_stop_button.setEnabled(False)
        self.bridge_stop_button.clicked.connect(self._stop_bridge)
        bridge_actions.addWidget(self.bridge_button)
        bridge_actions.addWidget(self.bridge_stop_button)
        bridge_layout.addLayout(bridge_actions)
        self.bridge_status_label = QLabel("Select a session and a dedicated adapter.")
        self.bridge_status_label.setObjectName("muted")
        self.bridge_status_label.setWordWrap(True)
        bridge_layout.addWidget(self.bridge_status_label, 1)
        outer.addWidget(bridge_panel)
        self._refresh_adapters()

        panels = QHBoxLayout()
        panels.setSpacing(16)
        host_panel = QFrame()
        host_panel.setObjectName("panel")
        host_layout = QVBoxLayout(host_panel)
        host_layout.setContentsMargins(20, 20, 20, 20)
        host_layout.setSpacing(12)
        host_label = QLabel("HOST A LOBBY")
        host_label.setObjectName("eyebrow")
        host_title = QLabel("Create a session")
        host_title.setStyleSheet("font-size:17pt; font-weight:800;")
        host_copy = QLabel("Start the lobby service on this PC and share the generated code with your friends.")
        host_copy.setObjectName("muted")
        host_copy.setWordWrap(True)
        host_address_label = QLabel("PUBLIC IPv4 / DNS ADDRESS")
        self.advertised_address = QLineEdit(detect_lan_ip())
        self.advertised_address.setPlaceholderText("Public IP for remote friends; LAN IP for local testing")
        self.name_input = QLineEdit("Player")
        self.name_input.setPlaceholderText("Your player name")
        self.code_display = QLabel("INKLINK CODE APPEARS HERE")
        self.code_display.setObjectName("code")
        self.code_display.setWordWrap(True)
        self.code_display.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.host_button = QPushButton("Host session")
        self.host_button.setObjectName("primary")
        self.host_button.clicked.connect(self._host)
        self.copy_button = QPushButton("Copy code")
        self.copy_button.setObjectName("quiet")
        self.copy_button.setEnabled(False)
        self.copy_button.clicked.connect(self._copy_code)
        self.stop_button = QPushButton("Stop session")
        self.stop_button.setEnabled(False)
        self.stop_button.clicked.connect(self._stop)
        host_layout.addWidget(host_label)
        host_layout.addWidget(host_title)
        host_layout.addWidget(host_copy)
        host_layout.addWidget(host_address_label)
        host_layout.addWidget(self.advertised_address)
        host_layout.addWidget(self.name_input)
        host_layout.addSpacing(6)
        host_layout.addWidget(QLabel("YOUR SESSION CODE"))
        host_layout.addWidget(self.code_display)
        host_layout.addWidget(self.host_button)
        host_layout.addWidget(self.copy_button)
        host_layout.addWidget(self.stop_button)
        host_layout.addStretch(1)

        join_panel = QFrame()
        join_panel.setObjectName("panel")
        join_layout = QVBoxLayout(join_panel)
        join_layout.setContentsMargins(20, 20, 20, 20)
        join_layout.setSpacing(12)
        join_label = QLabel("JOIN A LOBBY")
        join_label.setObjectName("eyebrow")
        join_title = QLabel("Enter a session code")
        join_title.setStyleSheet("font-size:17pt; font-weight:800;")
        join_copy = QLabel("Paste the code received from the host. Both PCs need to be able to reach each other.")
        join_copy.setObjectName("muted")
        join_copy.setWordWrap(True)
        self.join_name = QLineEdit("Player")
        self.join_name.setPlaceholderText("Your player name")
        self.join_code = QLineEdit()
        self.join_code.setPlaceholderText("INK1-192.168.x.x-47620-TOKEN")
        self.join_button = QPushButton("Join session")
        self.join_button.setObjectName("primary")
        self.join_button.clicked.connect(self._join)
        self.leave_button = QPushButton("Leave session")
        self.leave_button.setEnabled(False)
        self.leave_button.clicked.connect(self._leave)
        join_layout.addWidget(join_label)
        join_layout.addWidget(join_title)
        join_layout.addWidget(join_copy)
        join_layout.addSpacing(5)
        join_layout.addWidget(self.join_name)
        join_layout.addWidget(self.join_code)
        join_layout.addWidget(self.join_button)
        join_layout.addWidget(self.leave_button)
        join_layout.addStretch(1)

        panels.addWidget(host_panel, 1)
        panels.addWidget(join_panel, 1)
        outer.addLayout(panels, 2)

        players_panel = QFrame()
        players_panel.setObjectName("panel")
        players_layout = QVBoxLayout(players_panel)
        players_layout.setContentsMargins(18, 14, 18, 14)
        row = QHBoxLayout()
        players_title = QLabel("Lobby players")
        players_title.setStyleSheet("font-size:13pt; font-weight:800;")
        self.players_count = QLabel("0 / 8")
        self.players_count.setObjectName("eyebrow")
        row.addWidget(players_title)
        row.addStretch(1)
        row.addWidget(self.players_count)
        players_layout.addLayout(row)
        self.players_list = QListWidget()
        self.players_list.setMaximumHeight(125)
        players_layout.addWidget(self.players_list)
        outer.addWidget(players_panel, 1)

    def _host(self) -> None:
        if self.server:
            return
        name = self.name_input.text().strip() or "Host"
        try:
            server = SessionServer(
                name,
                on_players=lambda players: self.signals.players.emit(players),
                on_error=lambda message: self.signals.error.emit(message),
                advertised_host=self.advertised_address.text().strip(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid host address", str(exc))
            return
        try:
            server.start()
        except OSError as exc:
            QMessageBox.warning(self, "Could not host", f"Could not open TCP port 47620.\n\n{exc}")
            return
        relay = BridgeRelay(
            server.token,
            host="0.0.0.0",
            port=server.bridge_port,
            on_status=lambda message: self.signals.bridge_status.emit(message),
        )
        try:
            relay.start()
        except OSError as exc:
            server.stop()
            QMessageBox.warning(
                self,
                "Could not start packet relay",
                f"Could not open UDP port {server.bridge_port}.\n\n{exc}",
            )
            return
        self.server = server
        self.bridge_relay = relay
        # The host connects to its own local relay. Remote players use the advertised address in the code.
        self._bridge_target = ("127.0.0.1", server.bridge_port, server.token)
        self.bridge_button.setEnabled(True)
        self.bridge_status_label.setText("Lobby and UDP relay ready. Select the Switch-facing adapter.")
        self.code_display.setText(server.code)
        self.copy_button.setEnabled(True)
        self.host_button.setEnabled(False)
        self.stop_button.setEnabled(True)
        self._set_status(f"HOSTING · {server.host}:{server.port}")
        self._show_players([Player(name, server.host)])

    def _copy_code(self) -> None:
        from PySide6.QtWidgets import QApplication

        QApplication.clipboard().setText(self.code_display.text())
        self._set_status("SESSION CODE COPIED")

    def _join(self) -> None:
        if self.client:
            return
        try:
            code = self.join_code.text().strip()
            client = SessionClient(
                code,
                self.join_name.text(),
                on_connected=lambda info: self.signals.connected.emit(info),
                on_error=lambda message: self.signals.error.emit(message),
                on_disconnected=lambda: self.signals.disconnected.emit(),
            )
        except ValueError as exc:
            QMessageBox.warning(self, "Invalid code", str(exc))
            return
        self.client = client
        self._bridge_target = (client.host, client.bridge_port, client.token)
        self.join_button.setEnabled(False)
        self._set_status("CONNECTING…")
        client.start()

    def _joined(self, info: dict[str, Any]) -> None:
        self.leave_button.setEnabled(True)
        self.join_button.setEnabled(False)
        self._set_status(f"CONNECTED · {info.get('host', 'HOST')}")
        self.players_count.setText(f"{info.get('players', 1)} / 8")
        self.players_list.clear()
        self.players_list.addItem("Connected to host lobby")
        self.players_list.addItem("Packet bridge: ready to start")
        self.bridge_button.setEnabled(True)
        self.bridge_status_label.setText("Lobby connected. Select the Switch-facing adapter and start the bridge.")

    def _leave(self) -> None:
        self._stop_bridge()
        if self.client:
            self.client.stop()
            self.client = None
        self._bridge_target = None
        self.bridge_button.setEnabled(False)
        self.join_button.setEnabled(True)
        self.leave_button.setEnabled(False)
        self._set_status("NOT CONNECTED")

    def _lost_connection(self) -> None:
        self._stop_bridge()
        self.client = None
        self._bridge_target = None
        self.bridge_button.setEnabled(False)
        self.join_button.setEnabled(True)
        self.leave_button.setEnabled(False)
        self._set_status("CONNECTION CLOSED")

    def _stop(self) -> None:
        self._stop_bridge()
        if self.bridge_relay:
            self.bridge_relay.stop()
            self.bridge_relay = None
        if self.server:
            self.server.stop()
            self.server = None
        self._bridge_target = None
        self.bridge_button.setEnabled(False)
        self.host_button.setEnabled(True)
        self.stop_button.setEnabled(False)
        self.copy_button.setEnabled(False)
        self.code_display.setText("INKLINK CODE APPEARS HERE")
        self._set_status("NOT CONNECTED")

    def _refresh_adapters(self) -> None:
        self.adapter_combo.clear()
        try:
            interfaces = list_capture_interfaces()
        except RuntimeError as exc:
            self.bridge_status_label.setText(str(exc))
            self.bridge_button.setEnabled(False)
            return
        for interface in interfaces:
            self.adapter_combo.addItem(interface, interface)
        self.bridge_status_label.setText(
            "Use a separate Ethernet adapter connected directly to the Switch. Npcap may require administrator rights."
        )
        self.bridge_button.setEnabled(self._bridge_target is not None)

    def _start_bridge(self) -> None:
        if self.bridge_peer:
            return
        if not self._bridge_target:
            QMessageBox.information(self, "No active session", "Host or join a lobby before starting the packet bridge.")
            return
        interface = self.adapter_combo.currentData()
        if not interface:
            QMessageBox.warning(self, "No adapter selected", "Select the dedicated Switch-facing Ethernet adapter.")
            return
        host, port, token = self._bridge_target
        name = self.name_input.text().strip() if self.server else self.join_name.text().strip()
        peer = BridgePeer(
            host,
            port,
            token,
            str(interface),
            name,
            on_status=lambda message: self.signals.bridge_status.emit(message),
            on_error=lambda message: self.signals.error.emit(message),
        )
        self.bridge_peer = peer
        self.bridge_button.setEnabled(False)
        self.bridge_stop_button.setEnabled(True)
        self.bridge_status_label.setText("Connecting to encrypted relay…")
        peer.start()

    def _stop_bridge(self) -> None:
        if self.bridge_peer:
            self.bridge_peer.stop()
            self.bridge_peer = None
        self.bridge_stop_button.setEnabled(False)
        self.bridge_button.setEnabled(self._bridge_target is not None)
        self.bridge_status_label.setText("Packet bridge stopped.")

    def _set_bridge_status(self, message: str) -> None:
        self.bridge_status_label.setText(message)
        if "active" in message.lower():
            self.bridge_stop_button.setEnabled(True)
        elif "stopped" in message.lower():
            self.bridge_stop_button.setEnabled(False)
            self.bridge_button.setEnabled(self._bridge_target is not None)

    def _show_players(self, players: list[Player]) -> None:
        self.players_list.clear()
        for player in players:
            self.players_list.addItem(f"{player.name}   ·   {player.address}")
        self.players_count.setText(f"{len(players)} / 8")

    def _set_status(self, message: str) -> None:
        self.status_badge.setText("●  " + message)
        self.status_badge.setStyleSheet(
            "color:#d7f326; font-weight:800; padding:8px 12px; background:#202638; border-radius:8px;"
        )

    def _show_error(self, message: str) -> None:
        self._set_status("CONNECTION ERROR")
        QMessageBox.warning(self, "InkLink network", message)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._stop()
        self._leave()
        event.accept()


class LorebookPage(QWidget):
    def __init__(self) -> None:
        super().__init__()
        self._collection_by_id = {collection.id: collection for collection in COLLECTIONS}
        self._entries: list[dict[str, str]] = []
        self._current_collection: Collection | None = None
        self._collection_tasks: list[CollectionTask] = []
        self._image_labels: dict[str, QLabel] = {}
        self._image_cache: dict[str, QPixmap] = {}
        self._pool = QThreadPool.globalInstance()
        self._build_ui()
        for collection in COLLECTIONS:
            item = QListWidgetItem(f"{collection.game}\n  {collection.title}")
            item.setData(Qt.ItemDataRole.UserRole, collection.id)
            self.collection_list.addItem(item)
        self.collection_list.currentItemChanged.connect(self._collection_selected)
        self.search.textChanged.connect(self._render_entries)
        self.collection_list.setCurrentRow(0)

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 20, 22, 20)
        outer.setSpacing(14)
        head = QHBoxLayout()
        left = QVBoxLayout()
        eyebrow = QLabel("SPLATOON ARCHIVE")
        eyebrow.setObjectName("eyebrow")
        title = QLabel("Lorebook")
        title.setObjectName("hero")
        subtitle = QLabel("Source-linked collections, loaded from Inkipedia.")
        subtitle.setObjectName("muted")
        left.addWidget(eyebrow)
        left.addWidget(title)
        left.addWidget(subtitle)
        head.addLayout(left)
        head.addStretch(1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search entries…")
        self.search.setMaximumWidth(300)
        head.addWidget(self.search, 0, Qt.AlignmentFlag.AlignBottom)
        outer.addLayout(head)

        split = QSplitter(Qt.Orientation.Horizontal)
        split.setChildrenCollapsible(False)
        split.setHandleWidth(8)
        self.collection_list = QListWidget()
        self.collection_list.setMinimumWidth(210)
        self.collection_list.setMaximumWidth(250)
        split.addWidget(self.collection_list)

        right = QWidget()
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(12, 0, 0, 0)
        right_layout.setSpacing(10)
        self.collection_title = QLabel("Choose a collection")
        self.collection_title.setStyleSheet("font-size:18pt; font-weight:800;")
        self.collection_description = QLabel("")
        self.collection_description.setObjectName("muted")
        self.collection_description.setWordWrap(True)
        self.load_status = QLabel("Select a collection to load its entries.")
        self.load_status.setObjectName("muted")
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.grid_host = QWidget()
        self.grid = QGridLayout(self.grid_host)
        self.grid.setContentsMargins(4, 4, 10, 10)
        self.grid.setSpacing(12)
        self.scroll.setWidget(self.grid_host)
        self.detail = QFrame()
        self.detail.setObjectName("panel")
        detail_layout = QHBoxLayout(self.detail)
        detail_layout.setContentsMargins(14, 12, 14, 12)
        self.detail_image = QLabel("SELECT AN ENTRY")
        self.detail_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.detail_image.setFixedSize(180, 112)
        self.detail_image.setStyleSheet(
            "background:#111622; color:#758197; border-radius:8px; font-weight:800;"
        )
        info_layout = QVBoxLayout()
        self.detail_title = QLabel("Select an entry")
        self.detail_title.setStyleSheet("font-size:14pt; font-weight:800;")
        self.detail_group = QLabel("The original wiki text remains on its source page.")
        self.detail_group.setObjectName("muted")
        self.open_source = QPushButton("Open original source")
        self.open_source.setObjectName("primary")
        self.open_source.setEnabled(False)
        self.open_source.clicked.connect(self._open_source)
        info_layout.addWidget(self.detail_title)
        info_layout.addWidget(self.detail_group)
        info_layout.addStretch(1)
        info_layout.addWidget(self.open_source, 0, Qt.AlignmentFlag.AlignLeft)
        detail_layout.addWidget(self.detail_image)
        detail_layout.addLayout(info_layout, 1)

        right_layout.addWidget(self.collection_title)
        right_layout.addWidget(self.collection_description)
        right_layout.addWidget(self.load_status)
        right_layout.addWidget(self.scroll, 1)
        right_layout.addWidget(self.detail)
        split.addWidget(right)
        split.setSizes([225, 900])
        outer.addWidget(split, 1)

    def _collection_selected(
        self, current: QListWidgetItem | None, _previous: QListWidgetItem | None
    ) -> None:
        if not current:
            return
        collection_id = current.data(Qt.ItemDataRole.UserRole)
        collection = self._collection_by_id.get(collection_id)
        if not collection:
            return
        self._current_collection = collection
        self.collection_title.setText(f"{collection.game}  /  {collection.title}")
        self.collection_description.setText(collection.description)
        self.load_status.setText("Loading headings and online image previews…")
        self._clear_grid()
        self._entries = []
        task = CollectionTask(collection)
        task.signals.loaded.connect(self._collection_loaded)
        task.signals.failed.connect(self._collection_failed)
        task.finished.connect(lambda current_task=task: self._forget_collection_task(current_task))
        self._collection_tasks.append(task)
        task.start()

    def _forget_collection_task(self, task: CollectionTask) -> None:
        try:
            self._collection_tasks.remove(task)
        except ValueError:
            pass
        task.deleteLater()

    def _collection_loaded(self, collection_id: str, entries: list[dict[str, str]]) -> None:
        if not self._current_collection or self._current_collection.id != collection_id:
            return
        self._entries = entries
        self.load_status.setText(f"{len(entries)} entries found · images load from the source site")
        self._render_entries()

    def _collection_failed(self, collection_id: str, message: str) -> None:
        if not self._current_collection or self._current_collection.id != collection_id:
            return
        self.load_status.setText(f"Could not load this source: {message}")
        self._clear_grid()
        retry = QLabel("Check your internet connection, then select the collection again.")
        retry.setObjectName("muted")
        self.grid.addWidget(retry, 0, 0)

    def _clear_grid(self) -> None:
        self._image_labels.clear()
        while self.grid.count():
            item = self.grid.takeAt(0)
            widget = item.widget()
            if widget:
                widget.deleteLater()

    def _render_entries(self) -> None:
        self._clear_grid()
        query = self.search.text().strip().casefold()
        visible = [
            entry
            for entry in self._entries
            if query in (entry.get("title", "") + " " + entry.get("group", "")).casefold()
        ]
        if not visible:
            message = "No entries match this search." if self._entries else "No entries are loaded yet."
            label = QLabel(message)
            label.setObjectName("muted")
            self.grid.addWidget(label, 0, 0)
            return
        for index, entry in enumerate(visible):
            row, column = divmod(index, 3)
            card = self._make_card(entry)
            self.grid.addWidget(card, row, column)
            image_url = entry.get("image_url", "")
            if image_url:
                cached = self._image_cache.get(image_url)
                if cached:
                    self._set_card_image(entry["id"], cached)
                else:
                    task = ImageTask(entry["id"], image_url)
                    task.signals.loaded.connect(self._image_loaded)
                    self._pool.start(task)

    def _make_card(self, entry: dict[str, str]) -> QWidget:
        card = QFrame()
        card.setObjectName("entryCard")
        card.setMinimumWidth(150)
        card.setMaximumWidth(360)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(7)
        image = QLabel("INKIPEDIA")
        image.setAlignment(Qt.AlignmentFlag.AlignCenter)
        image.setFixedHeight(104)
        image.setMinimumWidth(135)
        image.setStyleSheet("background:#111622; color:#71809a; border-radius:7px; font-weight:800;")
        self._image_labels[entry["id"]] = image
        title = QLabel(entry.get("title", "Untitled"))
        title.setWordWrap(True)
        title.setStyleSheet("font-weight:800; color:#f3f5fa;")
        group = QLabel(entry.get("group", "") or "Lore entry")
        group.setObjectName("muted")
        open_button = QPushButton("View entry")
        open_button.setObjectName("quiet")
        open_button.clicked.connect(lambda _checked=False, value=entry: self._select_entry(value))
        layout.addWidget(image)
        layout.addWidget(title)
        layout.addWidget(group)
        layout.addWidget(open_button)
        return card

    @Slot(str, bytes)
    def _image_loaded(self, entry_id: str, data: bytes) -> None:
        pixmap = QPixmap()
        if not pixmap.loadFromData(data):
            return
        entry = next((item for item in self._entries if item.get("id") == entry_id), None)
        if entry:
            url = entry.get("image_url", "")
            if url:
                self._image_cache[url] = pixmap
        self._set_card_image(entry_id, pixmap)

    def _set_card_image(self, entry_id: str, pixmap: QPixmap) -> None:
        label = self._image_labels.get(entry_id)
        if label:
            label.setPixmap(
                pixmap.scaled(
                    label.size(),
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            label.setText("")

    def _select_entry(self, entry: dict[str, str]) -> None:
        self.detail_title.setText(entry.get("title", "Untitled"))
        group = entry.get("group", "")
        self.detail_group.setText(
            (group + " · " if group else "") + "Open the source for the complete original material."
        )
        self.open_source.setEnabled(True)
        self._selected_url = entry.get("source_url", "")
        image_url = entry.get("image_url", "")
        pixmap = self._image_cache.get(image_url)
        if pixmap:
            self.detail_image.setPixmap(
                pixmap.scaled(
                    self.detail_image.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self.detail_image.setText("")
        else:
            self.detail_image.setPixmap(QPixmap())
            self.detail_image.setText("PREVIEW UNAVAILABLE" if not image_url else "LOADING SOURCE IMAGE")
            if image_url:
                task = ImageTask(entry["id"], image_url)
                task.signals.loaded.connect(self._detail_image_loaded)
                self._pool.start(task)

    @Slot(str, bytes)
    def _detail_image_loaded(self, _entry_id: str, data: bytes) -> None:
        pixmap = QPixmap()
        if pixmap.loadFromData(data):
            self.detail_image.setPixmap(
                pixmap.scaled(
                    self.detail_image.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
            self.detail_image.setText("")

    def _open_source(self) -> None:
        url = getattr(self, "_selected_url", "")
        if url:
            QDesktopServices.openUrl(QUrl(url))


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("InkLink")
        self.resize(1180, 820)
        self.setMinimumSize(900, 640)
        self.setStyleSheet(APP_STYLE)
        central = QWidget()
        layout = QVBoxLayout(central)
        layout.setContentsMargins(16, 14, 16, 16)
        layout.setSpacing(10)
        brand_row = QHBoxLayout()
        brand = QLabel("INKLINK")
        brand.setStyleSheet("font-size:14pt; font-weight:900; letter-spacing:2px; color:#d7f326;")
        tagline = QLabel("SPLATOON COMMUNITY CLIENT")
        tagline.setObjectName("muted")
        brand_row.addWidget(brand)
        brand_row.addSpacing(10)
        brand_row.addWidget(tagline)
        brand_row.addStretch(1)
        version = QLabel("PROTOTYPE 0.1.0")
        version.setObjectName("muted")
        brand_row.addWidget(version)
        layout.addLayout(brand_row)

        self.tabs = QTabWidget()
        self.custom_play = CustomPlayPage()
        self.lorebook = LorebookPage()
        self.tabs.addTab(self.custom_play, "CUSTOM PLAY")
        self.tabs.addTab(self.lorebook, "LOREBOOK")
        layout.addWidget(self.tabs, 1)
        self.setCentralWidget(central)

    def closeEvent(self, event) -> None:  # noqa: N802 - Qt override
        self.custom_play.closeEvent(event)
        event.accept()
