"""Chạy một phiên LANLink trong terminal."""

import sys
from contextlib import nullcontext
from pathlib import Path

from prompt_toolkit import PromptSession
from prompt_toolkit.patch_stdout import patch_stdout

from backend.app_config import Config
from backend.app_errors import LanError
from backend.lan_service import LanLink
from launch_options import ROOT, MIB, launch_options

HELP = """Lệnh CLI
  /list                  Xem các thiết bị trong LAN
  /chat <tên | số>       Chọn thiết bị để nhắn tin
  /send <đường dẫn>      Gửi tệp cho thiết bị đang chọn
  /status <online|away>  Đổi trạng thái hiện diện
  /leave                 Ngắt phiên chat đang chọn
  /help                  Xem danh sách lệnh
  /quit                  Thoát chương trình
  Nhập nội dung rồi nhấn Enter để gửi tin."""

PRESENCE = {"online": "Trực tuyến", "away": "Vắng mặt", "offline": "Ngoại tuyến"}
TRANSFER = {
    "waiting": "Đang chuẩn bị", "transferring": "Đang truyền", "verifying": "Đang xác minh",
    "completed": "Hoàn tất", "failed": "Thất bại",
}
ERRORS = {
    "address_in_use": "Cổng đã được dùng hoặc bị chặn.",
    "interface_unavailable": "Không tìm thấy card IPv4 đã chọn.",
    "peer_offline": "Thiết bị không còn trực tuyến.",
    "connection_failed": "Không kết nối được thiết bị.",
    "chat_paused": "Dùng /chat để mở lại phiên trò chuyện.",
    "ack_timeout": "Máy nhận chưa xác nhận tin.",
    "file_missing": "Không tìm thấy tệp đã chọn.",
    "file_unreadable": "Không đọc được tệp đã chọn.",
    "file_limit": "Tệp vượt giới hạn dung lượng.",
}
# Hiển thị ký tự điều khiển dưới dạng chữ để dữ liệu mạng không điều khiển terminal.
CONTROL = {code: f"\\x{code:02x}" for code in (*range(32), *range(127, 160))}


def show(text):
    print(text.translate(CONTROL), flush=True)


def show_error(code):
    show(f"Lỗi: {ERRORS.get(code, code)}")


