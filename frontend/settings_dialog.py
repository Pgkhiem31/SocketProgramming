from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLineEdit, QMessageBox, QVBoxLayout,
)

from .appearance import PRESENCE, label


class SettingsDialog(QDialog):
    def __init__(self, profile, parent=None, *, first_run=False):
        super().__init__(parent)
        self.setWindowTitle("Thiết lập LANLink" if first_run else "Cài đặt LANLink")
        self.setMinimumWidth(350)
        self.result_values = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(14)
        layout.addWidget(label("Thiết lập LANLink" if first_run else "Cài đặt", "heading"))

        form = QFormLayout()
        form.setSpacing(12)
        self.name = QLineEdit(profile.get("name", ""))
        self.name.setMaxLength(40)
        self.name.setPlaceholderText("Tên hiển thị trên mạng")
        self.status = QComboBox()
        for status in ("online", "away"):
            self.status.addItem(PRESENCE[status], status)
        self.status.setCurrentIndex(max(0, self.status.findData(profile.get("status", "online"))))
        form.addRow("&Tên hiển thị", self.name)
        form.addRow("T&rạng thái", self.status)
        layout.addLayout(form)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel)
        save_button = buttons.button(QDialogButtonBox.StandardButton.Save)
        save_button.setText("Bắt đầu" if first_run else "Lưu thay đổi")
        save_button.setProperty("primary", True)
        buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Hủy")
        buttons.accepted.connect(self.validate_and_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def validate_and_accept(self):
        name = self.name.text().strip()
        if "|" in name:
            QMessageBox.warning(self, "LANLink", "Tên hiển thị không được chứa ký tự '|'.")
            return
        if not name or not name.isprintable():
            QMessageBox.warning(self, "LANLink", "Nhập tên hiển thị hợp lệ.")
            return
        # Chỉ cập nhật hai trường người dùng sửa trong hộp thoại.
        self.result_values = {"name": name, "status": self.status.currentData()}
        self.accept()
