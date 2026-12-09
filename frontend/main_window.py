"""The desktop window owns UI state. LANLink owns sockets and persistence."""

from pathlib import Path

from PySide6.QtCore import QSize, Qt, QTimer, Slot
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QDialog, QFileDialog, QFrame, QHBoxLayout, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton,
    QSplitter, QVBoxLayout, QWidget,
)

from .appearance import CONNECTION, PRESENCE, avatar, error_text, label
from .chat_panel import ChatPanel
from .settings_dialog import SettingsDialog
from .signals import Actions
from .transfer_panel import TransferPanel

HISTORY_PAGE = 250


class MainWindow(QMainWindow):
    def __init__(self, service, signals):
        super().__init__()
        self.service = service
        self.actions = Actions(signals)
        self.profile = service.profile()
        self.peers = {}
        self.conversations = {}
        self.connections = {}
        self.drafts = {}
        self.read_through = {}
        self.selected = ""
        self.pending_send = set()
        self.ready_to_close = False

        self.setWindowTitle("LANLink Desktop")
        self.resize(860, 640)
        self.setMinimumSize(580, 460)
        self.build()
        self.show_profile()
        self.update_lists()
        self.update_selected()

        self.summary_timer = QTimer(self, interval=50, singleShot=True)
        self.summary_timer.timeout.connect(self.refresh_conversations)
        signals.received.connect(self.on_event, Qt.ConnectionType.QueuedConnection)
        self.actions.run(service.start_network)
        self.refresh_conversations()
        self.actions.run(service.store.transfers, finished="transfers_loaded")

    def build(self):
        outer = QWidget()
        layout = QVBoxLayout(outer)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.build_header())

        self.chat = ChatPanel()
        self.details = TransferPanel(self.service.config.downloads)
        self.details.setObjectName("peerDetails")
        self.details.setMinimumHeight(150)
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        self.chat.setMinimumWidth(325)
        self.splitter.addWidget(self.build_device_column())
        self.splitter.addWidget(self.chat)
        self.splitter.setChildrenCollapsible(False)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setSizes([240, 620])
        self.details.hide()
        layout.addWidget(self.splitter, 1)

        self.notice_label = label("", "notice", True)
        self.notice_label.setMinimumHeight(28)
        self.notice_label.hide()
        layout.addWidget(self.notice_label)
        self.notice_timer = QTimer(self, interval=5500, singleShot=True)
        self.notice_timer.timeout.connect(self.notice_label.hide)
        self.setCentralWidget(outer)
        self.connect_controls()

    def build_header(self):
        header = QFrame()
        header.setObjectName("mainHeader")
        row = QHBoxLayout(header)
        row.setContentsMargins(20, 10, 20, 10)
        row.addWidget(label("LANLink", "wordmark"))
        self.profile_name = label("", "muted")
        row.addWidget(self.profile_name, 1)
        self.network_label = label("Đang khởi động…", "muted")
        row.addWidget(self.network_label)
        settings = QPushButton("Cài đặt")
        settings.clicked.connect(self.open_settings)
        row.addWidget(settings)
        return header

    def connect_controls(self):
        self.chat.send_requested.connect(self.send_message)
        self.chat.attachment_requested.connect(self.send_file)
        self.chat.bottom_reached.connect(self.mark_read)
        self.chat.details_requested.connect(self.toggle_details)
        self.chat.older_requested.connect(self.load_older)
        self.device_list.itemClicked.connect(self.choose_device)
        self.device_list.itemActivated.connect(self.choose_device)
        self.details.connect_button.clicked.connect(self.toggle_connection)
        self.details.notice.connect(self.notice)
        QShortcut(QKeySequence("Ctrl+K"), self, activated=self.device_list.setFocus)
        QShortcut(QKeySequence("Ctrl+O"), self, activated=self.send_file)
        QShortcut(QKeySequence("F1"), self, activated=self.show_help)

    def show_profile(self):
        self.profile_name.setText(f'{self.profile["name"]} · {PRESENCE[self.profile["status"]]}')

    def build_device_column(self):
        panel = QFrame()
        panel.setMinimumWidth(220)
        column = QVBoxLayout(panel)
        column.setContentsMargins(0, 0, 0, 0)
        column.setSpacing(0)
        devices = QVBoxLayout()
        devices.setContentsMargins(14, 14, 14, 8)
        devices.setSpacing(8)
        devices.addWidget(label("Thiết bị trong LAN", "section"))
        self.devices_empty = label("Chưa thấy thiết bị nào.", "muted", True)
        devices.addWidget(self.devices_empty)
        self.device_list = QListWidget()
        self.device_list.setObjectName("devices")
        self.device_list.setAccessibleName("Thiết bị trong LAN và lịch sử ngoại tuyến")
        self.device_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.device_list.setMinimumHeight(76)
        devices.addWidget(self.device_list)
        column.addLayout(devices, 1)
        column.addWidget(self.details, 2)
        return panel

    def choose_device(self, item):
        if peer_id := item.data(Qt.ItemDataRole.UserRole):
            self.select(peer_id)

    def update_lists(self):
        live = sorted(self.peers, key=lambda key: (self.peers[key]["status"] != "online", self.peers[key]["name"].casefold()))
        offline = [key for key in self.conversations if key not in self.peers]
        self.devices_empty.setVisible(not live)
        items = [self.device_row(key) for key in live]
        if offline:
            items.append(("Lịch sử ngoại tuyến", "", ""))
            items.extend(self.device_row(key) for key in offline)
        device_list = self.device_list
        current_items = [device_list.item(i) for i in range(device_list.count())]
        if items != [(item.text(), item.data(Qt.ItemDataRole.UserRole), item.toolTip()) for item in current_items]:
            device_list.clear()
            for caption, peer_id, tooltip in items:
                item = QListWidgetItem(caption)
                item.setData(Qt.ItemDataRole.UserRole, peer_id)
                item.setToolTip(tooltip)
                item.setSizeHint(QSize(0, 48 if peer_id else 30))
                if not peer_id:
                    item.setFlags(Qt.ItemFlag.NoItemFlags)
                device_list.addItem(item)
        index = next((i for i, (_, key, _) in enumerate(items) if key and key == self.selected), -1)
        device_list.setCurrentRow(index)
        if not self.selected:
            self.chat.empty.setText(
                "Chọn một thiết bị ở cột bên trái." if items
                else "Mở LANLink trên máy còn lại."
            )

    def device_row(self, peer_id):
        peer = self.get_peer(peer_id)
        unread = self.conversations.get(peer_id, {}).get("unread", 0)
        status = PRESENCE[peer["status"]]
        if unread:
            status += f" · {unread} chưa đọc"
        return f'{peer["name"]}\n{status}', peer_id, f'{peer["name"]} · {peer["ip"]}:{peer["tcp_port"]}'

    def get_peer(self, peer_id):
        if peer_id in self.peers:
            return self.peers[peer_id]
        saved = self.conversations.get(peer_id)
        return dict(saved, status="offline") if saved else None

    def select(self, peer_id):
        if peer_id == self.selected:
            return
        # Giữ bản nháp theo từng thiết bị khi chuyển cuộc trò chuyện.
        if self.selected:
            self.drafts[self.selected] = self.chat.composer.toPlainText()
        self.selected = peer_id
        self.chat.clear_history(bool(peer_id))
        self.chat.composer.setPlainText(self.drafts.get(peer_id, ""))
        self.details.select(peer_id)
        self.update_lists()
        self.update_selected()
        if peer_id:
            self.load_history(None)
        if peer_id in self.peers and self.connections.get(peer_id) not in ("paused", "connected", "connecting"):
            self.actions.run(self.service.connect, peer_id, peer_id=peer_id)

    def update_selected(self):
        peer = self.get_peer(self.selected)
        state = self.connections.get(self.selected, "disconnected")
        online = self.selected in self.peers
        connected = state == "connected"
        file_available = online and state != "paused"
        connection_status = CONNECTION[state]
        if online or connected:
            chat_status = connection_status
        else:
            chat_status = PRESENCE["offline"] if peer else ""
        name = peer["name"] if peer else "Tin nhắn"
        self.chat.set_conversation(name, chat_status)
        self.chat.set_available(connected or file_available, file_available)
        if self.selected in self.pending_send:
            self.chat.send_button.setEnabled(False)

        diagnostics = "Địa chỉ và trạng thái TCP sẽ hiện tại đây."
        if peer:
            presence = PRESENCE[peer["status"]]
            diagnostics = f'{peer["ip"]}:{peer["tcp_port"]}\n{presence}  ·  {connection_status}'
            self.details.avatar.setPixmap(avatar(name, peer["avatar"], 42, peer["status"]))
        self.details.avatar.setVisible(bool(peer))
        self.details.peer.setText(name if peer else "Chưa chọn thiết bị")
        self.details.diagnostics.setText(diagnostics)
        self.details.connect_button.setVisible(online or connected)
        self.details.connect_button.setEnabled(state != "connecting")
        self.details.connect_button.setText("Ngắt kết nối" if connected else "Kết nối")

    def refresh_conversations(self):
        self.actions.run(self.service.store.conversations, finished="conversations_loaded")

    def load_older(self):
        if self.chat.loaded_ids:
            self.chat.older.setEnabled(False)
            self.load_history(self.chat.loaded_ids[0])

    def load_history(self, before):
        self.actions.run(self.service.store.messages, self.selected, before, HISTORY_PAGE + 1,
                         finished="history_loaded", peer_id=self.selected, before=before)

    # Chỉ đánh dấu đã đọc khi cửa sổ đang hoạt động và người dùng ở gần cuối đoạn chat.
    def mark_read(self):
        peer_id = self.selected
        if not self.isActiveWindow() or not peer_id or not self.chat.near_bottom() or not self.chat.loaded_ids:
            return
        through = self.chat.loaded_ids[-1]
        if through <= self.read_through.get(peer_id, 0):
            return
        self.read_through[peer_id] = through
        self.actions.run(self.service.store.mark_read, peer_id, through, finished="read_saved")

    def toggle_details(self):
        self.details.setVisible(self.chat.details_button.isChecked())

    def toggle_connection(self):
        peer_id = self.selected
        connected = self.connections.get(peer_id) == "connected"
        if connected or peer_id in self.peers:
            action = self.service.leave if connected else self.service.connect
            self.actions.run(action, peer_id, peer_id=peer_id)

    def send_message(self):
        if not self.chat.send_button.isEnabled() or self.selected in self.pending_send:
            return
        peer_id = self.selected
        draft = self.chat.composer.toPlainText()
        command = draft.strip()
        if command.startswith("/"):
            if command == "/help":
                self.show_help()
            else:
                self.notice("Lệnh không hợp lệ. Dùng /help hoặc F1 để xem trợ giúp.")
            return
        self.pending_send.add(peer_id)
        self.chat.send_button.setEnabled(False)
        self.actions.run(self.service.send_message, peer_id, draft, finished="message_accepted", peer_id=peer_id, draft=draft)

    def send_file(self):
        if not self.chat.attach.isEnabled():
            return
        peer_id = self.selected
        # Hộp thoại chọn một file; backend sẽ khởi chạy lượt truyền trong luồng nền.
        path, _ = QFileDialog.getOpenFileName(
            self, "Chọn tệp để gửi", options=QFileDialog.Option.DontUseNativeDialog
        )
        if path:
            self.chat.details_button.setChecked(True)
            self.toggle_details()
            self.actions.run(self.service.send_file, peer_id, Path(path), peer_id=peer_id)

    def notice(self, message):
        self.notice_label.setText(message)
        self.notice_label.show()
        self.notice_timer.start()

    def show_help(self):
        QMessageBox.information(self, "Trợ giúp LANLink",
            "Chọn thiết bị để kết nối TCP. Enter gửi tin, Shift+Enter xuống dòng.\n"
            "Ctrl+K chuyển đến danh sách thiết bị, Ctrl+O đính kèm tệp, F1 hoặc /help mở trợ giúp.\n"
            "Mở Tệp và kết nối để xem lượt truyền hoặc ngắt kết nối.")

    def open_settings(self):
        dialog = SettingsDialog(self.profile, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.actions.run(self.service.update, dialog.result_values)

    @Slot(str, object)
    # Nhận sự kiện trên luồng giao diện rồi cập nhật widget tương ứng.
    def on_event(self, kind, data):
        if kind == "shutdown_complete":
            self.ready_to_close = True
            self.close()
            return
        if self.actions.closing:
            return
        if kind.startswith("peer_"):
            self.on_presence(kind, data["peer"])
        elif kind == "network_changed":
            self.on_network_changed(data["network"])
        elif kind == "connection_changed":
            self.on_connection(data)
        elif kind == "profile_updated":
            self.profile = data["profile"]
            self.show_profile()
        elif kind in ("message_received", "message_updated"):
            self.display_message(data["message"])
            if kind == "message_received" and self.profile["notifications"]:
                peer_id = data["message"]["peer_id"]
                peer = self.get_peer(peer_id)
                if peer and peer_id != self.selected:
                    self.notice(f'Tin nhắn mới từ {peer["name"]}.')
        elif kind == "history_loaded":
            self.on_history_loaded(data)
        elif kind == "message_accepted":
            self.on_message_accepted(data)
        elif kind == "conversations_loaded":
            self.conversations = {item["peer_id"]: item for item in data["result"]}
            self.update_lists()
            self.update_selected()
        elif kind == "read_saved":
            self.summary_timer.start()
        elif kind == "transfer_updated":
            self.on_transfer_updated(data["transfer"])
        # Giữ bản ghi đã được cập nhật trực tiếp nếu lịch sử tải về sau.
        elif kind == "transfers_loaded":
            for transfer in reversed(data["result"]):
                if transfer["transfer_id"] not in self.details.cards:
                    self.details.update_transfer(transfer)
        elif kind in ("action_error", "network_error"):
            if "before" in data and data["peer_id"] == self.selected:
                self.chat.older.setEnabled(True)
            if "draft" in data:
                self.pending_send.discard(data["peer_id"])
                self.update_selected()
            self.notice(error_text(data["error"]))

    def on_network_changed(self, network):
        ip = network["ip"]
        self.network_label.setText(ip or "Mạng chưa sẵn sàng")
        self.network_label.setToolTip(f'TCP {network["tcp_port"]} · UDP {network["udp_port"]}' if ip else "")
        if network["error"]:
            self.notice(error_text(network["error"]))

    def on_history_loaded(self, data):
        # Bỏ qua lịch sử trả về muộn nếu người dùng đã chuyển sang cuộc trò chuyện khác.
        if data["peer_id"] != self.selected:
            return
        results = data["result"]
        before = data["before"]
        messages = [message for message in results[-HISTORY_PAGE:] if message["seq"] not in self.chat.bubbles]
        self.chat.older.setEnabled(True)
        self.chat.older.setVisible(len(results) > HISTORY_PAGE)
        if before is None:
            for message in messages:
                self.chat.show_message(message)
            QTimer.singleShot(0, self.mark_read)
        elif before in self.chat.bubbles:
            self.chat.show_older(messages)

    def on_transfer_updated(self, transfer):
        self.details.update_transfer(transfer)
        state = transfer["state"]
        if state == "failed":
            self.notice(error_text(transfer["error"]))
        elif state == "completed" and transfer["direction"] == "in":
            self.notice(f'Đã nhận tệp {transfer["filename"]}.')
        self.summary_timer.start()

    def on_presence(self, kind, peer):
        peer_id = peer["peer_id"]
        if kind == "peer_offline":
            self.peers.pop(peer_id, None)
            if peer_id == self.selected and peer_id not in self.conversations:
                self.conversations[peer_id] = dict(peer, unread=0, last_text=None)
        else:
            self.peers[peer_id] = peer
        self.update_lists()
        self.update_selected()
        self.summary_timer.start()
        if self.profile["notifications"] and kind != "peer_updated":
            status = PRESENCE[peer["status"]]
            if kind == "peer_offline" and self.connections.get(peer_id) == "connected":
                status = "Mất tín hiệu UDP, phiên chat TCP vẫn mở"
            self.notice(f'{peer["name"]} · {status}')

    def on_connection(self, data):
        peer_id, state = data["peer_id"], data["state"]
        previous = self.connections.get(peer_id)
        self.connections[peer_id] = state
        if peer_id == self.selected:
            error = data["error"]
            if error == "peer_offline":
                self.select("")
                self.notice(error_text(error))
                return
            if state == "disconnected" and previous == "connected":
                self.select("")
                self.notice("Thiết bị đã đóng phiên TCP. Chọn một thiết bị để tiếp tục.")
                return
            self.update_selected()
            if state == "paused":
                self.chat.details_button.setChecked(True)
                self.toggle_details()
            elif error:
                self.notice(error_text(error))

    def display_message(self, message):
        if message["peer_id"] == self.selected:
            self.chat.show_message(message)
            QTimer.singleShot(0, self.mark_read)
        self.summary_timer.start()

    def on_message_accepted(self, data):
        peer_id = data["peer_id"]
        self.pending_send.discard(peer_id)
        # Chỉ xóa đúng bản nháp đã gửi để giữ phần người dùng nhập thêm trong lúc chờ.
        if peer_id == self.selected and self.chat.composer.toPlainText() == data["draft"]:
            self.chat.composer.clear()
        elif peer_id != self.selected and self.drafts.get(peer_id) == data["draft"]:
            self.drafts.pop(peer_id, None)
        message = data["result"]
        if peer_id != self.selected or message["seq"] not in self.chat.bubbles:
            self.display_message(message)
        self.update_selected()

    def changeEvent(self, event):
        super().changeEvent(event)
        if hasattr(self, "chat") and self.isActiveWindow():
            QTimer.singleShot(0, self.mark_read)

    def closeEvent(self, event):
        if self.ready_to_close:
            event.accept()
            return
        # Giữ cửa sổ mở đến khi backend đóng kết nối và báo shutdown_complete.
        event.ignore()
        self.setEnabled(False)
        self.network_label.setText("Đang đóng các kết nối…")
        self.actions.stop(self.service.close)