class Console:
    def __init__(self, config):
        self.selected = None
        self.numbered_peers = {}
        self.service = LanLink(config, self)

    def emit(self, kind, **data):
        if kind in ("peer_online", "peer_offline", "peer_status_changed"):
            peer = data["peer"]
            show(f'{peer["name"]} · {PRESENCE[peer["status"]]}')
        elif kind == "message_received":
            message = data["message"]
            peer_id = message["peer_id"]
            peer = self.service.registry.get(peer_id)
            selected = self.selected
            name = peer.name if peer else peer_id
            show(f'{name}: {message["text"]}')
            if selected and selected["peer_id"] == peer_id:
                self.service.store.mark_read(peer_id, message["seq"])
        elif kind == "message_updated":
            message = data["message"]
            if message["state"] == "sent":
                show(f'Đã xác nhận: {message["text"]}')
            elif message["state"] == "failed":
                show_error(message["error"])
        elif kind == "transfer_updated":
            transfer = data["transfer"]
            direction = "Gửi" if transfer["direction"] == "out" else "Nhận"
            state = TRANSFER[transfer["state"]]
            show(f'{direction} {transfer["filename"]} · {state} · {transfer["progress"]}%')
            if transfer["saved_name"]:
                show(f'Đã lưu: {self.service.config.downloads / transfer["saved_name"]}')
            if transfer["error"]:
                show_error(transfer["error"])
        elif kind == "connection_changed":
            peer = self.selected
            if peer and peer["peer_id"] == data["peer_id"]:
                if data["state"] == "connected":
                    show(f'Đã kết nối TCP với {peer["name"]}.')
                elif data["state"] == "disconnected":
                    show(f'Đã ngắt kết nối TCP với {peer["name"]}.')
                if data["error"]:
                    show_error(data["error"])
        elif kind in ("network_error", "action_error"):
            show_error(data["error"])

    def list_peers(self):
        peers = sorted(self.service.registry.snapshot(), key=lambda peer: peer["name"].casefold())
        unread = {row["peer_id"]: row["unread"] for row in self.service.store.conversations()}
        self.numbered_peers = {str(number): peer["peer_id"] for number, peer in enumerate(peers, 1)}
        if not peers:
            show("Chưa thấy thiết bị nào trong LAN.")
        for number, peer in enumerate(peers, 1):
            count = unread.get(peer["peer_id"], 0)
            show(f'{number}. {peer["name"]} · {peer["ip"]}:{peer["tcp_port"]} · {PRESENCE[peer["status"]]}'
                 + (f" · {count} chưa đọc" if count else ""))

    def select_peer(self, name_or_number):
        peers = self.service.registry.snapshot()
        if name_or_number in self.numbered_peers:
            peer_id = self.numbered_peers[name_or_number]
            matches = [peer for peer in peers if peer["peer_id"] == peer_id]
        else:
            matches = [peer for peer in peers if peer["name"].casefold() == name_or_number.casefold()]
        if len(matches) != 1:
            show("Không tìm thấy thiết bị hoặc có tên trùng. Dùng /list rồi /chat <số>.")
            return
        peer = matches[0]
        self.selected = peer
        peer_id = peer["peer_id"]
        show(f'Đang chat với {peer["name"]}.')
        history = self.service.store.messages(peer_id, before=None, limit=10)
        for message in history:
            name = peer["name"] if message["direction"] == "in" else "Bạn"
            show(f'{name}: {message["text"]}')
        if history:
            self.service.store.mark_read(peer_id, history[-1]["seq"])
        self.service.connect(peer_id)

    def run(self, prompt):
        profile = self.service.profile()
        if not profile["name"]:
            show("Hãy thêm --name để đặt tên hiển thị cho phiên đầu tiên.")
            return 1
        network = self.service.start_network()
        if not network["running"]:
            show_error(network["error"])
            return 1
        show(f'{profile["name"]} · {network["ip"]} · TCP {network["tcp_port"]} · UDP {network["udp_port"]}')
        print(HELP, flush=True)
        while True:
            line = prompt("> ")
            if not line.strip():
                continue
            try:
                if line.lstrip().startswith("/"):
                    command, *arguments = line.split(maxsplit=1)
                    argument = arguments[0].strip() if arguments else ""
                    if command == "/quit":
                        return 0
                    self.command(command, argument)
                elif self.selected:
                    self.service.send_message(self.selected["peer_id"], line)
                else:
                    show("Dùng /chat để chọn thiết bị trước khi gửi tin.")
            except LanError as exc:
                show_error(exc.code)

    def command(self, command, argument):
        if command == "/help":
            print(HELP, flush=True)
        elif command == "/list":
            self.list_peers()
        elif command == "/chat":
            self.select_peer(argument)
        elif command == "/status" and argument in ("online", "away"):
            self.service.update({"status": argument})
            show(f"Trạng thái: {PRESENCE[argument]}")
        elif command == "/leave" and self.selected:
            self.service.leave(self.selected["peer_id"])
            self.selected = None
            show("Đã rời cuộc trò chuyện.")
        elif command == "/send" and self.selected and argument:
            if argument[0] in ('"', "'") and argument[-1] == argument[0]:
                argument = argument[1:-1]
            if argument:
                self.service.send_file(self.selected["peer_id"], Path(argument).expanduser())
            else:
                show("Nhập đường dẫn tệp sau /send.")
        else:
            show("Lệnh thiếu thông tin hoặc chưa chọn thiết bị. Dùng /help để xem cách nhập.")


def main():
    if not sys.stdin.isatty() and hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding="utf-8")
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8", errors="backslashreplace")
    options = launch_options("LANLink CLI · Chat và truyền tệp trong terminal")
    config = Config(
        (options.data_dir or ROOT / ".lanlink" / "cli" / str(options.tcp_port or "default")).expanduser().absolute(),
        (options.downloads or ROOT / "downloads").expanduser().absolute(),
        tcp_port=options.tcp_port or 5000, udp_port=options.udp_port or 9999,
        interface=str(options.interface) if options.interface else None,
        broadcast=str(options.broadcast) if options.broadcast else None,
        file_limit=(options.file_limit_mib or 512) * MIB, name=options.name,
        targets=tuple(options.discovery_target),
    )
    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    prompt = PromptSession().prompt if interactive else input
    try:
        with (patch_stdout() if interactive else nullcontext()):
            console = Console(config)
            try:
                return console.run(prompt)
            finally:
                console.service.close()
    except (EOFError, KeyboardInterrupt):
        return 0
    except (OSError, RuntimeError) as exc:
        show_error(str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
