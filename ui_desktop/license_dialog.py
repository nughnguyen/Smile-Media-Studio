from __future__ import annotations

from PySide6.QtCore import QThread, Signal, Qt
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)

from core.licensing import LicenseClient
from ui_desktop.theme import studio_stylesheet, apply_studio_theme
from ui_desktop.design_tokens import ACCENT, ACCENT_TEXT, BORDER, MUTED, SURFACE, TEXT


class _LicenseWorker(QThread):
    completed = Signal(bool, str)

    def __init__(self, client: LicenseClient, action: str, key: str = "", name: str = "", phone: str = "") -> None:
        super().__init__(); self.client, self.action, self.key, self.name, self.phone = client, action, key, name, phone

    def run(self) -> None:
        try:
            payload = self.client.start_trial() if self.action == "trial" else self.client.activate(self.key, self.name, self.phone)
            plan = str(payload.get("plan", "")).upper()
            until = payload.get("validUntil")
            message = "Đã kích hoạt Smile Media Studio."
            if plan == "TRIAL": message = f"Đã bắt đầu dùng thử 7 ngày. Hạn dùng: {until or '7 ngày'}"
            elif plan in {"LIFETIME", "FOREVER"}: message = "Key vĩnh viễn đã được kích hoạt."
            else: message = f"Gói đã được kích hoạt. Hạn dùng: {until or 'theo key'}"
            self.completed.emit(True, message)
        except Exception as exc:
            self.completed.emit(False, str(exc))


class LicenseDialog(QDialog):
    """One-device trial, key activation and Zalo machine-ID handoff."""

    def __init__(self, client: LicenseClient, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.client = client
        self.worker: _LicenseWorker | None = None
        self.setWindowTitle("Kích hoạt · Smile Media Studio")
        self.setModal(True)
        self.setMinimumWidth(720)
        self.setStyleSheet(studio_stylesheet())
        root = QVBoxLayout(self); root.setContentsMargins(23, 22, 23, 22); root.setSpacing(12)
        brand = QLabel("SMILE MEDIA STUDIO"); brand.setObjectName("FieldLabel")
        title = QLabel("Kích hoạt ứng dụng"); title.setObjectName("PageTitle"); title.setStyleSheet("font-size:26px;font-weight:800")
        intro = QLabel("Dùng thử một lần trên mỗi thiết bị hoặc nhập key do Smile Media cấp."); intro.setObjectName("PageSubtitle")
        root.addWidget(brand); root.addWidget(title); root.addWidget(intro)

        device = QFrame(); device.setObjectName("Card"); row = QHBoxLayout(device); row.setContentsMargins(14, 12, 14, 12)
        info = QVBoxLayout(); label = QLabel("MÃ THIẾT BỊ · GỬI CHO ADMIN ĐỂ NHẬN KEY"); label.setObjectName("FieldLabel")
        self.device_label = QLabel(client.device_id); self.device_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.device_label.setStyleSheet(f"font-family:Consolas,monospace;color:{TEXT};font-size:12px")
        info.addWidget(label); info.addWidget(self.device_label); row.addLayout(info, 1)
        copy = QPushButton("Sao chép mã"); copy.clicked.connect(lambda: QApplication.clipboard().setText(client.device_id)); row.addWidget(copy)
        root.addWidget(device)

        offers = QHBoxLayout(); offers.setSpacing(10)
        plans = (
            ("DÙNG THỬ", "0đ", "7 ngày", "Mỗi thiết bị một lần", "#A0EFC9"),
            ("30 NGÀY", "299.000đ", "30 ngày", "Key do admin cấp", "#FFD84D"),
            ("VĨNH VIỄN", "799.000đ", "Trọn đời", "Key do admin cấp · tiết kiệm nhất", "#A7C3FF"),
        )
        for name, price, duration, desc, color in plans:
            card = QFrame(); card.setObjectName("Card")
            cl = QVBoxLayout(card); cl.setContentsMargins(14, 12, 14, 12); cl.setSpacing(4)
            badge = QLabel(name); badge.setObjectName("PlanBadge"); badge.setProperty("planColor", color); badge.setStyleSheet(f"background:{color};color:#24233E;font-weight:800;font-size:11px;border:2px solid #24233E;border-radius:4px;padding:2px 8px;")
            price_lbl = QLabel(price); price_lbl.setStyleSheet(f"font-size:22px;font-weight:900;color:{TEXT}")
            dur = QLabel(duration); dur.setStyleSheet(f"font-weight:700;color:{TEXT}")
            d = QLabel(desc); d.setObjectName("PageSubtitle"); d.setWordWrap(True)
            cl.addWidget(badge, 0, Qt.AlignmentFlag.AlignLeft); cl.addWidget(price_lbl); cl.addWidget(dur); cl.addWidget(d); cl.addStretch(1)
            offers.addWidget(card, 1)
        root.addLayout(offers)

        self.full_name = QLineEdit(); self.full_name.setPlaceholderText("Họ tên người mua")
        self.phone = QLineEdit(); self.phone.setPlaceholderText("Số điện thoại liên hệ")
        self.key = QLineEdit(); self.key.setPlaceholderText("Dán key Smile Media đã cấp")
        for label_text, field in (("Họ tên", self.full_name), ("Số điện thoại", self.phone), ("Key kích hoạt", self.key)):
            field_box = QVBoxLayout(); field_box.setSpacing(5); label = QLabel(label_text); label.setObjectName("FieldLabel"); field_box.addWidget(label); field_box.addWidget(field); root.addLayout(field_box)
        buttons = QHBoxLayout()
        self.trial_button = QPushButton("Bắt đầu dùng thử 7 ngày"); self.trial_button.setObjectName("Primary"); self.trial_button.clicked.connect(lambda: self._run("trial"))
        self.activate_button = QPushButton("Kích hoạt key"); self.activate_button.clicked.connect(lambda: self._run("activate"))
        buttons.addWidget(self.trial_button); buttons.addWidget(self.activate_button); root.addLayout(buttons)
        zalo = QLabel("Nếu bạn là khách hàng của Smile Media, hãy sao chép mã thiết bị và gửi qua Zalo cho admin để được cấp key.")
        zalo.setWordWrap(True); zalo.setStyleSheet(f"color:{TEXT};background:{SURFACE};border:1px solid {BORDER};border-radius:8px;padding:11px")
        root.addWidget(zalo)
        self.status = QLabel(""); self.status.setObjectName("LicenseStatus"); self.status.setWordWrap(True); root.addWidget(self.status)
        apply_studio_theme(self)
        for _b in self.findChildren(QLabel, "PlanBadge"):
            _b.setStyleSheet(f"background:{_b.property('planColor')};color:#24233E;font-weight:800;font-size:11px;border:2px solid #24233E;border-radius:4px;padding:2px 8px;")

    def _run(self, action: str) -> None:
        key, name, phone = self.key.text().strip(), self.full_name.text().strip(), self.phone.text().strip()
        if action == "activate" and (not key or not name or not phone):
            QMessageBox.warning(self, "Thiếu thông tin", "Nhập key, họ tên và số điện thoại."); return
        self.trial_button.setEnabled(False); self.activate_button.setEnabled(False); self.status.setText("Đang xác minh với máy chủ cấp phép…")
        self.worker = _LicenseWorker(self.client, action, key, name, phone)
        self.worker.completed.connect(self._done)
        self.worker.start()

    def _done(self, ok: bool, text: str) -> None:
        self.trial_button.setEnabled(True); self.activate_button.setEnabled(True)
        self.status.setText(text)
        self.status.setProperty("ok", bool(ok))
        if ok: self.accept()
