from __future__ import annotations

import asyncio
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, Signal
from PySide6.QtGui import QCloseEvent, QIcon, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QMainWindow,
    QMessageBox,
    QMenu, QPushButton, QSystemTrayIcon,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from core.context import StudioContext
from core.updater import ReleaseUpdater
from ui_desktop.accounts_tab import AccountsTab
from ui_desktop.async_runner import AsyncioEngineRunner
from ui_desktop.characters_tab import CharactersTab
from ui_desktop.gallery_tab import GalleryTab
from ui_desktop.hardware_dialog import HardwareReadinessDialog
from ui_desktop.icons import svg_icon, svg_pixmap
from ui_desktop.settings_tab import SettingsTab
from ui_desktop.schedule_tab import ScheduleTab
from ui_desktop.muse_profiles import MuseProfilesDialog
from ui_desktop.studio_tab import StudioTab
from ui_desktop.theme import studio_stylesheet, make_badge, style_badge
from ui_desktop.theme import apply_studio_theme
from ui_desktop.widgets import SidebarNavButton, icon_btn
from ui_desktop.design_tokens import ACCENT, ACCENT_TEXT, BORDER, INPUT, MUTED, SURFACE, TEXT


class _SidebarStackAdapter(QStackedWidget):
    """QStackedWidget with tab-compatible helpers (count, setCurrentIndex) for clean navigation."""

    tab_switched = Signal(int)

    def __init__(self, nav_buttons: list[SidebarNavButton], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._nav_buttons = nav_buttons
        self.currentChanged.connect(self._sync_nav)

    def sizeHint(self):  # noqa: N802 - Qt override
        # Only the visible page should drive the workspace width; otherwise
        # the widest page (studio) stretches every other page offscreen.
        current = self.currentWidget()
        return current.sizeHint() if current is not None else super().sizeHint()

    def minimumSizeHint(self):  # noqa: N802 - Qt override
        current = self.currentWidget()
        return current.minimumSizeHint() if current is not None else super().minimumSizeHint()

    def _sync_nav(self, idx: int) -> None:
        for i, btn in enumerate(self._nav_buttons):
            btn.blockSignals(True)
            btn.setChecked(i == idx)
            btn._update_visual(i == idx)
            btn.blockSignals(False)
        self.tab_switched.emit(idx)


PAGE_META = [
    ("users", "Tài khoản", "Dàn tài khoản & Limit 5h", "Quản lý dàn tài khoản"),
    ("layers", "Kho nguyên liệu", "@Nhân vật • #Sản phẩm", "Kho nguyên liệu"),
    ("sparkles", "Tạo video AI", "Văn bản • Hình ảnh • AI", "Xưởng tạo video AI"),
    ("film", "Dựng & xuất", "Ghép phim, CapCut & 4K", "Phòng dựng & xuất video"),
    ("sliders", "Cài đặt & VPN", "Bắt buộc VPN ngoài VN", "Cài đặt & mạng VPN"),
]

PAGE_SUBTITLES = [
    "Theo dõi hạn mức và trạng thái đăng nhập của từng tài khoản.",
    "Nhân vật, sản phẩm và bối cảnh dùng chung cho mọi cảnh quay.",
    "Nhập câu lệnh hoặc ảnh, xếp hàng đợi và để app tạo video song song.",
    "Ghép cảnh, chèn phụ đề và xuất bản hoàn chỉnh.",
    "Kết nối VPN ngoài Việt Nam và cấu hình hệ thống.",
]

PROVIDER_SHORT_VI = {
    "any_vpn": "Mọi VPN",
    "hma_app": "HMA VPN",
    "hma_ovpn": "OpenVPN",
    "singbox": "VPS riêng",
    "proxy_only": "Proxy riêng",
}

SCHED_STATE_VI = {
    "running": ("Hàng đợi: Đang chạy", "green"),
    "paused": ("Hàng đợi: Tạm dừng", "amber"),
    "paused_waiting_quota": ("Hàng đợi: Chờ hồi hạn mức", "amber"),
    "stopped": ("Hàng đợi: Đang dừng", "slate"),
}


class MainWindow(QMainWindow):
    """Smile Media Studio commercial desktop window (PySide6 / Qt6) with Mandatory Non-VN VPN Lock Gate."""

    kill_switch_changed_sig = Signal(bool, str)

    def __init__(
        self,
        ctx: StudioContext,
        runner: AsyncioEngineRunner,
        *,
        enable_startup_hw_popup: bool = True,
    ) -> None:
        super().__init__()
        self.ctx = ctx
        self.runner = runner
        self._vpn_gate_probe_inflight: bool = False
        self._vpn_gate_recheck_queued: bool = False
        self._startup_post_unlock_done: bool = False
        self._enable_startup_hw_popup: bool = enable_startup_hw_popup

        # Empty title: keep the native window frame and its
        # minimize/maximize/close buttons, just no "Smile Media Studio" text.
        self.setWindowTitle("")
        self.resize(1360, 765)  # 16:9
        self.setMinimumSize(960, 540)  # 16:9
        self._enforcing_16_9 = False
        self.setStyleSheet(studio_stylesheet())

        self._root_gate_stack = QStackedWidget()
        self.main_tabs = QStackedWidget()
        self.main_tabs.setObjectName("SmileMainTabs")
        self.main_tabs.addWidget(self._root_gate_stack)
        self.app_shell = QWidget()
        self.app_layout = QHBoxLayout(self.app_shell)
        self.app_layout.setContentsMargins(0, 0, 0, 0)
        self.app_layout.setSpacing(0)
        self.setCentralWidget(self.app_shell)

        # Page 0: Full-Window Mandatory Non-VN VPN Security Lock Screen
        self.vpn_gate_page = self._build_vpn_lock_gate_page()
        self._root_gate_stack.addWidget(self.vpn_gate_page)

        # Page 1: Full Studio Workspace
        central = QWidget()
        self._root_gate_stack.addWidget(central)
        shell = QHBoxLayout(central)
        shell.setContentsMargins(0, 0, 0, 0)
        shell.setSpacing(0)

        # ==============================================================
        # 1. Left Vertical Navigation Sidebar Rail (CapCut / Runway Style)
        # ==============================================================
        sidebar = QFrame()
        sidebar.setObjectName("SidebarRail")
        self._sidebar = sidebar
        sidebar.setFixedWidth(248)
        sb_lay = QVBoxLayout(sidebar)
        sb_lay.setContentsMargins(14, 16, 14, 14)
        sb_lay.setSpacing(8)

        # Brand Logo Block
        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        logo_box = QLabel()
        logo_box.setFixedSize(42, 42)
        logo_box.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        logo_box.setWordWrap(False)
        logo_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        logo_box.setObjectName("BrandLogo")
        try:
            import base64 as _b64
            from assets.logo_data import LOGO_PNG_B64
            _pix = QPixmap()
            _pix.loadFromData(_b64.b64decode(LOGO_PNG_B64), "PNG")
            logo_box.setPixmap(_pix.scaled(
                42, 42, Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation))
            self.setWindowIcon(QIcon(_pix))
        except Exception:
            logo_box.setPixmap(svg_pixmap("logo", ACCENT_TEXT, 24))
        brand_txt = QVBoxLayout()
        brand_txt.setSpacing(1)
        b_name = QLabel("Smile Media Studio")
        b_name.setObjectName("BrandName")
        b_ver = QLabel("Bản thương mại")
        b_ver.setObjectName("BrandSub")
        brand_txt.addWidget(b_name)
        brand_txt.addWidget(b_ver)
        brand_row.addWidget(logo_box, 0, Qt.AlignmentFlag.AlignVCenter)
        brand_row.addLayout(brand_txt, 1)
        sb_lay.addLayout(brand_row)
        sb_lay.addSpacing(10)

        nav_sect = QLabel("CHỨC NĂNG")
        nav_sect.setObjectName("NavSection")
        sb_lay.addWidget(nav_sect)

        self._nav_buttons: list[SidebarNavButton] = []
        self._btn_group = QButtonGroup(self)
        self._btn_group.setExclusive(True)

        for idx, (ic_name, title, sub, _hdr) in enumerate(PAGE_META):
            if idx == 4:
                self.schedule_nav_btn = SidebarNavButton("calendar", "Lên lịch đăng", "Đăng lên Fanpage")
                self._btn_group.addButton(self.schedule_nav_btn, 5)
                sb_lay.addWidget(self.schedule_nav_btn)
            nbtn = SidebarNavButton(ic_name, title, sub)
            self._btn_group.addButton(nbtn, idx)
            self._nav_buttons.append(nbtn)
            sb_lay.addWidget(nbtn)

        sb_lay.addSpacing(6)
        self.sidebar_skills_btn = icon_btn("Kho tuyệt kỹ video AI", "wand", variant="secondary")
        self.sidebar_skills_btn.setMinimumHeight(40)
        self.sidebar_skills_btn.setToolTip(
            "Mở Kho Tuyệt Kỹ Video AI tổng hợp từ GitHub & diễn đàn (16+ Skill, 16 Đạo Diễn, Bác Sĩ Prompt, Mổ Xẻ Video Viral, FPV)"
        )
        self.sidebar_skills_btn.clicked.connect(self._open_skills_hub_from_sidebar)
        sb_lay.addWidget(self.sidebar_skills_btn)


        sb_lay.addStretch(1)

        # Sidebar Bottom Hardware & GPU Card
        hw_card = QFrame()
        hw_card.setObjectName("SubCard")
        hw_lay = QVBoxLayout(hw_card)
        hw_lay.setContentsMargins(11, 10, 11, 10)
        hw_lay.setSpacing(6)

        hw_hdr = QHBoxLayout()
        hw_ic = QLabel()
        hw_ic.setPixmap(svg_pixmap("cpu", ACCENT, 15))
        hw_title = QLabel("PHẦN CỨNG MÁY")
        hw_title.setObjectName("HardwareTitle")
        hw_hdr.addWidget(hw_ic)
        hw_hdr.addWidget(hw_title)
        hw_hdr.addStretch()
        hw_lay.addLayout(hw_hdr)

        self.sb_gpu_lbl = QLabel("Đang kiểm tra GPU...")
        self.sb_gpu_lbl.setWordWrap(True)
        self.sb_gpu_lbl.setObjectName("HardwareValue")
        hw_lay.addWidget(self.sb_gpu_lbl)

        self.hw_btn = QPushButton("Xem chi tiết")
        self.hw_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hw_btn.clicked.connect(self._open_hardware_dialog)
        hw_lay.addWidget(self.hw_btn)
        sb_lay.addWidget(hw_card)

        self.app_layout.addWidget(sidebar)
        self.app_layout.addWidget(self.main_tabs, 1)

        # ==============================================================
        # 2. Right Workspace Area (Top Telemetry Bar + Warning Strip + Stacked Pages)
        # ==============================================================
        right_area = QFrame()
        right_area.setObjectName("WorkspacePage")
        right_lay = QVBoxLayout(right_area)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        # Top Telemetry Header
        header = QFrame()
        header.setObjectName("TopHeader")
        self._header = header
        header_layout = QVBoxLayout(header)
        header_layout.setContentsMargins(18, 12, 18, 10)
        header_layout.setSpacing(8)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_col = QVBoxLayout()
        title_col.setSpacing(1)
        self.page_heading_lbl = QLabel(PAGE_META[0][3])
        self.page_heading_lbl.setObjectName("PageTitle")
        self.page_subtitle_lbl = QLabel(PAGE_SUBTITLES[0])
        self.page_subtitle_lbl.setObjectName("PageSubtitle")
        self.page_subtitle_lbl.setWordWrap(True)
        self.page_heading_lbl.setMinimumWidth(0)
        self.page_subtitle_lbl.setMinimumWidth(0)
        title_col.addWidget(self.page_heading_lbl)
        title_col.addWidget(self.page_subtitle_lbl)
        title_row.addLayout(title_col, 1)

        check_ip_btn = icon_btn("Kiểm tra VPN", "shield", variant="secondary", icon_color=TEXT)
        check_ip_btn.setMinimumHeight(40)
        check_ip_btn.setToolTip("Xác thực lại kết nối VPN ngoài Việt Nam")
        check_ip_btn.clicked.connect(self._verify_ip_now)

        self.sched_btn = icon_btn("Chạy hàng đợi", "play", variant="primary", icon_color="#24233E")
        self.sched_btn.setMinimumHeight(40)
        self.sched_btn.setToolTip("Chạy hoặc tạm dừng hàng đợi tạo video")
        self.sched_btn.clicked.connect(self._toggle_scheduler)
        title_row.addWidget(check_ip_btn, 0, Qt.AlignmentFlag.AlignTop)
        title_row.addWidget(self.sched_btn, 0, Qt.AlignmentFlag.AlignTop)
        header_layout.addLayout(title_row)

        self.mock_badge = make_badge("Thử nghiệm", "purple")
        prov_vi = PROVIDER_SHORT_VI.get(self.ctx.vpn.provider, self.ctx.vpn.provider)
        self.net_badge = make_badge(f"Mạng: {prov_vi}", "slate")
        self.ip_badge = make_badge("VPN: Đang kiểm tra...", "teal")
        self.ks_badge = make_badge("Cầu dao: An toàn", "green")
        self.quota_badge = make_badge("Điểm: 0/0", "indigo")
        self.sched_badge = make_badge("Hàng đợi: Đang dừng", "slate")
        badge_row = QHBoxLayout()
        badge_row.setSpacing(6)
        for badge in (
            self.mock_badge, self.net_badge, self.ip_badge,
            self.ks_badge, self.quota_badge, self.sched_badge,
        ):
            badge_row.addWidget(badge)
        badge_row.addStretch(1)
        header_layout.addLayout(badge_row)
        right_lay.addWidget(header)

        # Persistent Upfront Warning Strip (Shown automatically on weak PCs)
        self.hw_warn_strip = QFrame()
        self.hw_warn_strip.setObjectName("HardwareNotice")
        wsl = QHBoxLayout(self.hw_warn_strip)
        wsl.setContentsMargins(18, 8, 18, 8)
        warn_ic = QLabel()
        warn_ic.setPixmap(svg_pixmap("alert", ACCENT, 16))
        self.hw_warn_lbl = QLabel("")
        self.hw_warn_lbl.setObjectName("HardwareValue")
        self.hw_warn_lbl.setWordWrap(True)
        btn_detail = icon_btn("Xem chi tiết", "cpu", variant="secondary", icon_color=TEXT)
        btn_detail.clicked.connect(self._open_hardware_dialog)
        wsl.addWidget(warn_ic)
        wsl.addWidget(self.hw_warn_lbl, 1)
        wsl.addWidget(btn_detail)
        self.hw_warn_strip.setVisible(False)
        right_lay.addWidget(self.hw_warn_strip)

        # Stacked Pages Container
        self.tabs = _SidebarStackAdapter(self._nav_buttons)
        self.accounts_tab = AccountsTab(self.ctx, self.runner, self.show_status)
        self.gallery_tab = GalleryTab(
            self.ctx,
            self.runner,
            self.show_status,
            on_output_dir_changed=self._sync_output_dir_views,
        )
        self.studio_tab = StudioTab(
            self.ctx,
            self.runner,
            self.show_status,
            on_open_gallery_project=self._open_project_in_gallery,
            on_output_dir_changed=self._sync_output_dir_views,
        )
        self.characters_tab = CharactersTab(
            self.ctx,
            self.runner,
            self.show_status,
            on_characters_changed=self.studio_tab.reload_characters,
        )
        self.settings_tab = SettingsTab(
            self.ctx,
            self.runner,
            self.show_status,
            on_hardware_refresh=self._on_settings_saved,
            on_theme_change=self._set_theme,
            on_check_update=lambda: self._check_for_update(allow_configure=True),
        )

        self.tabs.addWidget(self.accounts_tab)
        self.tabs.addWidget(self.characters_tab)
        self.tabs.addWidget(self.studio_tab)
        self.tabs.addWidget(self.gallery_tab)
        self.tabs.addWidget(self.settings_tab)

        self._btn_group.idClicked.connect(self._on_sidebar_navigation)
        self.tabs.tab_switched.connect(self._on_tab_changed)
        self._nav_buttons[0].setChecked(True)

        page_pad = QWidget()
        pp_lay = QVBoxLayout(page_pad)
        pp_lay.setContentsMargins(18, 6, 18, 14)
        pp_lay.addWidget(self.tabs, 1)
        ai_scroll = QScrollArea()
        ai_scroll.setWidgetResizable(True)
        ai_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        ai_scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        ai_scroll.setWidget(page_pad)
        right_lay.addWidget(ai_scroll, 1)

        shell.addWidget(right_area, 1)

        # Status Bar
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.schedule_tab = ScheduleTab(self.ctx, self.runner, self.show_status)
        self.main_tabs.addWidget(self.schedule_tab)
        # Settings & VPN stays reachable without VPN: when locked it is
        # reparented into this holder (main_tabs index 2).
        self._settings_holder = QScrollArea()
        self._settings_holder.setWidgetResizable(True)
        self._settings_holder.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._settings_holder.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.main_tabs.addWidget(self._settings_holder)
        self.muse_profiles_button = QPushButton("＋  Tài khoản Muse")
        self.muse_profiles_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.muse_profiles_button.setObjectName("BtnSecondary")
        self.muse_profiles_button.clicked.connect(self._open_muse_profiles)
        sb_lay.addWidget(self.muse_profiles_button)
        self.main_tabs.setCurrentIndex(0 if self._has_valid_vpn_exit() else 1)
        self.schedule_nav_btn.setChecked(self.main_tabs.currentIndex() == 1)
        self.updater = ReleaseUpdater(self.ctx.config.storage_path / "smile_update.json")
        self.menuBar().setVisible(False)
        # Auto-check for updates on every launch; silent unless a new version exists.
        QTimer.singleShot(3000, lambda: self._check_for_update(allow_configure=False, silent=True))
        self.show_status("Smile Media Studio đã sẵn sàng hoạt động.")
        self._setup_tray()
        # Auto-start on login by default so schedules keep posting;
        # user can turn it off in Settings (marker file remembers opt-out).
        try:
            from core import autostart as _autostart
            _marker = self.ctx.config.storage_path / "autostart_opt_out"
            if not _marker.exists() and not _autostart.is_enabled():
                _autostart.set_enabled(True)
        except Exception:
            pass

        # Periodic Refresh Timer
        self._timer = QTimer(self)
        self._timer.timeout.connect(self._tick_refresh)
        self._timer.start(1800)

        self.refresh_hardware_banner()
        self.refresh_header()
        apply_studio_theme(self, self.ctx.config.app.ui_theme)

        self.kill_switch_changed_sig.connect(self._on_kill_switch_changed_ui)
        self.ctx.vpn.on_kill_switch_change(
            lambda active, reason: self.kill_switch_changed_sig.emit(bool(active), str(reason or ""))
        )

        self._gate_timer = QTimer(self)
        self._gate_timer.timeout.connect(self._poll_vpn_gate_unlock)

        if self._requires_mandatory_vpn_gate():
            exit_res = self.ctx.vpn.last_exit_result
            if exit_res is not None and self.ctx.vpn._is_valid_exit(exit_res) and not self.ctx.vpn.kill_switch_active:
                self._unlock_vpn_gate_ui()
            else:
                self._engage_vpn_gate_ui("Đang kiểm tra kết nối VPN ngoài Việt Nam...")
                QTimer.singleShot(150, self._poll_vpn_gate_unlock)
        else:
            self._root_gate_stack.setCurrentIndex(1)
            self._run_post_unlock_startup_hooks()

    @property
    def is_vpn_locked(self) -> bool:
        return self._root_gate_stack.currentIndex() == 0

    def _requires_mandatory_vpn_gate(self) -> bool:
        return True

    def _has_valid_vpn_exit(self) -> bool:
        result = self.ctx.vpn.last_exit_result
        return bool(result and result.ok and self.ctx.vpn._is_valid_exit(result) and not self.ctx.vpn.kill_switch_active)

    def _open_muse_profiles(self) -> None:
        if not self._has_valid_vpn_exit():
            QMessageBox.information(self, "Cần kết nối VPN", "Hãy kết nối và xác thực VPN trước khi mở hồ sơ đăng nhập Muse. Tab Lên lịch đăng vẫn dùng được.")
            return
        MuseProfilesDialog(self.ctx, self).exec()

    def _check_for_update(self, *, allow_configure: bool, silent: bool = False) -> None:
        repository = self.updater.repository()
        if not repository and allow_configure:
            value, accepted = QInputDialog.getText(self, "Cấu hình cập nhật", "Repo GitHub dạng owner/repository:")
            if not accepted:
                return
            try:
                repository = self.updater.save_repository(value)
            except Exception as exc:
                QMessageBox.warning(self, "Repo không hợp lệ", str(exc))
                return
        if not repository:
            if not silent:
                QMessageBox.information(self, "Chưa cấu hình cập nhật", "Nhập repo GitHub phát hành Smile Media Studio để bật tự kiểm tra phiên bản mới.")
            return
        self.show_status("Đang kiểm tra bản cập nhật Smile Media Studio...")

        async def check():
            return await asyncio.to_thread(self.updater.check)

        def checked(release):
            if not release.get("is_update"):
                if not silent:
                    QMessageBox.information(self, "Smile Media Studio", f"Bạn đang dùng bản mới nhất ({release.get('current_version')}).")
                return
            if silent:
                import time as _time

                if str(release.get("tag_name", "")) == self.updater.skipped_version():
                    return
                if _time.time() < self.updater.remind_after():
                    return
            box = QMessageBox(self)
            box.setWindowTitle("Có bản cập nhật mới")
            box.setText(f"Phiên bản {release.get('tag_name')} đã sẵn sàng (bạn đang dùng {release.get('current_version')}).")
            box.setInformativeText("Cập nhật ngay để tải và cài đặt bản mới, bỏ qua phiên bản này, hoặc hẹn nhắc lại sau 24 giờ.")
            btn_now = box.addButton("Cập nhật ngay", QMessageBox.ButtonRole.AcceptRole)
            btn_skip = box.addButton("Bỏ qua phiên bản này", QMessageBox.ButtonRole.DestructiveRole)
            btn_later = box.addButton("Nhắc lại sau", QMessageBox.ButtonRole.RejectRole)
            box.setDefaultButton(btn_now)
            box.exec()
            clicked = box.clickedButton()
            if clicked is btn_skip:
                self.updater.skip_version(str(release.get("tag_name", "")))
                self.show_status(f"Đã bỏ qua bản cập nhật {release.get('tag_name')}.")
                return
            if clicked is btn_later:
                self.updater.remind_later(24)
                self.show_status("Sẽ nhắc cập nhật lại sau 24 giờ.")
                return
            if clicked is not btn_now:
                return

            async def download():
                return await asyncio.to_thread(self.updater.download, release)

            self.runner.submit(download(), on_success=self._install_update, on_error=lambda exc: QMessageBox.warning(self, "Tải cập nhật thất bại", str(exc)))

        self.runner.submit(check(), on_success=checked, on_error=lambda exc: self.show_status(f"Chưa kiểm tra được cập nhật: {exc}"))

    def _install_update(self, installer) -> None:
        try:
            self.updater.launch_installer(installer)
            if installer.suffix.lower() == ".exe":
                self.close()
            else:
                QMessageBox.information(self, "Đã tải bản cập nhật", f"Đã mở gói cập nhật tại:\n{installer}\n\nHãy làm theo hướng dẫn cài đặt trên macOS.")
        except Exception as exc:
            QMessageBox.warning(self, "Không chạy được bộ cài", str(exc))

    def _build_vpn_lock_gate_page(self) -> QWidget:
        page = QFrame()
        page.setObjectName("WorkspacePage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(32, 32, 32, 32)
        outer.addStretch(1)

        row = QHBoxLayout()
        row.addStretch(1)

        card = QFrame()
        card.setObjectName("Card")
        card.setMaximumWidth(680)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(34, 30, 34, 30)
        cl.setSpacing(14)

        top_badge_row = QHBoxLayout()
        top_badge_row.setSpacing(10)
        shield_box = QLabel()
        shield_box.setFixedSize(46, 46)
        shield_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        shield_box.setPixmap(svg_pixmap("shield", ACCENT, 24))
        shield_box.setStyleSheet(
            f"background:{SURFACE}; border:1px solid {BORDER}; border-radius:12px;"
        )
        self.gate_pill = make_badge("CỔNG BẢO VỆ BẮT BUỘC: CHƯA KẾT NỐI VPN NGOÀI VIỆT NAM", "red")
        top_badge_row.addWidget(shield_box)
        top_badge_row.addWidget(self.gate_pill)
        top_badge_row.addStretch()
        cl.addLayout(top_badge_row)

        heading = QLabel("Bắt Buộc Bật VPN Ngoài Việt Nam Để Sử Dụng")
        heading.setStyleSheet(f"color:{TEXT}; font-size:22px; font-weight:800;")
        heading.setWordWrap(True)
        cl.addWidget(heading)

        desc = QLabel(
            "Để bảo vệ dàn tài khoản Muse.ai không bị khóa vùng, phần mềm yêu cầu kết nối mạng đi qua "
            f"<b style='color:{ACCENT};'>Singapore</b> (khuyên dùng) hoặc <b style='color:{ACCENT};'>bất kỳ quốc gia nào "
            "ngoài Việt Nam</b> (Mỹ, Nhật, Hàn, Đài Loan, Châu Âu...).<br><br>"
            "• Tương thích tự động với <b>mọi phần mềm VPN</b>: NordVPN, Surfshark, ExpressVPN, HMA, ProtonVPN, "
            "WireGuard, OpenVPN, V2RayN, Clash, WARP+...<br>"
            "• Ngay khi bạn bật VPN lên, màn hình này sẽ <b>tự động nhận diện và mở khóa sau 4 giây</b>."
        )
        desc.setTextFormat(Qt.TextFormat.RichText)
        desc.setWordWrap(True)
        desc.setStyleSheet(f"color:{MUTED}; font-size:13px; line-height:1.5;")
        cl.addWidget(desc)

        self.gate_diag_lbl = QLabel("Đang kiểm tra địa chỉ IP thoát hiện tại...")
        self.gate_diag_lbl.setTextFormat(Qt.TextFormat.RichText)
        self.gate_diag_lbl.setWordWrap(True)
        self.gate_diag_lbl.setStyleSheet(
            f"background:{INPUT}; border:1px solid {BORDER}; border-radius:10px; "
            f"padding:14px; color:{TEXT}; font-size:12.5px;"
        )
        cl.addWidget(self.gate_diag_lbl)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)
        self.gate_retry_btn = icon_btn("Kiểm Tra VPN && Mở Khóa Ngay", "shield", variant="success", icon_color=ACCENT_TEXT)
        self.gate_retry_btn.setMinimumHeight(40)
        self.gate_retry_btn.clicked.connect(self._poll_vpn_gate_unlock)

        self.gate_vps_btn = icon_btn("Cấu Hình Khóa VPS (VLESS / Trojan / SS)", "globe", variant="secondary", icon_color=MUTED)
        self.gate_vps_btn.setMinimumHeight(40)
        self.gate_vps_btn.clicked.connect(self._configure_vps_from_gate)

        btn_row.addWidget(self.gate_retry_btn, 2)
        btn_row.addWidget(self.gate_vps_btn, 1)
        cl.addLayout(btn_row)

        row.addWidget(card)
        row.addStretch(1)
        outer.addLayout(row)
        outer.addStretch(1)
        return page

    def _engage_vpn_gate_ui(self, reason: str = "") -> None:
        if not self._requires_mandatory_vpn_gate():
            return
        if self.ctx.scheduler.state in ("running", "paused_waiting_quota"):
            self.ctx.scheduler.pause()
        uni = self.ctx.vpn.get_universal_vpn_status()
        exit_res = self.ctx.vpn.last_exit_result
        if exit_res and exit_res.ok:
            ip_html = f"<b style='color:{ACCENT};'>{exit_res.ip} ({exit_res.country_code})</b> — {exit_res.org or 'Mạng gốc'}"
        else:
            ip_html = f"<b style='color:{MUTED};'>Chưa kết nối / Đang dò IP...</b>"
        tun_html = (
            f"<span style='color:{ACCENT};'>{uni.summary_vi}</span>"
            if uni.has_detected_tunnel
            else f"<span style='color:{MUTED};'>Chưa phát hiện VPN bật trên máy</span>"
        )
        extra_html = f"<br>• Chi tiết: <span style='color:{MUTED};'>{reason}</span>" if reason else ""
        self.gate_diag_lbl.setText(
            f"• IP & Quốc gia phát hiện: {ip_html}<br>"
            f"• Thiết bị VPN / Proxy trên máy: {tun_html}"
            f"{extra_html}"
        )
        self._root_gate_stack.setCurrentIndex(0)
        if not self._gate_timer.isActive():
            self._gate_timer.start(4000)

    def _unlock_vpn_gate_ui(self) -> None:
        if self._gate_timer.isActive():
            self._gate_timer.stop()
        if self._settings_holder.widget() is self.settings_tab:
            self._settings_holder.takeWidget()
            self.tabs.insertWidget(4, self.settings_tab)
            if self.main_tabs.currentIndex() == 2:
                self.main_tabs.setCurrentIndex(0)
                self.tabs.setCurrentIndex(4)
        self._root_gate_stack.setCurrentIndex(1)
        self.refresh_header()
        self.settings_tab.refresh_hma_status()
        exit_res = self.ctx.vpn.last_exit_result
        if exit_res and exit_res.ok:
            self.show_status(
                f"Đã mở khóa VPN an toàn: {exit_res.ip} ({exit_res.country_code}) — Sẵn sàng sử dụng!"
            )
        self._run_post_unlock_startup_hooks()

    def _run_post_unlock_startup_hooks(self) -> None:
        if self._startup_post_unlock_done or not self._enable_startup_hw_popup:
            return
        self._startup_post_unlock_done = True
        if (
            self.ctx.config.ai.show_hardware_warning_on_startup
            and self.ctx.hardware_report.has_warnings
        ):
            QTimer.singleShot(350, self._open_hardware_dialog)
        if self.ctx.config.muse.auto_login_on_startup:
            QTimer.singleShot(900, self._auto_login_fleet_if_needed)
        if not self.ctx.config.use_mock_muse:
            QTimer.singleShot(1400, self._auto_sync_quotas_on_startup)

    def _on_kill_switch_changed_ui(self, active: bool, reason: str) -> None:
        self.refresh_header()
        if active and self._requires_mandatory_vpn_gate():
            self._engage_vpn_gate_ui(reason)
        elif not active and self.is_vpn_locked:
            self._unlock_vpn_gate_ui()

    def _poll_vpn_gate_unlock(self) -> None:
        if self._vpn_gate_probe_inflight:
            self._vpn_gate_recheck_queued = True
            return
        self._vpn_gate_probe_inflight = True
        self._vpn_gate_recheck_queued = False
        self.gate_retry_btn.setEnabled(False)
        self.gate_retry_btn.setText("Đang Kiểm Tra IP VPN...")

        def _done_ok(_res) -> None:
            self._vpn_gate_probe_inflight = False
            self._vpn_gate_recheck_queued = False
            self.gate_retry_btn.setEnabled(True)
            self.gate_retry_btn.setText("Kiểm Tra VPN && Mở Khóa Ngay")
            self._unlock_vpn_gate_ui()

        def _done_err(err: BaseException) -> None:
            self._vpn_gate_probe_inflight = False
            self.gate_retry_btn.setEnabled(True)
            self.gate_retry_btn.setText("Kiểm Tra VPN && Mở Khóa Ngay")
            self._engage_vpn_gate_ui(str(err))
            if self._vpn_gate_recheck_queued:
                self._vpn_gate_recheck_queued = False
                QTimer.singleShot(0, self._poll_vpn_gate_unlock)

        self.runner.submit(
            self.ctx.vpn.ensure_safe_exit(force_real=True),
            on_success=_done_ok,
            on_error=_done_err,
        )

    def _configure_vps_from_gate(self) -> None:
        key_txt, ok = QInputDialog.getText(
            self,
            "Cấu Hình Máy Chủ VPS Quốc Tế (Sing-box)",
            "Dán khóa vless://, trojan:// hoặc ss:// (Bỏ trống để quay về chế độ Tự nhận mọi VPN trên máy):",
        )
        if not ok:
            return
        cleaned = key_txt.strip()
        if not cleaned:
            self.ctx.config.vpn.provider = "any_vpn"
            self.ctx.config.save()
            self.runner.submit(self.ctx.vpn.restart_tunnel(), on_success=lambda _: self._poll_vpn_gate_unlock())
            return
        try:
            self.ctx.vpn.write_singbox_config(cleaned)
            self.ctx.config.vpn.provider = "singbox"
            self.ctx.config.save()
            self.runner.submit(self.ctx.vpn.restart_tunnel(), on_success=lambda _: self._poll_vpn_gate_unlock())
        except Exception as exc:
            QMessageBox.critical(self, "Khóa VPS Không Hợp Lệ", str(exc))

    def _auto_sync_quotas_on_startup(self) -> None:
        if self.ctx.config.use_mock_muse or self.ctx.vpn.kill_switch_active:
            return
        self.runner.submit(
            self.ctx.pool.sync_all_quotas(only_stale_sec=1800.0),
            on_success=lambda rows: (
                self.refresh_header(),
                self.accounts_tab.refresh_data(force=True),
                self.show_status(f"Đã tự động cập nhật hạn mức thật từ Muse.ai cho {len(rows)} tài khoản."),
            )
            if rows
            else None,
            on_error=lambda _e: None,
        )

    def _auto_login_fleet_if_needed(self) -> None:
        if self.ctx.config.muse.auto_login_on_startup:
            self.accounts_tab.start_fleet_auto_login(
                silent_if_no_pending=True,
                silent_if_no_vpn=True,
            )

    def show_status(self, message: str) -> None:
        self.status_bar.showMessage(f"  {message}", 8000)

    def _open_hardware_dialog(self) -> None:
        HardwareReadinessDialog(self.ctx, self.ctx.hardware_report, self).exec()
        self.refresh_hardware_banner()

    def _open_skills_hub_from_sidebar(self) -> None:
        self.main_tabs.setCurrentIndex(0)
        self.tabs.setCurrentIndex(2)
        self.studio_tab.open_skills_hub(initial_tab=0)

    def refresh_hardware_banner(self) -> None:
        rep = self.ctx.hardware_report
        ok_cnt = sum(1 for f in rep.features if f.status in ("READY", "FALLBACK"))
        limited_cnt = sum(1 for f in rep.features if f.status == "LIMITED")
        short_gpu = rep.gpu_name.replace("NVIDIA GeForce ", "")[:24]

        if limited_cnt > 0 or rep.has_warnings:
            self.sb_gpu_lbl.setText(f"{short_gpu}\nRAM {rep.ram_total_gb:.0f}GB • Thiếu {limited_cnt} mục GPU")
            self.hw_btn.setText("Xem chi tiết")
            self.hw_btn.setObjectName("BtnWarning")
            warn_summary = " | ".join(rep.warnings) if rep.warnings else "Một số tính năng GPU bị giới hạn trên máy này."
            self.hw_warn_lbl.setText(f"Cảnh báo phần cứng: {limited_cnt} mục bị giới hạn.")
            self.hw_warn_lbl.setToolTip(warn_summary)
            self.hw_warn_strip.setVisible(True)
        else:
            vram_txt = f" {rep.vram_mb // 1024}GB" if rep.vram_mb >= 1024 else ""
            self.sb_gpu_lbl.setText(f"{short_gpu}{vram_txt}\nRAM {rep.ram_total_gb:.0f}GB • {ok_cnt}/15 Sẵn Sàng")
            self.hw_btn.setText("Xem chi tiết")
            self.hw_btn.setObjectName("BtnSuccess" if rep.tier == "FULL_STUDIO" else "BtnSecondary")
            self.hw_warn_strip.setVisible(False)

        self.hw_btn.style().unpolish(self.hw_btn)
        self.hw_btn.style().polish(self.hw_btn)

    def _on_tab_changed(self, index: int) -> None:
        if 0 <= index < len(PAGE_META):
            self.page_heading_lbl.setText(PAGE_META[index][3])
            self.page_subtitle_lbl.setText(PAGE_SUBTITLES[index])
        if index == 0:
            self.accounts_tab.refresh_data(force=True)
        elif index == 1:
            self.characters_tab.refresh_data()
        elif index == 2:
            self.studio_tab.reload_characters()
            self.studio_tab.refresh_queue(force=True)
        elif index == 3:
            self.gallery_tab.refresh_gallery()
        elif index == 4:
            self.settings_tab.refresh_hma_status()
            self.settings_tab.refresh_logs()

    def _verify_ip_now(self) -> None:
        self.show_status("Đang xác thực kết nối VPN ngoài Việt Nam...")
        self.runner.submit(
            self.ctx.vpn.ensure_safe_exit(force_real=True),
            on_success=lambda res: (
                self.refresh_header(),
                self.settings_tab.refresh_hma_status(),
                self._auto_login_fleet_if_needed(),
                QMessageBox.information(
                    self,
                    "Xác Thực VPN Thành Công",
                    f"Đường truyền ngoài Việt Nam an toàn!\nIP Thoát: {res.ip}\nQuốc gia: {res.country_code}\nNhà mạng: {res.org}",
                ),
            ),
            on_error=lambda e: (
                self.refresh_header(),
                self.settings_tab.refresh_hma_status(),
                self._engage_vpn_gate_ui(str(e)),
                QMessageBox.warning(
                    self,
                    "CẦU DAO BẢO VỆ ĐÃ KHÓA",
                    f"Chưa có kết nối VPN ngoài Việt Nam!\n\nChi tiết: {e}\n\n"
                    "Hãy bật phần mềm VPN bất kỳ kết nối sang Singapore, Mỹ, Nhật... rồi kiểm tra lại.",
                ),
            ),
        )

    def _toggle_scheduler(self) -> None:
        if self.ctx.scheduler.state in ("running", "paused_waiting_quota"):
            self.ctx.scheduler.pause()
            self.show_status("Đã tạm dừng hàng đợi tạo video.")
        else:
            self.runner.submit(
                self._start_scheduler_async(),
                on_success=lambda _: (
                    self.refresh_header(),
                    self.show_status("Đang chạy hàng đợi sản xuất video tự động."),
                ),
            )
        self.refresh_header()

    async def _start_scheduler_async(self) -> None:
        self.ctx.scheduler.start()

    def _set_theme(self, name: str) -> None:
        cfg = self.ctx.config
        cfg.app.ui_theme = "dark" if name == "dark" else "light"
        try:
            cfg.save()
        except Exception:
            pass
        apply_studio_theme(self, cfg.app.ui_theme)
        if getattr(self, "settings_tab", None) is not None:
            self.settings_tab.sync_theme_buttons()
        for btn in self._nav_buttons:
            btn._update_visual(btn.isChecked())
        if getattr(self, "schedule_nav_btn", None) is not None:
            self.schedule_nav_btn._update_visual(self.schedule_nav_btn.isChecked())

    def refresh_header(self) -> None:
        if self.ctx.config.use_mock_muse:
            style_badge(self.mock_badge, "Thử nghiệm", "purple")
        else:
            style_badge(self.mock_badge, "Chạy thật", "green")

        prov_vi = PROVIDER_SHORT_VI.get(self.ctx.vpn.provider, self.ctx.vpn.provider)
        style_badge(self.net_badge, f"Mạng: {prov_vi}", "slate")

        exit_res = self.ctx.vpn.last_exit_result
        if exit_res and exit_res.ok:
            suffix = "•Giả lập" if exit_res.is_mock else ""
            cc_ok = self.ctx.vpn._is_valid_exit(exit_res)
            style_badge(
                self.ip_badge,
                f"VPN: {exit_res.ip} ({exit_res.country_code}{suffix})",
                "teal" if cc_ok else "red",
            )
        else:
            style_badge(self.ip_badge, "VPN: Chưa xác thực", "amber")

        if self.ctx.vpn.kill_switch_active:
            style_badge(self.ks_badge, "Cầu dao: Đã khóa", "red")
        else:
            style_badge(self.ks_badge, "Cầu dao: An toàn", "green")

        fleet = self.ctx.pool.get_fleet_summary()
        if self.ctx.config.use_mock_muse:
            quota_lbl = f"Điểm: {fleet.remaining_credits}/{fleet.total_capacity}"
        elif fleet.measured_accounts > 0:
            quota_lbl = f"Tuần: {fleet.remaining_pct:.0f}% • 5h:{fleet.videos_5h}"
        else:
            quota_lbl = f"Tuần: Chưa đo • 5h:{fleet.videos_5h}"
        style_badge(
            self.quota_badge,
            quota_lbl,
            "indigo" if fleet.remaining_pct >= 10 or fleet.total_capacity == 0 else "amber",
        )

        st = self.ctx.scheduler.state
        st_label, st_color = SCHED_STATE_VI.get(st, ("Hàng đợi: Đang dừng", "slate"))
        style_badge(self.sched_badge, st_label, st_color)

        active = st in ("running", "paused_waiting_quota")
        self.sched_btn.setText("Tạm dừng" if active else "Chạy hàng đợi")
        self.sched_btn.setIcon(svg_icon("pause" if active else "play", ACCENT_TEXT, 14))
        self.sched_btn.setObjectName("BtnWarning" if active else "Primary")
        self.sched_btn.style().unpolish(self.sched_btn)
        self.sched_btn.style().polish(self.sched_btn)

    def _tick_refresh(self) -> None:
        self.refresh_header()
        idx = self.tabs.currentIndex()
        if idx == 0:
            self.accounts_tab.refresh_data(force=False)
        elif idx == 2:
            self.studio_tab.refresh_queue(force=False)
        elif idx == 4:
            self.settings_tab.refresh_logs()

    def _open_project_in_gallery(self, project_name: str) -> None:
        self.main_tabs.setCurrentIndex(0)
        self.tabs.setCurrentIndex(3)
        self.gallery_tab.select_project(project_name)

    def _sync_output_dir_views(self) -> None:
        self.studio_tab.refresh_output_folder_bar()
        self.gallery_tab.refresh_output_path_label()
        self.settings_tab.refresh_output_dir_field()

    def _on_settings_saved(self) -> None:
        self.refresh_hardware_banner()
        self._sync_output_dir_views()

    def _on_sidebar_navigation(self, index: int) -> None:
        if index == 5:
            self.main_tabs.setCurrentIndex(1)
            return
        if index == 4 and self.is_vpn_locked:
            # Cài đặt & VPN không bị khóa theo VPN.
            self._settings_holder.setWidget(self.settings_tab)
            self.settings_tab.show()
            self.main_tabs.setCurrentIndex(2)
            self.settings_tab.refresh_hma_status()
            return
        self.main_tabs.setCurrentIndex(0)
        self.tabs.setCurrentIndex(index)

    def resizeEvent(self, event) -> None:
        # The app window always keeps a standard 16:9 aspect ratio.
        super().resizeEvent(event)
        if getattr(self, "_enforcing_16_9", False) or self.isMaximized() or self.isFullScreen():
            return
        width, height = event.size().width(), event.size().height()
        target_h = round(width * 9 / 16)
        if abs(height - target_h) > 2:
            self._enforcing_16_9 = True
            try:
                self.resize(width, target_h)
            finally:
                self._enforcing_16_9 = False

    def _setup_tray(self) -> None:
        self._really_quit = False
        self._tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        tray = QSystemTrayIcon(self.windowIcon(), self)
        tray.setToolTip("Smile Media Studio — đang chạy nền, canh giờ đăng")
        menu = QMenu(self)
        open_action = menu.addAction("Mở Smile Media Studio")
        open_action.triggered.connect(lambda: (self.showNormal(), self.raise_(), self.activateWindow()))
        quit_action = menu.addAction("Thoát hẳn")
        quit_action.triggered.connect(self._quit_from_tray)
        tray.setContextMenu(menu)
        tray.activated.connect(
            lambda reason: (self.showNormal(), self.raise_(), self.activateWindow())
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
        tray.show()
        self._tray = tray

    def _quit_from_tray(self) -> None:
        self._really_quit = True
        if getattr(self, "_tray", None) is not None:
            self._tray.hide()
        self.showNormal()
        self.close()
        from PySide6.QtWidgets import QApplication
        QApplication.instance().quit()

    def _show_tray_toast(self) -> None:
        """Branded in-app toast (bottom-right) instead of the plain OS balloon."""
        from PySide6.QtWidgets import QApplication, QFrame, QHBoxLayout, QLabel, QVBoxLayout
        toast = QFrame(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        toast.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        toast.setStyleSheet(
            "QFrame{background:#FDFCFF;border:2px solid #24233E;border-radius:10px;}"
            "QLabel{color:#24233E;background:transparent;border:none;}")
        lay = QHBoxLayout(toast)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(12)
        icon_lbl = QLabel()
        if not self.windowIcon().isNull():
            icon_lbl.setPixmap(self.windowIcon().pixmap(40, 40))
        lay.addWidget(icon_lbl)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        title = QLabel("Smile Media Studio vẫn chạy nền")
        title.setStyleSheet("font-weight:800;font-size:14px;")
        body = QLabel("App sẽ tự mở Chrome đăng clip đúng giờ.\nChuột phải biểu tượng khay hệ thống để thoát hẳn.")
        body.setStyleSheet("font-size:12px;color:#57536D;")
        texts.addWidget(title)
        texts.addWidget(body)
        lay.addLayout(texts)
        toast.adjustSize()
        screen = QApplication.primaryScreen().availableGeometry()
        toast.move(screen.right() - toast.width() - 18, screen.bottom() - toast.height() - 18)
        toast.show()
        self._toast = toast
        QTimer.singleShot(4500, toast.close)

    def closeEvent(self, event: QCloseEvent) -> None:
        # Closing the window keeps the app running in the tray so scheduled
        # posts still open Chrome and publish on time.
        if getattr(self, "_tray", None) is not None and not getattr(self, "_really_quit", False):
            event.ignore()
            self.hide()
            self._show_tray_toast()
            return
        self._timer.stop()
        self._gate_timer.stop()
        try:
            self.studio_tab.video_dock.hide_dock()
        except Exception:
            pass
        try:
            self.runner.run_blocking(self.ctx.shutdown(), timeout=8.0)
        except Exception:
            pass
        self.runner.stop()
        super().closeEvent(event)
