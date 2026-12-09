"""Start one LANLink peer."""

import logging
import sys
from pathlib import Path

from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox

from backend.app_config import Config
from backend.wire_protocol import DEFAULT_AVATAR
from frontend.appearance import apply_dark_theme
from frontend.main_window import MainWindow
from frontend.settings_dialog import SettingsDialog
from frontend.signals import NetworkSignals
from backend.lan_service import LanLink
from launch_options import ROOT, MIB, launch_options


# Tham số dòng lệnh được ưu tiên hơn thiết lập đã lưu và giá trị mặc định.
def read_parameters(settings, options):
    values = {
        "tcp_port": options.tcp_port or settings.value("tcp_port", 5000, type=int),
        "udp_port": options.udp_port or settings.value("udp_port", 9999, type=int),
        "broadcast": str(options.broadcast or settings.value("broadcast", "", type=str)),
        "downloads": str(options.downloads or settings.value("downloads", str(ROOT / "downloads"), type=str)),
        "file_limit_mib": options.file_limit_mib or settings.value("file_limit_mib", 512, type=int),
    }
    values["downloads"] = str(Path(values["downloads"]).expanduser().absolute())
    return values


# Đổi giới hạn MiB sang byte và gom cấu hình cho một phiên LANLink.
def make_service(options, parameters, directory, signals):
    config = Config(
        directory, Path(parameters["downloads"]),
        tcp_port=parameters["tcp_port"], udp_port=parameters["udp_port"],
        interface=str(options.interface) if options.interface else None,
        broadcast=parameters["broadcast"] or None,
        file_limit=parameters["file_limit_mib"] * MIB, name=options.name,
        targets=tuple(options.discovery_target),
    )
    return LanLink(config, signals)


def main():
    # Dùng UTF-8 để giữ tiếng Việt khi đầu ra console trên Windows bị chuyển hướng.
    for output in (sys.stdout, sys.stderr):
        if hasattr(output, "reconfigure"):
            output.reconfigure(encoding="utf-8", errors="backslashreplace")
    options = launch_options("LANLink Desktop · Chat và truyền tệp trong LAN")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s · %(message)s")
    app = QApplication([])
    app.setApplicationName("LANLink Desktop")
    app.setStyle("Fusion")
    apply_dark_theme()
    directory = (options.data_dir or ROOT / ".lanlink" / str(options.tcp_port or "default")).expanduser().absolute()
    settings = QSettings(str(directory / "desktop.ini"), QSettings.Format.IniFormat)
    signals = NetworkSignals()
    service = None

    try:
        parameters = read_parameters(settings, options)
        service = make_service(options, parameters, directory, signals)
        profile = service.profile()
        changes = {}
        # Mở thiết lập lần đầu nếu chưa có tên.
        if not profile["name"]:
            dialog = SettingsDialog(profile, first_run=True)
            if dialog.exec() != QDialog.DialogCode.Accepted:
                service.close()
                return 0
            changes.update(dialog.result_values)
        # Áp dụng màu hồng cho hồ sơ GUI cũ trước khi mở các socket.
        if profile["avatar"] != DEFAULT_AVATAR:
            changes["avatar"] = DEFAULT_AVATAR
        if changes:
            service.update(changes)
        window = MainWindow(service, signals)
        window.show()
    except Exception as exc:
        logging.exception("Cannot start LANLink")
        if service is not None:
            service.close()
        QMessageBox.critical(None, "LANLink", f"Không thể mở LANLink.\n{exc}")
        return 1
    # Chạy vòng lặp sự kiện Qt cho đến khi ứng dụng thoát.
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())

