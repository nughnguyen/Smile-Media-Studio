from __future__ import annotations

import asyncio

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QMenu,
    QPlainTextEdit,
    QProgressBar,
    QSizePolicy,
    QPushButton,
    QToolButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from sqlmodel import select

from core.context import StudioContext
from core.database import Account, Proxy, ensure_utc, utc_now
from core.vpn_manager import KillSwitchError
from engine.importers import bulk_import_accounts_text
from ui_desktop.async_runner import AsyncioEngineRunner
from ui_desktop.icons import svg_icon, svg_pixmap
from ui_desktop.theme import make_badge
from ui_desktop.design_tokens import TEXT
from ui_desktop.widgets import StatMetricCard, ToggleSwitch, icon_btn

STATUS_BADGE_COLORS = {
    "ready": "green",
    "busy": "blue",
    "out_of_quota": "amber",
    "cooldown": "amber",
    "need_relogin": "red",
    "quarantined": "dark",
}

ACCOUNT_STATUS_VI = {
    "ready": "Sẵn sàng",
    "busy": "Đang tạo video",
    "out_of_quota": "Hết hạn mức",
    "cooldown": "Tạm nghỉ",
    "need_relogin": "Cần đăng nhập lại",
    "quarantined": "Tạm khóa bảo vệ",
}

NET_ROUTE_VI = {
    "any_vpn": "Mọi VPN",
    "hma_app": "HMA VPN",
    "hma_ovpn": "OpenVPN",
    "singbox": "VPS Sing-box",
    "proxy_only": "Proxy Riêng",
}


class BulkImportDialog(QDialog):
    def __init__(self, ctx: StudioContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Nhập Danh Sách Tài Khoản Hoặc Phiên Đăng Nhập")
        self.resize(680, 450)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)

        hint = QLabel(
            "Hỗ trợ dán trực tiếp mọi định dạng tài khoản:\n"
            "  1. Thẻ OTP không mật khẩu: 账号：email----验证码网址：https://xingxuanai.shop/a/...\n"
            "  2. Thẻ hòm thư: email----mật_khẩu (tự động đọc hòm thư lấy mã OTP 6 số)\n"
            "  3. Kèm Proxy riêng: email|mật_khẩu|socks5://user:pass@ip:cổng hoặc Cookie JSON"
        )
        hint.setObjectName("MutedText")
        layout.addWidget(hint)

        form = QFormLayout()
        self.cookie_email_edit = QLineEdit()
        self.cookie_email_edit.setPlaceholderText("Chỉ điền nếu dán mảng raw Cookie JSON...")
        form.addRow("Email cho Cookie JSON:", self.cookie_email_edit)
        layout.addLayout(form)

        self.text_area = QPlainTextEdit()
        self.text_area.setPlaceholderText(
            "tai_khoan_01@example.com----MatKhauHomThu01\n"
            "账号：tai_khoan_02@example.com----验证码网址：https://..."
        )
        layout.addWidget(self.text_area, 1)

        self.auto_login_after_chk = ToggleSwitch(
            "Tự động đăng nhập & lấy mã OTP ngầm cho toàn bộ tài khoản vừa nạp"
        )
        self.auto_login_after_chk.setChecked(self.ctx.config.muse.auto_login_on_startup)
        layout.addWidget(self.auto_login_after_chk)
        self.should_auto_login: bool = False

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = icon_btn("Đóng", "trash", variant="secondary", icon_color="#4B5565")
        cancel_btn.clicked.connect(self.reject)
        ok_btn = icon_btn("Nhập Vào Hệ Thống", "upload", variant="primary")
        ok_btn.clicked.connect(self._do_import)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(ok_btn)
        layout.addLayout(btn_row)

    def _do_import(self) -> None:
        raw = self.text_area.toPlainText().strip()
        if not raw:
            QMessageBox.warning(self, "Thiếu dữ liệu", "Vui lòng dán danh sách tài khoản hoặc Cookie JSON.")
            return
        try:
            stats = bulk_import_accounts_text(
                raw,
                config=self.ctx.config,
                db=self.ctx.db,
                crypto=self.ctx.crypto,
                default_email_for_cookies=self.cookie_email_edit.text().strip(),
            )
            self.ctx.scheduler.notify_new_work()
            self.should_auto_login = self.auto_login_after_chk.isChecked()
            if not self.should_auto_login:
                QMessageBox.information(
                    self,
                    "Nhập Dữ Liệu Hoàn Tất",
                    f"Đã thêm mới: {stats['created']}\n"
                    f"Đã cập nhật: {stats['updated']}\n"
                    f"Dòng lỗi bỏ qua: {stats['errors']}",
                )
            self.accept()
        except Exception as exc:
            QMessageBox.critical(self, "Lỗi Nhập Tài Khoản", str(exc))


class AddProxyDialog(QDialog):
    def __init__(self, ctx: StudioContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Thêm Proxy Singapore Riêng Cho Cụm Tài Khoản")
        self.resize(460, 290)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        form = QFormLayout()
        form.setSpacing(10)
        self.name_edit = QLineEdit("Máy-chủ-SG-01")
        self.proto_combo = QComboBox()
        self.proto_combo.addItems(["socks5h", "socks5", "http"])
        self.host_edit = QLineEdit()
        self.host_edit.setPlaceholderText("103.253.145.10")
        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(1080)
        self.user_edit = QLineEdit()
        self.pass_edit = QLineEdit()
        self.pass_edit.setEchoMode(QLineEdit.EchoMode.Password)

        form.addRow("Tên gợi nhớ:", self.name_edit)
        form.addRow("Giao thức:", self.proto_combo)
        form.addRow("Địa chỉ IP:", self.host_edit)
        form.addRow("Cổng kết nối:", self.port_spin)
        form.addRow("Tài khoản:", self.user_edit)
        form.addRow("Mật khẩu:", self.pass_edit)
        layout.addLayout(form)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        cancel_btn = QPushButton("Hủy")
        cancel_btn.setObjectName("BtnSecondary")
        cancel_btn.clicked.connect(self.reject)
        save_btn = icon_btn("Lưu Proxy SG", "check", variant="primary")
        save_btn.clicked.connect(self._save)
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)
        layout.addLayout(btn_row)

    def _save(self) -> None:
        host = self.host_edit.text().strip()
        if not host:
            QMessageBox.warning(self, "Thiếu Host", "Vui lòng nhập IP / Host của Proxy.")
            return
        with self.ctx.db.session() as sess:
            pr = Proxy(
                name=self.name_edit.text().strip() or f"SG-{host}",
                protocol=self.proto_combo.currentText(),
                host=host,
                port=int(self.port_spin.value()),
                username=self.user_edit.text().strip() or None,
                password_enc=(
                    self.ctx.crypto.encrypt(self.pass_edit.text())
                    if self.pass_edit.text()
                    else None
                ),
                country_code="SG",
                status="active",
            )
            sess.add(pr)
            sess.commit()
        self.accept()


class AccountsTab(QWidget):
    otp_captured_sig = Signal(str, str)
    batch_progress_sig = Signal(int, int, int, str)

    def __init__(
        self,
        ctx: StudioContext,
        runner: AsyncioEngineRunner,
        notify_cb,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.runner = runner
        self.notify = notify_cb
        self._last_signature: tuple = ()
        self._batch_running: bool = False
        self._batch_cancel_requested: bool = False
        self._active_login_acc_id: int = 0
        self._metric_columns = 0

        self.otp_captured_sig.connect(self._on_live_otp_captured)
        self.batch_progress_sig.connect(self._on_batch_progress_ui)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(12)

        # 1. Five Sleek Dark Telemetry KPI Cards
        kpi_row = QGridLayout()
        kpi_row.setHorizontalSpacing(10)
        kpi_row.setVerticalSpacing(0)
        self.card_total = StatMetricCard("Tổng tài khoản", "users", "#0649B8")
        self.card_ready = StatMetricCard("Sẵn sàng chạy", "check", "#15803D")
        self.card_busy = StatMetricCard("Đang tạo video", "play", "#60A5FA")
        self.card_fault = StatMetricCard("Hết hạn mức / lỗi", "alert", "#92400E")
        self.card_credits = StatMetricCard("Hạn mức tuần dàn", "sparkles", "#4F46E5")

        self.metric_cards = [self.card_total, self.card_ready, self.card_busy, self.card_fault, self.card_credits]
        self.metric_grid = kpi_row
        root.addLayout(kpi_row)
        self._arrange_metric_cards()

        # 1.5 Zero-Click Auto-Login Orchestrator Strip
        self.auto_strip = QFrame()
        self.auto_strip.setObjectName("Card")
        self.auto_strip.setMinimumWidth(0)
        self.auto_strip.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        asl = QHBoxLayout(self.auto_strip)
        asl.setContentsMargins(15, 10, 15, 10)
        asl.setSpacing(12)

        auto_ic = QLabel()
        auto_ic.setPixmap(svg_pixmap("sparkles", "#15803D", 18))
        asl.addWidget(auto_ic)

        auto_info_col = QVBoxLayout()
        auto_info_col.setSpacing(4)
        self.auto_status_lbl = QLabel("Đang kiểm tra trạng thái phiên đăng nhập toàn dàn...")
        self.auto_status_lbl.setStyleSheet(f"color: {TEXT}; font-size: 12.5px; font-weight: 700;")
        self.auto_pbar = QProgressBar()
        self.auto_pbar.setRange(0, 100)
        self.auto_pbar.setValue(0)
        self.auto_pbar.setVisible(False)
        auto_info_col.addWidget(self.auto_status_lbl)
        auto_info_col.addWidget(self.auto_pbar)
        asl.addLayout(auto_info_col, 1)

        self.headless_chk = ToggleSwitch("Chạy ngầm")
        self.headless_chk.setChecked(self.ctx.config.muse.auto_login_headless)
        self.headless_chk.toggled.connect(self._save_auto_login_prefs)

        self.startup_login_chk = ToggleSwitch("Tự đăng nhập khi mở app")
        self.startup_login_chk.setChecked(self.ctx.config.muse.auto_login_on_startup)
        self.startup_login_chk.toggled.connect(self._save_auto_login_prefs)

        self.auto_all_btn = icon_btn("Tự đăng nhập hết", "sparkles", variant="secondary", icon_color=TEXT)
        self.auto_all_btn.clicked.connect(self._on_auto_all_btn_clicked)

        asl.addWidget(self.headless_chk)
        asl.addWidget(self.startup_login_chk)
        asl.addWidget(self.auto_all_btn)
        root.addWidget(self.auto_strip)

        # 2. Main Fleet Card
        acc_card = QFrame()
        acc_card.setObjectName("Card")
        acc_card.setMinimumWidth(0)
        acc_card.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        acc_layout = QVBoxLayout(acc_card)
        acc_layout.setContentsMargins(16, 14, 16, 14)
        acc_layout.setSpacing(12)

        bar = QHBoxLayout()
        bar.setSpacing(8)
        title_col = QVBoxLayout()
        title_col.setSpacing(2)
        title = QLabel("Danh sách dàn tài khoản Muse")
        title.setObjectName("SectionTitle")
        sub = QLabel("Tự động xoay tài khoản khi chạm giới hạn 5h / tuần • Bắt buộc kết nối VPN ngoài Việt Nam")
        sub.setObjectName("MutedText")
        title_col.addWidget(title)
        title_col.addWidget(sub)
        bar.addLayout(title_col)
        bar.addStretch()

        imp_btn = icon_btn("Nhập tài khoản", "plus", variant="primary")
        imp_btn.clicked.connect(self._open_import)
        keep_btn = icon_btn("Nuôi Phiên Dàn", "shield", variant="success", icon_color="#24233E")
        keep_btn.setToolTip(
            "Gia hạn ngầm hatch_sess (+30 ngày), One-Tap (+90 ngày) và đánh thức máy ảo Muse không tốn hạn mức"
        )
        keep_btn.clicked.connect(self._keepalive_fleet_now)
        sync_btn = icon_btn("Đồng Bộ Hạn Mức 5h", "refresh", variant="teal", icon_color="#4B5565")
        sync_btn.setToolTip(
            "Đồng bộ trực tiếp hạn mức thực tế từ Muse.ai và mở khóa tài khoản đã hết chu kỳ giới hạn 5 giờ"
        )
        sync_btn.clicked.connect(self._sync_all_quotas)
        prx_btn = icon_btn("Thêm Proxy Riêng", "globe", variant="secondary", icon_color="#4B5565")
        prx_btn.clicked.connect(self._open_add_proxy)

        more_btn = QToolButton()
        more_btn.setText("Thêm")
        more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        more_menu = QMenu(more_btn)
        more_menu.addAction("Nuôi phiên dàn", self._keepalive_fleet_now)
        more_menu.addAction("Đồng bộ hạn mức", self._sync_all_quotas)
        more_menu.addAction("Thêm proxy riêng", self._open_add_proxy)
        more_btn.setMenu(more_menu)
        bar.addWidget(imp_btn)
        bar.addWidget(more_btn)
        acc_layout.addLayout(bar)

        self.table = QTableWidget(0, 7)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setHorizontalHeaderLabels(
            ["STT", "Tài khoản email", "Trạng thái", "Hạn mức (5h / tuần)", "Giờ hồi (5h / tuần)", "Tuyến VPN", "Thao tác"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        hdr = self.table.horizontalHeader()
        hdr.setMinimumSectionSize(42)
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(0, 44)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(2, 160)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(3, 196)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(6, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(6, 312)
        self.table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        # The quota bar tooltip retains reset and route details; avoid a page-wide horizontal scrollbar.
        self.table.setColumnHidden(4, True)
        self.table.setColumnHidden(5, True)
        acc_layout.addWidget(self.table, 1)
        root.addWidget(acc_card, 1)

        self.refresh_data(force=True)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._arrange_metric_cards()

    def _arrange_metric_cards(self) -> None:
        # Always one row of five compact cards; they shrink with the window.
        columns = 5
        if columns == self._metric_columns:
            return
        self._metric_columns = columns
        for index, card in enumerate(self.metric_cards):
            self.metric_grid.addWidget(card, index // columns, index % columns)
        for column in range(columns):
            self.metric_grid.setColumnStretch(column, 1)

    def _save_auto_login_prefs(self) -> None:
        self.ctx.config.muse.auto_login_headless = self.headless_chk.isChecked()
        self.ctx.config.muse.auto_login_on_startup = self.startup_login_chk.isChecked()
        self.ctx.config.save()

    def _open_import(self) -> None:
        dlg = BulkImportDialog(self.ctx, self)
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self.refresh_data(force=True)
            if dlg.should_auto_login:
                self.start_fleet_auto_login(silent_if_no_pending=True, silent_if_no_vpn=False)

    def _open_add_proxy(self) -> None:
        if AddProxyDialog(self.ctx, self).exec() == QDialog.DialogCode.Accepted:
            self.refresh_data(force=True)

    def _keepalive_fleet_now(self) -> None:
        self.notify("Đang chạy Nuôi Phiên (gia hạn One-Tap 90 ngày + phiên 30 ngày + giữ ấm VM) cho toàn dàn...")
        self.runner.submit(
            self.ctx.pool.keepalive_all_sessions(only_stale_hours=0.0),
            on_success=lambda st: (
                self.refresh_data(force=True),
                self.notify(
                    f"Nuôi phiên hoàn tất: Đã gia hạn sống {st['refreshed']}/{st['checked']} tài khoản (lỗi: {st['failed']})."
                ),
            ),
            on_error=lambda e: QMessageBox.warning(self, "Lỗi Nuôi Phiên", str(e)),
        )

    def _sync_all_quotas(self) -> None:
        self.notify("Đang đồng bộ hạn mức 5h & hạn mức tuần trực tiếp từ Muse.ai cho toàn dàn...")

        async def _recover_and_sync() -> list[Account]:
            await self.ctx.pool.recover_reset_accounts()
            return await self.ctx.pool.sync_all_quotas()

        self.runner.submit(
            _recover_and_sync(),
            on_success=lambda rows: (
                self.ctx.scheduler.notify_new_work(),
                self.notify(f"Đã đồng bộ hạn mức 5h / tuần chuẩn từ Muse.ai cho {len(rows)} tài khoản."),
                self.refresh_data(force=True),
            ),
            on_error=lambda e: QMessageBox.warning(self, "Lỗi Đồng Bộ Hạn Mức 5h", str(e)),
        )

    def _fetch_otp(self, acc_id: int, email: str) -> None:
        with self.ctx.db.session() as sess:
            acc = sess.get(Account, acc_id)
        if acc is None:
            return
        self.notify(f"Đang đăng nhập hòm thư lấy OTP cho {email}...")

        def _on_ok(msg) -> None:
            if msg and msg.otp_code:
                QApplication.clipboard().setText(msg.otp_code)
                self.notify(f"Đã copy OTP của {email}: {msg.otp_code}")
                QMessageBox.information(
                    self,
                    "Lấy Mã OTP Thành Công",
                    f"Tài khoản: {email}\n"
                    f"Mã OTP 6 số: {msg.otp_code} (Đã tự copy vào Clipboard!)\n"
                    f"Tiêu đề: {msg.subject}\n"
                    f"Thời gian: {msg.raw_received_at}",
                )
            else:
                QMessageBox.information(
                    self,
                    "Chưa Có Email OTP Mới",
                    f"Đăng nhập hòm thư {email} thành công nhưng chưa có thư chứa mã OTP.",
                )

        self.runner.submit(
            self.ctx.auth.peek_account_otp(acc),
            on_success=_on_ok,
            on_error=lambda e: QMessageBox.critical(self, "Lỗi Đọc Hòm Thư", str(e)),
        )

    def _show_browser_auth_error(self, email: str, err: BaseException) -> None:
        self.refresh_data(force=True)
        if isinstance(err, KillSwitchError):
            QMessageBox.warning(
                self,
                "Chặn Bảo Vệ — Bắt Buộc Bật VPN Ngoài Việt Nam",
                f"Tài khoản: {email}\n\nChi tiết: {err}\n\n"
                "Hãy bật phần mềm VPN bất kỳ kết nối sang Singapore, Mỹ, Nhật... (ngoài Việt Nam) rồi thử lại.",
            )
        else:
            QMessageBox.warning(
                self,
                "Thông Báo Đăng Nhập Trình Duyệt",
                f"Tài khoản: {email}\n\nChi tiết: {err}",
            )

    def _on_live_otp_captured(self, email: str, otp_code: str) -> None:
        QApplication.clipboard().setText(otp_code)
        msg = f"Đã bắt được mã OTP của {email}: {otp_code} (Đã tự điền & copy Clipboard)"
        self.notify(msg)
        if self._batch_running:
            self.auto_status_lbl.setText(msg)

    def _on_batch_progress_ui(self, done_cnt: int, total_cnt: int, active_id: int, status_msg: str) -> None:
        self._active_login_acc_id = active_id
        self.auto_pbar.setVisible(True)
        self.auto_pbar.setRange(0, max(1, total_cnt))
        self.auto_pbar.setValue(done_cnt)
        self.auto_pbar.setFormat(f"{done_cnt} / {total_cnt} tài khoản")
        self.auto_status_lbl.setText(status_msg)
        self.notify(status_msg)
        self.refresh_data(force=True)

    def _on_auto_all_btn_clicked(self) -> None:
        if self._batch_running:
            self._batch_cancel_requested = True
            self.auto_status_lbl.setText("Đang dừng sau khi hoàn tất tài khoản hiện tại...")
            self.auto_all_btn.setEnabled(False)
            return
        self.start_fleet_auto_login(silent_if_no_pending=False, silent_if_no_vpn=False)

    def start_fleet_auto_login(
        self,
        *,
        silent_if_no_pending: bool = False,
        silent_if_no_vpn: bool = False,
    ) -> None:
        if self._batch_running:
            return
        with self.ctx.db.session() as sess:
            pending = [
                a
                for a in sess.exec(select(Account).order_by(Account.id)).all()
                if (a.password_enc or a.otp_pickup_url)
                and (not a.cookies_enc or a.status in ("need_relogin", "quarantined"))
            ]
        if not pending:
            if not silent_if_no_pending:
                QMessageBox.information(
                    self,
                    "Toàn Dàn Đã Sẵn Sàng",
                    "Tất cả tài khoản trong dàn đều đã có Cookie Session hợp lệ!",
                )
            return

        self._batch_running = True
        self._batch_cancel_requested = False
        use_headless = self.headless_chk.isChecked()
        mode_txt = "chạy ngầm" if use_headless else "mở cửa sổ Chrome"

        self.auto_all_btn.setText("Dừng Đăng Nhập")
        self.auto_all_btn.setObjectName("BtnDanger")
        self.auto_all_btn.style().unpolish(self.auto_all_btn)
        self.auto_all_btn.style().polish(self.auto_all_btn)
        self.auto_pbar.setVisible(True)
        self.auto_pbar.setRange(0, len(pending))
        self.auto_pbar.setValue(0)
        self.auto_status_lbl.setText(
            f"Đang kiểm tra IP Singapore & tự động đăng nhập {len(pending)} tài khoản ({mode_txt})..."
        )

        async def _run_batch() -> tuple[int, int, list[str]]:
            # Verify Singapore VPN exit once upfront before iterating accounts
            await self.ctx.vpn.ensure_safe_exit(force_real=True)
            ok_cnt = 0
            errs: list[str] = []
            total = len(pending)
            for idx, acc in enumerate(pending, start=1):
                if self._batch_cancel_requested:
                    break
                aid = acc.id or 0
                self.batch_progress_sig.emit(
                    idx - 1,
                    total,
                    aid,
                    f"Đang tự đăng nhập ({idx}/{total}): {acc.email} — Đang gửi email & chờ mã OTP 6 số...",
                )
                try:
                    await self.ctx.auth.login_patchright(
                        acc,
                        headless=use_headless,
                        force_real_browser=True,
                        on_otp_code=lambda code, em=acc.email: self.otp_captured_sig.emit(em, code),
                    )
                    if acc.id is not None and not self.ctx.config.use_mock_muse:
                        try:
                            await self.ctx.pool.sync_account_quota(acc.id)
                        except Exception:
                            pass
                    ok_cnt += 1
                    self.batch_progress_sig.emit(
                        idx,
                        total,
                        0,
                        f"Hoàn tất ({idx}/{total}): {acc.email} -> Đã lưu phiên đăng nhập mã hóa!",
                    )
                except Exception as exc:
                    errs.append(f"{acc.email}: {exc}")
                    self.batch_progress_sig.emit(
                        idx,
                        total,
                        0,
                        f"Lỗi ({idx}/{total}) {acc.email}: {exc}",
                    )
                    if isinstance(exc, KillSwitchError):
                        break
                if idx < total and not self._batch_cancel_requested:
                    await asyncio.sleep(3.0)
            return ok_cnt, total, errs

        def _reset_btn_ui() -> None:
            self._batch_running = False
            self._batch_cancel_requested = False
            self._active_login_acc_id = 0
            self.auto_all_btn.setEnabled(True)
            self.auto_all_btn.setObjectName("BtnSuccess")
            self.auto_all_btn.style().unpolish(self.auto_all_btn)
            self.auto_all_btn.style().polish(self.auto_all_btn)
            self.auto_pbar.setVisible(False)
            self.refresh_data(force=True)

        def _on_batch_done(res: tuple[int, int, list[str]]) -> None:
            ok_cnt, total, errs = res
            _reset_btn_ui()
            self.ctx.scheduler.notify_new_work()
            summary_txt = f"Auto-Login hoàn tất: {ok_cnt}/{total} tài khoản đã lưu Cookie Session."
            self.notify(summary_txt)
            if errs and not silent_if_no_vpn:
                QMessageBox.warning(
                    self,
                    "Kết Quả Auto-Login Toàn Dàn",
                    summary_txt + "\n\nChi tiết lỗi:\n• " + "\n• ".join(errs[:6]),
                )

        def _on_batch_err(err: BaseException) -> None:
            _reset_btn_ui()
            if isinstance(err, KillSwitchError) and silent_if_no_vpn:
                self.auto_status_lbl.setText(
                    "Chờ bật VPN Singapore: Hệ thống sẽ tự động Login toàn dàn ngay khi có IP Singapore."
                )
                return
            self._show_browser_auth_error("Auto-Login Toàn Dàn", err)

        self.runner.submit(_run_batch(), on_success=_on_batch_done, on_error=_on_batch_err)

    def _auto_otp_login(self, acc_id: int, email: str) -> None:
        with self.ctx.db.session() as sess:
            acc = sess.get(Account, acc_id)
        if acc is None:
            return
        use_hl = self.headless_chk.isChecked()
        self._active_login_acc_id = acc_id
        self.refresh_data(force=True)
        self.notify(f"Đang Auto-Login {'ngầm' if use_hl else 'Chrome'} qua IP Singapore cho {email}...")
        async def _login_and_sync_auto():
            creds = await self.ctx.auth.login_patchright(
                acc,
                headless=use_hl,
                force_real_browser=True,
                on_otp_code=lambda code, em=email: self.otp_captured_sig.emit(em, code),
            )
            if not self.ctx.config.use_mock_muse:
                try:
                    await self.ctx.pool.sync_account_quota(acc_id)
                except Exception:
                    pass
            return creds

        self.runner.submit(
            _login_and_sync_auto(),
            on_success=lambda _c: (
                setattr(self, "_active_login_acc_id", 0),
                self.ctx.scheduler.notify_new_work(),
                self.notify(f"Auto OTP Login thành công & đã đồng bộ hạn mức thật: {email}"),
                self.refresh_data(force=True),
            ),
            on_error=lambda e, em=email: (
                setattr(self, "_active_login_acc_id", 0),
                self._show_browser_auth_error(em, e),
            ),
        )

    def _manual_assist(self, acc_id: int, email: str) -> None:
        with self.ctx.db.session() as sess:
            acc = sess.get(Account, acc_id)
        if acc is None:
            return
        self.notify(f"Đang xác thực IP Singapore & mở Google Chrome gỡ tay cho {email}...")

        async def _manual_and_sync():
            creds = await self.ctx.auth.login_manual_assist(
                acc,
                force_real_browser=True,
                on_otp_code=lambda code, em=email: self.otp_captured_sig.emit(em, code),
            )
            if not self.ctx.config.use_mock_muse:
                try:
                    await self.ctx.pool.sync_account_quota(acc_id)
                except Exception:
                    pass
            return creds

        self.runner.submit(
            _manual_and_sync(),
            on_success=lambda _c: (
                self.ctx.scheduler.notify_new_work(),
                self.notify(f"Đã lưu phiên & đồng bộ hạn mức thật cho {email}!"),
                self.refresh_data(force=True),
            ),
            on_error=lambda e, em=email: self._show_browser_auth_error(em, e),
        )

    def _sync_one(self, acc_id: int) -> None:
        self.notify(f"Đang đo hạn mức chuẩn trên Muse.ai cho tài khoản #{acc_id:02d}...")

        def _done_one(updated_acc: Account | None) -> None:
            self.ctx.scheduler.notify_new_work()
            self.refresh_data(force=True)
            if updated_acc is not None and updated_acc.weekly_used_pct is not None:
                rem = max(0, min(100, int(round(100.0 - float(updated_acc.weekly_used_pct)))))
                self.notify(
                    f"Đã cập nhật {updated_acc.email}: Còn {rem}% hạn mức tuần (Đã dùng {updated_acc.weekly_used_pct:g}%)."
                )

        self.runner.submit(
            self.ctx.pool.sync_account_quota(acc_id),
            on_success=_done_one,
            on_error=lambda e: QMessageBox.warning(self, "Lỗi Đồng Bộ Hạn Mức", str(e)),
        )

    def _test_account_ip(self, account_id: int, email: str) -> None:
        async def _probe():
            with self.ctx.db.session() as sess:
                acc = sess.get(Account, account_id)
            if acc is None:
                raise ValueError("Tài khoản không tồn tại")
            return await self.ctx.vpn.ensure_safe_exit(account=acc, force_real=True)

        self.notify(f"Đang kiểm tra IP Singapore riêng cho {email}...")
        self.runner.submit(
            _probe(),
            on_success=lambda res: QMessageBox.information(
                self,
                "Kết Quả Tuyến Mạng Tài Khoản",
                f"Tài khoản: {email}\n"
                f"IP thoát: {res.ip or 'Chế độ thử nghiệm'}\n"
                f"Quốc gia: {res.country_code or 'SG'}\n"
                f"Qua cổng: {res.via_proxy}",
            ),
            on_error=lambda e: QMessageBox.warning(self, "Lỗi Tuyến Mạng / Proxy", f"{email}:\n{e}"),
        )

    def _unquarantine(self, acc_id: int) -> None:
        with self.ctx.db.session() as sess:
            acc = sess.get(Account, acc_id)
            if acc is not None:
                acc.fail_count = 0
                acc.status = "ready" if self.ctx.pool.has_usable_quota(acc) else "out_of_quota"
                sess.add(acc)
                sess.commit()
        self.ctx.scheduler.notify_new_work()
        self.refresh_data(force=True)

    def _delete_acc(self, acc_id: int, email: str) -> None:
        if (
            QMessageBox.question(self, "Xác nhận xóa", f"Xóa tài khoản {email}?")
            == QMessageBox.StandardButton.Yes
        ):
            self.ctx.db.delete_account_cascade(acc_id)
            self.refresh_data(force=True)

    def refresh_data(self, force: bool = False) -> None:
        is_mock = self.ctx.config.use_mock_muse
        summary = self.ctx.pool.get_fleet_summary()
        self.card_total.set_value(str(summary.total_accounts))
        self.card_ready.set_value(str(summary.ready_accounts))
        self.card_busy.set_value(str(summary.busy_accounts))
        faults = summary.out_of_quota_accounts + summary.need_relogin_accounts + summary.quarantined_accounts
        self.card_fault.set_value(f"{summary.out_of_quota_accounts} / {faults}")
        if is_mock:
            self.card_credits.title_lbl.setText("Tổng điểm còn lại")
            self.card_credits.set_value(f"{summary.remaining_credits} ({summary.remaining_pct:.0f}%)")
        else:
            self.card_credits.title_lbl.setText("Hạn mức (5h / tuần)")
            if summary.measured_accounts > 0:
                self.card_credits.set_value(f"{summary.remaining_pct:.0f}% TB • 5h:{summary.videos_5h}")
            else:
                self.card_credits.set_value(f"Chưa đo • 5h:{summary.videos_5h}")

        h3_item = self.table.horizontalHeaderItem(3)
        h4_item = self.table.horizontalHeaderItem(4)
        if h3_item is not None:
            h3_item.setText("Điểm hạn mức" if is_mock else "Hạn mức (5h / tuần)")
        if h4_item is not None:
            h4_item.setText("Giờ Hồi Điểm" if is_mock else "Giờ Hồi (5h / Tuần)")

        with self.ctx.db.session() as sess:
            accounts = sess.exec(select(Account).order_by(Account.id)).all()
            proxies = {p.id: p for p in sess.exec(select(Proxy)).all() if p.id is not None}

        pending_cnt = sum(
            1
            for a in accounts
            if (a.password_enc or a.otp_pickup_url)
            and (not a.cookies_enc or a.status in ("need_relogin", "quarantined"))
        )
        if not self._batch_running:
            if not accounts:
                self.auto_status_lbl.setText("Chưa có tài khoản nào — Bấm 'Nhập Tài Khoản' để nạp danh sách.")
                self.auto_all_btn.setText("Tự Đăng Nhập Hết")
                self.auto_all_btn.setEnabled(False)
            elif pending_cnt > 0:
                self.auto_status_lbl.setText(
                    f"Còn {pending_cnt}/{len(accounts)} tài khoản chưa có phiên — Sẵn sàng tự đăng nhập & lấy OTP"
                )
                self.auto_all_btn.setText(f"Tự Đăng Nhập Hết ({pending_cnt} TK)")
                self.auto_all_btn.setEnabled(True)
            else:
                self.auto_status_lbl.setText(
                    f"Toàn bộ {len(accounts)}/{len(accounts)} tài khoản đã đăng nhập và sẵn sàng tạo video."
                )
                self.auto_all_btn.setText("Đã Đăng Nhập Đủ")
                self.auto_all_btn.setEnabled(False)

        sig = (
            is_mock,
            self._active_login_acc_id,
            tuple(
                (
                    a.id,
                    a.email,
                    a.status,
                    bool(a.cookies_enc),
                    a.credits_remaining,
                    a.credits_limit,
                    a.weekly_used_pct,
                    a.quota_plan,
                    a.extra_tokens_note,
                    a.quota_synced_at,
                    a.video_cooldown_until,
                    a.video_timestamps_json,
                    a.fail_count,
                    a.proxy_id,
                    a.quota_reset_at,
                )
                for a in accounts
            ),
        )
        if not force and sig == self._last_signature:
            return
        self._last_signature = sig

        for r_old in range(self.table.rowCount()):
            for c_old in (2, 3, 6):
                old_w = self.table.cellWidget(r_old, c_old)
                if old_w is not None:
                    old_w.hide()
                    old_w.setParent(None)
                    old_w.deleteLater()
        self.table.setRowCount(0)
        self.table.setRowCount(len(accounts))
        for row_idx, acc in enumerate(accounts):
            assert acc.id is not None
            self.table.setRowHeight(row_idx, 76)
            id_item = QTableWidgetItem(f"{acc.id:02d}")
            id_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row_idx, 0, id_item)

            em_item = QTableWidgetItem(acc.email)
            em_item.setToolTip(acc.email)
            self.table.setItem(row_idx, 1, em_item)

            st_wrap = QWidget()
            st_lay = QHBoxLayout(st_wrap)
            st_lay.setContentsMargins(6, 4, 6, 4)
            st_lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            if self._active_login_acc_id == acc.id:
                badge_txt, badge_col = "Đang lấy mã OTP…", "teal"
            elif acc.status == "ready" and not acc.cookies_enc:
                badge_txt, badge_col = "Chưa đăng nhập", "amber"
            elif acc.status == "ready" and acc.cookies_enc:
                badge_txt, badge_col = "Đã đăng nhập", "green"
            else:
                badge_txt = ACCOUNT_STATUS_VI.get(acc.status, acc.status.upper())
                badge_col = STATUS_BADGE_COLORS.get(acc.status, "slate")
            st_lay.addWidget(make_badge(badge_txt, badge_col))
            self.table.setCellWidget(row_idx, 2, st_wrap)

            pbar = QProgressBar()
            pb_wrap = QWidget()
            pb_lay = QVBoxLayout(pb_wrap)
            pb_lay.setContentsMargins(8, 6, 8, 6)
            pb_lay.setSpacing(3)
            if is_mock:
                limit = max(1, acc.credits_limit, acc.credits_remaining)
                pbar.setRange(0, limit)
                pbar.setValue(max(0, acc.credits_remaining))
                pbar.setFormat(f"{acc.credits_remaining} / {limit} điểm")
                reset_dt = ensure_utc(acc.quota_reset_at)
                reset_str = reset_dt.strftime("%m-%d %H:%M") if reset_dt else "—"
                rst_item = QTableWidgetItem(reset_str)
            else:
                now_utc = utc_now()
                v5_cnt = len(self.ctx.pool.prune_5h_timestamps(acc))
                v24_cnt = len(self.ctx.pool.prune_video_timestamps(acc))
                slot_5h_dt = self.ctx.pool.next_5h_slot_reset_at(acc)
                cool_dt = ensure_utc(acc.video_cooldown_until)
                reset_dt = ensure_utc(acc.quota_reset_at)
                is_cooling_5h = cool_dt is not None and cool_dt > now_utc

                pbar.setRange(0, 100)
                if acc.weekly_used_pct is not None:
                    used_f = max(0.0, min(100.0, float(acc.weekly_used_pct)))
                    rem_pct = max(0, min(100, int(round(100.0 - used_f))))
                    used_disp = f"{int(used_f)}" if used_f.is_integer() else f"{used_f:.1f}"
                    pbar.setValue(rem_pct)
                    if is_cooling_5h:
                        pbar.setFormat(f"Nghỉ 5h • Tuần {rem_pct}%")
                    elif v5_cnt > 0:
                        pbar.setFormat(f"Còn {rem_pct}% • 5h:{v5_cnt} lượt")
                    else:
                        pbar.setFormat(f"Còn {rem_pct}% (Dùng {used_disp}%)")
                    synced_dt = ensure_utc(acc.quota_synced_at)
                    synced_str = synced_dt.astimezone().strftime("%d/%m %H:%M:%S") if synced_dt else "Vừa đồng bộ"
                    slot_5h_str = (
                        slot_5h_dt.astimezone().strftime("%H:%M:%S") if slot_5h_dt is not None else "Sẵn sàng (0 lượt)"
                    )
                    q_tip = (
                        f"Số liệu thật đồng bộ trực tiếp từ Muse.ai:\n"
                        f"• Gói tài khoản: {acc.quota_plan or 'Free plan'}\n"
                        f"• Chu kỳ Limit 5h: {v5_cnt} video / 5 giờ qua (Mở lượt tiếp lúc: {slot_5h_str})\n"
                        f"• Lượt 24 giờ qua: {v24_cnt} video\n"
                        f"• Hạn mức tuần: Còn {rem_pct}% (Đã dùng {used_disp}%)\n"
                        f"• Token phụ (Top-up): {acc.extra_tokens_note or 'Không rõ'}\n"
                        f"• Cập nhật lúc: {synced_str}"
                    )
                else:
                    pbar.setValue(0)
                    pbar.setFormat("Chưa đo")
                    q_tip = (
                        "Chưa đồng bộ hạn mức 5h / tuần từ Muse.ai.\n"
                        "Bấm 'Đồng Bộ Hạn Mức 5h' hoặc nút ↻ ở cuối dòng để lấy số chuẩn."
                    )
                pbar.setToolTip(q_tip)
                pb_wrap.setToolTip(q_tip)

                if is_cooling_5h and cool_dt is not None:
                    local_cool = cool_dt.astimezone()
                    rem_sec = max(0, int((cool_dt - now_utc).total_seconds()))
                    rem_h, rem_m = divmod(rem_sec // 60, 60)
                    cd_tag = f"{rem_h}h{rem_m:02d}p" if rem_h > 0 else f"{rem_m}p"
                    reset_str = f"5h: {local_cool.strftime('%H:%M')} ({cd_tag})"
                    reset_tip = (
                        f"Tài khoản đang chờ hồi chu kỳ Limit 5h tới: {local_cool.strftime('%d/%m/%Y %H:%M:%S')}\n"
                        f"Thời gian còn lại: {rem_h} giờ {rem_m} phút\n"
                        f"Lý do: {acc.video_cooldown_reason or 'Chạm giới hạn chu kỳ 5h tạm thời'}"
                    )
                elif slot_5h_dt is not None and slot_5h_dt > now_utc:
                    local_5h = slot_5h_dt.astimezone()
                    wk_part = f" • {reset_dt.astimezone().strftime('%d/%m')}" if reset_dt else ""
                    reset_str = f"5h:{local_5h.strftime('%H:%M')}{wk_part}"
                    reset_tip = (
                        f"Chu kỳ Limit 5h hồi về 0 lượt lúc: {local_5h.strftime('%d/%m/%Y %H:%M:%S')}\n"
                        + (
                            f"Hạn mức tuần hồi 100% lúc: {reset_dt.astimezone().strftime('%d/%m/%Y %H:%M:%S')}"
                            if reset_dt
                            else ""
                        )
                    )
                elif reset_dt is not None:
                    local_rst = reset_dt.astimezone()
                    reset_str = local_rst.strftime("%d/%m %H:%M")
                    reset_tip = (
                        f"Thời điểm hồi 100% hạn mức tuần trên Muse.ai:\n"
                        f"• Giờ máy tính: {local_rst.strftime('%d/%m/%Y %H:%M:%S')}\n"
                        f"• Giờ quốc tế: {reset_dt.strftime('%Y-%m-%d %H:%M:%S UTC')}"
                    )
                else:
                    reset_str = "—"
                    reset_tip = "Chưa có mốc thời gian hồi hạn mức"
                rst_item = QTableWidgetItem(reset_str)
                rst_item.setToolTip(reset_tip)

            pbar.setFixedHeight(22)
            pb_lay.addWidget(pbar)
            self.table.setCellWidget(row_idx, 3, pb_wrap)
            self.table.setItem(row_idx, 4, rst_item)

            pr = proxies.get(acc.proxy_id) if acc.proxy_id else None
            exit_cc = (
                self.ctx.vpn.last_exit_result.country_code.upper()
                if (self.ctx.vpn.last_exit_result and self.ctx.vpn.last_exit_result.ok)
                else ""
            )
            route_base = NET_ROUTE_VI.get(self.ctx.vpn.provider, self.ctx.vpn.provider.upper())
            route_lbl = f"{route_base} ({exit_cc})" if (exit_cc and exit_cc != "VN") else route_base
            net_str = f"{pr.name}" if pr else route_lbl
            v5_badge = len(self.ctx.pool.prune_5h_timestamps(acc))
            exp_raw = getattr(acc, "cookies_exp_json", "{}") or "{}"
            if "__Host-hatch_one_tap" in exp_raw:
                has_onetap = True
            elif exp_raw != "{}" or not acc.cookies_enc:
                has_onetap = False
            else:
                has_onetap = bool(self.ctx.auth.load_session_cookies(acc).get("__Host-hatch_one_tap"))
            ot_tag = " • 1-Tap" if has_onetap else ""
            net_str += f" • 5h:{v5_badge}{ot_tag}"
            if acc.fail_count:
                net_str += f" ({acc.fail_count} lỗi)"
            net_item = QTableWidgetItem(net_str)
            tip_extra = f"\nLý do chờ: {acc.video_cooldown_reason}" if getattr(acc, "video_cooldown_reason", None) else ""
            net_item.setToolTip(f"Tuyến mạng: {net_str}{tip_extra}")
            self.table.setItem(row_idx, 5, net_item)
            details = QLabel(f"{reset_str} · {net_str}")
            details.setObjectName("MutedText")
            details.setStyleSheet("font-size: 10px;")
            details.setWordWrap(False)
            details.setMinimumWidth(0)
            details.setToolTip(net_item.toolTip())
            pb_lay.addWidget(details)
            pb_wrap.setToolTip("\n".join(part for part in (pb_wrap.toolTip(), rst_item.toolTip(), net_item.toolTip()) if part))

            act_wrap = QWidget()
            act_lay = QHBoxLayout(act_wrap)
            act_lay.setContentsMargins(6, 6, 6, 6)
            act_lay.setSpacing(6)

            btn_ip = QPushButton()
            btn_ip.setObjectName("BtnTeal")
            btn_ip.setIcon(svg_icon("shield", "#4B5565", 13))
            btn_ip.setIconSize(QSize(13, 13))
            btn_ip.setFixedWidth(28)
            btn_ip.setToolTip("Kiểm tra IP thoát VPN ngoài Việt Nam của tài khoản / Proxy này")
            btn_ip.clicked.connect(lambda _c=False, aid=acc.id, em=acc.email: self._test_account_ip(aid, em))

            btn_otp = icon_btn("Lấy OTP", "mail", variant="secondary", icon_color=TEXT)
            btn_otp.setToolTip("Đọc mã OTP 6 số mới nhất từ hòm thư và sao chép vào bộ nhớ tạm")
            btn_otp.clicked.connect(lambda _c=False, aid=acc.id, em=acc.email: self._fetch_otp(aid, em))

            btn_auto = icon_btn("Tự ĐN", "sparkles", variant="primary")
            btn_auto.setToolTip("Tự động đăng nhập và điền mã OTP 6 số qua VPN ngoài Việt Nam")
            btn_auto.clicked.connect(lambda _c=False, aid=acc.id, em=acc.email: self._auto_otp_login(aid, em))

            btn_man = icon_btn("Mở Tay", "external", variant="warning", icon_color="#92400E")
            btn_man.setToolTip("Mở cửa sổ Chrome gắn VPN ngoài Việt Nam để thao tác thủ công")
            btn_man.clicked.connect(lambda _c=False, aid=acc.id, em=acc.email: self._manual_assist(aid, em))

            btn_sync = QPushButton()
            btn_sync.setObjectName("BtnSecondary")
            btn_sync.setIcon(svg_icon("refresh", "#4B5565", 14))
            btn_sync.setIconSize(QSize(14, 14))
            btn_sync.setFixedWidth(28)
            btn_sync.setToolTip("Đồng bộ hạn mức 5h / tuần thực tế từ Muse.ai")
            btn_sync.clicked.connect(lambda _c=False, aid=acc.id: self._sync_one(aid))

            if acc.status in ("quarantined", "need_relogin"):
                btn_heal = QPushButton("Mở")
                btn_heal.setObjectName("BtnSuccess")
                btn_heal.clicked.connect(lambda _c=False, aid=acc.id: self._unquarantine(aid))

            btn_del = QPushButton()
            btn_del.setObjectName("BtnDanger")
            btn_del.setIcon(svg_icon("trash", "#FB7185", 14))
            btn_del.setIconSize(QSize(14, 14))
            btn_del.setFixedWidth(28)
            btn_del.setToolTip("Xóa tài khoản")
            btn_del.clicked.connect(lambda _c=False, aid=acc.id, em=acc.email: self._delete_acc(aid, em))
            for extra_button in (btn_ip, btn_man, btn_sync, btn_del, btn_heal if acc.status in ("quarantined", "need_relogin") else None):
                if extra_button is not None:
                    extra_button.setParent(act_wrap)
                    extra_button.hide()

            more_menu = QMenu(act_wrap)
            more_menu.addAction("Kiểm tra IP", btn_ip.click)
            more_menu.addAction("Mở thao tác tay", btn_man.click)
            more_menu.addAction("Đồng bộ hạn mức", btn_sync.click)
            if acc.status in ("quarantined", "need_relogin"):
                more_menu.addAction("Mở khóa tài khoản", btn_heal.click)
            more_menu.addAction("Xóa tài khoản", btn_del.click)
            more_btn = QToolButton(act_wrap)
            more_btn.setText("Thêm")
            more_btn.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            more_btn.setMenu(more_menu)
            for row_btn in (btn_otp, btn_auto, more_btn):
                row_btn.setFixedHeight(34)
                row_btn.setMinimumWidth(0)
            act_lay.addWidget(btn_otp, 1)
            act_lay.addWidget(btn_auto, 1)
            act_lay.addWidget(more_btn, 1)

            self.table.setCellWidget(row_idx, 6, act_wrap)
