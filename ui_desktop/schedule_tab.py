from __future__ import annotations

import asyncio
import json
from datetime import date, time
from pathlib import Path
from uuid import uuid4

from PySide6.QtCore import Qt, QDate, QTime, QTimer, QProcess, QUrl
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QAbstractSpinBox, QComboBox, QDateEdit, QDateTimeEdit, QFileDialog, QFrame, QHBoxLayout,
    QGridLayout, QLabel, QLineEdit, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
    QSizePolicy, QSplitter, QStackedWidget, QTableWidget, QTableWidgetItem, QTimeEdit,
    QDialog, QInputDialog, QListWidget, QListWidgetItem, QSpinBox, QTextBrowser,
    QVBoxLayout, QWidget,
)

from core.context import StudioContext
from core.database import MediaAsset, PublisherAccount, ScheduledPost
from engine.publishing import PublishingService
from engine.platforms import platform_capabilities
from ui_desktop.async_runner import AsyncioEngineRunner
from ui_desktop.design_tokens import ACCENT, ACCENT_YELLOW, BORDER, MUTED, SURFACE, TEXT
from ui_desktop.theme import apply_studio_theme, studio_stylesheet
from ui_desktop.muse_profiles import locate_chrome


class ScheduleTab(QWidget):
    """Responsive two-column publishing workspace."""

    def __init__(self, ctx: StudioContext, runner: AsyncioEngineRunner, notify_cb, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx, self.runner, self.notify = ctx, runner, notify_cb
        self.service = PublishingService(ctx.config, ctx.db, ctx.crypto)
        self.media: list[MediaAsset] = []
        self.accounts: list[PublisherAccount] = []
        self.posts: list[ScheduledPost] = []
        self._busy = False
        self.setObjectName("SmileScheduleTab")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.scroll = QScrollArea(self)
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        outer.addWidget(self.scroll)

        page = QWidget()
        page.setObjectName("SchedulePage")
        page.setMinimumWidth(0)
        page.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Minimum)
        root = QVBoxLayout(page)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(8)

        hero = QFrame()
        hero.setObjectName("StepConnect")
        hero_layout = QVBoxLayout(hero)
        hero_layout.setContentsMargins(14, 9, 14, 9)
        hero_layout.setSpacing(2)
        title = QLabel("Lên lịch đăng")
        title.setObjectName("PageTitleSmall")
        subtitle = QLabel("Thêm tài khoản mạng xã hội, chọn video, chia lịch và để app tự đăng đúng giờ.")
        subtitle.setObjectName("PageSubtitle")
        subtitle.setWordWrap(True)
        hero_layout.addWidget(title)
        hero_layout.addWidget(subtitle)
        overview = QHBoxLayout()
        overview.setSpacing(8)
        overview.addWidget(hero, 2)
        self.video_count_value = self._summary_card("Video đã chọn", "0", "StepVideos")
        self.scheduled_count_value = self._summary_card("Lịch đang chờ", "0", "StepPlan")
        overview.addWidget(self.video_count_value._summary_frame, 1)
        overview.addWidget(self.scheduled_count_value._summary_frame, 1)
        root.addLayout(overview)

        self.vpn_notice = QLabel()
        self.vpn_notice.setObjectName("VpnNotice")
        self.vpn_notice.setWordWrap(True)
        # Styled via QLabel#VpnNotice in the shared theme.
        root.addWidget(self.vpn_notice)
        self._refresh_vpn_notice()
        self._vpn_timer = QTimer(self)
        self._vpn_timer.timeout.connect(self._refresh_vpn_notice)
        self._vpn_timer.start(5000)
        self._publishing_browser = False
        self._due_timer = QTimer(self)
        self._due_timer.timeout.connect(self._publish_due_browser_posts)
        self._due_timer.start(30000)

        # Compact single-column flow (no bento grid): accounts, videos,
        # planning, then created schedules — each full width.
        self._build_connection_step()
        self._build_video_step()
        self._build_planning_step()
        self._build_schedule_panel()
        root.addWidget(self.connection_card)
        root.addWidget(self.video_card)
        root.addWidget(self.planning_card)
        root.addWidget(self.schedule_panel, 1)

        self.scroll.setWidget(page)
        self.refresh_data()
        apply_studio_theme(self)

    @staticmethod
    def _summary_card(title: str, value: str, object_name: str) -> QLabel:
        card = QFrame()
        card.setObjectName(object_name)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(10, 7, 10, 7)
        layout.setSpacing(1)
        caption = QLabel(title)
        caption.setObjectName("MetricTitle")
        result = QLabel(value)
        result.setObjectName("MetricValue")
        layout.addWidget(caption)
        layout.addWidget(result, 1)
        result._summary_frame = card
        return result

    @staticmethod
    def _card(title: str, step: str | None = None, object_name: str = "Card") -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setObjectName(object_name)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 11)
        layout.setSpacing(7)
        heading_row = QHBoxLayout()
        heading = QLabel(title)
        heading.setObjectName("SectionTitle")
        if step:
            badge = QLabel(step)
            badge.setObjectName("StepBadge")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            heading_row.addWidget(badge)
        heading_row.addWidget(heading, 1)
        layout.addLayout(heading_row)
        return card, layout

    @staticmethod
    def _field(label: str, widget: QWidget) -> QVBoxLayout:
        layout = QVBoxLayout()
        layout.setSpacing(5)
        caption = QLabel(label)
        caption.setObjectName("FieldLabel")
        layout.addWidget(caption)
        widget.setMinimumHeight(42)
        layout.addWidget(widget)
        return layout

    def _build_connection_step(self) -> None:
        card, layout = self._card("Tài khoản mạng xã hội", "Bước 1", "StepConnect")
        self.connection_card = card
        body = QVBoxLayout()
        body.setSpacing(12)
        form_col = QVBoxLayout()
        form_col.setSpacing(7)
        list_col = QVBoxLayout()
        list_col.setSpacing(7)
        body.addLayout(form_col)
        body.addLayout(list_col)
        layout.addLayout(body)
        layout = form_col
        info = QLabel("Chọn nền tảng rồi đăng nhập một lần — app tự lưu phiên đăng nhập (cookie/token) mã hóa trên máy.")
        info.setObjectName("PageSubtitle")
        info.setWordWrap(True)
        layout.addWidget(info)

        self.platform_combo = QComboBox()
        for label, key in (("TikTok", "tiktok"), ("Facebook", "facebook"),
                           ("Instagram", "instagram"), ("X", "x")):
            self.platform_combo.addItem(label, key)
        self.platform_combo.currentIndexChanged.connect(self._sync_platform_form)
        layout.addLayout(self._field("Nền tảng", self.platform_combo))

        # Facebook sub-choice: personal profile or Fanpage
        self.fb_kind_frame = QFrame()
        self.fb_kind_frame.setObjectName("Segmented")
        fb_row = QHBoxLayout(self.fb_kind_frame)
        fb_row.setContentsMargins(4, 4, 4, 4)
        fb_row.setSpacing(4)
        self._fb_kind = "facebook_personal"
        self.fb_kind_buttons = {}
        for label, key in (("Trang cá nhân", "facebook_personal"), ("Fanpage", "facebook_page")):
            btn = QPushButton(label)
            btn.setObjectName("ModeBtn")
            btn.setCheckable(True)
            btn.setMinimumHeight(36)
            btn.setMinimumWidth(0)
            btn.clicked.connect(lambda _c=False, k=key: self._pick_fb_kind(k))
            self.fb_kind_buttons[key] = btn
            fb_row.addWidget(btn, 1)
        layout.addWidget(self.fb_kind_frame)

        # Chrome login (all platforms except Fanpage API)
        self.chrome_login_box = QWidget()
        chrome_lay = QVBoxLayout(self.chrome_login_box)
        chrome_lay.setContentsMargins(0, 0, 0, 0)
        chrome_lay.setSpacing(6)
        self.add_social_button = QPushButton("Mở Chrome để đăng nhập")
        self.add_social_button.setObjectName("Primary")
        self.add_social_button.setMinimumHeight(42)
        self.add_social_button.setToolTip("Mở cửa sổ Chrome riêng để bạn đăng nhập; đăng nhập xong app tự lấy và lưu cookie phiên.")
        self.add_social_button.clicked.connect(self._add_social_account)
        chrome_lay.addWidget(self.add_social_button)
        chrome_note = QLabel("Đăng nhập xong app tự lưu phiên, lần sau không cần đăng nhập lại.")
        chrome_note.setObjectName("PageSubtitle")
        chrome_note.setWordWrap(True)
        chrome_lay.addWidget(chrome_note)
        layout.addWidget(self.chrome_login_box)

        # Fanpage API form
        self.fanpage_box = QWidget()
        fp_lay = QVBoxLayout(self.fanpage_box)
        fp_lay.setContentsMargins(0, 0, 0, 0)
        fp_lay.setSpacing(7)
        guide_btn = QPushButton("Hướng dẫn lấy Page ID && token từng bước")
        guide_btn.setObjectName("BtnWarning")
        guide_btn.setMinimumHeight(40)
        guide_btn.clicked.connect(self._open_connect_guide)
        fp_lay.addWidget(guide_btn)
        self.page_id = QLineEdit()
        self.page_id.setPlaceholderText("Nhập Page ID")
        fp_lay.addLayout(self._field("Page ID", self.page_id))
        token_row = QHBoxLayout()
        token_row.setSpacing(8)
        self.page_token = QLineEdit()
        self.page_token.setPlaceholderText("Dán Page access token")
        self.page_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.page_token.setMinimumHeight(42)
        token_row.addWidget(self.page_token, 1)
        self.page_show = QPushButton("Hiện")
        self.page_show.setMinimumHeight(42)
        self.page_show.clicked.connect(self._toggle_token)
        token_row.addWidget(self.page_show)
        token_field = QVBoxLayout()
        token_field.setSpacing(5)
        token_label = QLabel("Page access token")
        token_label.setObjectName("FieldLabel")
        token_field.addWidget(token_label)
        token_field.addLayout(token_row)
        fp_lay.addLayout(token_field)
        self.connect_button = QPushButton("Xác thực và kết nối Fanpage")
        self.connect_button.setObjectName("Primary")
        self.connect_button.setMinimumHeight(42)
        self.connect_button.clicked.connect(self._connect_page)
        fp_lay.addWidget(self.connect_button)
        layout.addWidget(self.fanpage_box)

        # Saved accounts list
        acc_title = QLabel("Tài khoản đã lưu")
        acc_title.setObjectName("FieldLabel")
        list_col.addWidget(acc_title)
        self.accounts_table = QTableWidget(0, 4)
        self.accounts_table.setHorizontalHeaderLabels(["Tài khoản", "Nền tảng", "Đăng nhập", "Thao tác"])
        self.accounts_table.verticalHeader().setVisible(False)
        self.accounts_table.setMinimumWidth(0)
        self.accounts_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.accounts_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.accounts_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.accounts_table.setMinimumHeight(132)
        header = self.accounts_table.horizontalHeader()
        header.setSectionResizeMode(0, header.ResizeMode.Stretch)
        header.setSectionResizeMode(1, header.ResizeMode.Stretch)
        header.setSectionResizeMode(2, header.ResizeMode.Stretch)
        self.accounts_table.setColumnWidth(1, 104)
        self.accounts_table.setColumnWidth(2, 88)
        header.setSectionResizeMode(3, header.ResizeMode.Stretch)
        self.accounts_table.setColumnWidth(3, 152)
        list_col.addWidget(self.accounts_table, 1)
        self._sync_platform_form()

    def _pick_fb_kind(self, key: str) -> None:
        self._fb_kind = key
        self._sync_platform_form()

    def _selected_platform(self) -> tuple[str, str]:
        key = str(self.platform_combo.currentData() or "tiktok")
        if key == "facebook":
            return ("Facebook Fanpage", "facebook_page") if self._fb_kind == "facebook_page" else ("Facebook cá nhân", "facebook_personal")
        return (self.platform_combo.currentText(), key)

    def _sync_platform_form(self) -> None:
        is_fb = str(self.platform_combo.currentData()) == "facebook"
        self.fb_kind_frame.setVisible(is_fb)
        for key, btn in self.fb_kind_buttons.items():
            btn.setChecked(key == self._fb_kind)
        is_fanpage = is_fb and self._fb_kind == "facebook_page"
        self.fanpage_box.setVisible(is_fanpage)
        self.chrome_login_box.setVisible(not is_fanpage)
        label, _key = self._selected_platform()
        self.add_social_button.setText(f"Mở Chrome đăng nhập {label}")

    def _open_connect_guide(self) -> None:
        dlg = QDialog(self)
        dlg.setWindowTitle("Hướng dẫn kết nối Fanpage để đăng tự động")
        dlg.resize(680, 640)
        dlg.setStyleSheet(studio_stylesheet())
        lay = QVBoxLayout(dlg)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        title = QLabel("Kết nối Fanpage từng bước")
        title.setObjectName("SectionTitle")
        lay.addWidget(title)
        body = QTextBrowser()
        body.setOpenExternalLinks(True)
        body.setHtml(
            "<p><b>Bạn cần 2 thứ:</b> <b>Page ID</b> (mã số của Fanpage) và "
            "<b>Page access token</b> (khóa để app đăng bài thay bạn). Làm lần lượt:</p>"
            "<h3>Bước 1 — Lấy Page ID</h3>"
            "<ol>"
            "<li>Mở Fanpage của bạn trên Facebook (tài khoản phải là <b>quản trị viên</b> của Page).</li>"
            "<li>Vào <b>Cài đặt → Thiết lập Trang → Giới thiệu</b> (hoặc mục <b>Giới thiệu</b> của Page), "
            "kéo xuống cuối sẽ thấy dòng <b>ID Trang</b> — dãy số dài, ví dụ 6155xxxxxxxxxxx.</li>"
            "<li>Copy dãy số đó, dán vào ô <b>Page ID</b> ở Bước 1 trong app.</li>"
            "</ol>"
            "<h3>Bước 2 — Tạo ứng dụng Meta (làm 1 lần)</h3>"
            "<ol>"
            "<li>Vào <a href='https://developers.facebook.com/apps'>developers.facebook.com/apps</a>, "
            "đăng nhập Facebook quản trị Page.</li>"
            "<li>Bấm <b>Create App</b> → chọn loại <b>Business</b> → đặt tên bất kỳ → tạo xong giữ nguyên trang đó.</li>"
            "</ol>"
            "<h3>Bước 3 — Lấy Page access token</h3>"
            "<ol>"
            "<li>Mở <a href='https://developers.facebook.com/tools/explorer'>Graph API Explorer</a>.</li>"
            "<li>Ở cột phải, mục <b>Meta App</b> chọn ứng dụng vừa tạo.</li>"
            "<li>Bấm <b>Get Token → Get User Access Token</b>, tick 3 quyền: "
            "<b>pages_show_list</b>, <b>pages_read_engagement</b>, <b>pages_manage_posts</b> → Generate Access Token → đồng ý cấp quyền.</li>"
            "<li>Trong ô truy vấn, nhập <b>me/accounts</b> rồi bấm <b>Submit</b>.</li>"
            "<li>Kết quả hiện danh sách các Page bạn quản trị. Tìm đúng Fanpage, copy giá trị "
            "<b>access_token</b> của Page đó (đây là Page access token) và kiểm tra <b>id</b> khớp Page ID ở Bước 1.</li>"
            "<li>Dán token vào ô <b>Page access token</b> trong app.</li>"
            "</ol>"
            "<h3>Bước 4 — Kết nối và đăng</h3>"
            "<ol>"
            "<li>Bấm <b>Xác thực và kết nối</b>. App kiểm tra token rồi lưu mã hóa trên máy của bạn.</li>"
            "<li><b>Bước 2:</b> thêm video MP4/MOV. <b>Bước 3:</b> chọn Fanpage, chia ngày giờ, viết caption.</li>"
            "<li>Bấm gửi lịch — video sẽ được đăng lên Fanpage đúng giờ đã hẹn.</li>"
            "</ol>"
            "<p><b>Lưu ý:</b> không chia sẻ token cho ai (ai có token là đăng bài thay bạn được). "
            "Token lấy theo cách trên thường sống khoảng 60 ngày; hết hạn thì làm lại Bước 3 và kết nối lại. "
            "Chỉ đăng lên Page bạn quản trị thì không cần gửi Meta xét duyệt ứng dụng.</p>"
        )
        lay.addWidget(body, 1)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        for label, url in (
            ("Mở Meta for Developers", "https://developers.facebook.com/apps"),
            ("Mở Graph API Explorer", "https://developers.facebook.com/tools/explorer"),
        ):
            btn = QPushButton(label)
            btn.setObjectName("BtnSecondary")
            btn.setMinimumHeight(40)
            btn.setMinimumWidth(0)
            btn.clicked.connect(lambda _c=False, u=url: QDesktopServices.openUrl(QUrl(u)))
            btn_row.addWidget(btn, 1)
        close_btn = QPushButton("Đã hiểu, đóng lại")
        close_btn.setObjectName("Primary")
        close_btn.setMinimumHeight(40)
        close_btn.setMinimumWidth(0)
        close_btn.clicked.connect(dlg.accept)
        btn_row.addWidget(close_btn, 1)
        lay.addLayout(btn_row)
        dlg.exec()

    def _build_video_step(self) -> None:
        card, layout = self._card("Chọn video", "Bước 2", "StepVideos")
        self.video_card = card
        self.import_button = QPushButton("＋  Thêm nhiều video")
        self.import_button.setObjectName("Primary")
        self.import_button.setMinimumHeight(42)
        self.import_button.clicked.connect(self._import_videos)
        layout.addWidget(self.import_button)

        self.media_stack = QStackedWidget()
        self.media_empty = QLabel("Chưa có video nào.\nBấm \u201cThêm nhiều video\u201d để chọn tệp MP4 hoặc MOV.")
        self.media_empty.setObjectName("EmptyState")
        self.media_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.media_empty.setWordWrap(True)
        self.media_empty.setMinimumHeight(96)
        self.media_stack.addWidget(self.media_empty)

        self.media_table = QTableWidget(0, 8)
        self.media_table.verticalHeader().setVisible(False)
        self.media_table.setHorizontalHeaderLabels(
            ["Chọn", "STT", "Tên file", "Loại", "Kích thước", "Thời lượng", "Đã thêm", "Thao tác"])
        self.media_table.setMinimumWidth(0)
        self.media_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.media_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.media_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        _mh = self.media_table.horizontalHeader()
        for _col, _mode in ((0, _mh.ResizeMode.Stretch), (1, _mh.ResizeMode.Stretch),
                            (2, _mh.ResizeMode.Stretch), (3, _mh.ResizeMode.Stretch),
                            (4, _mh.ResizeMode.Stretch), (5, _mh.ResizeMode.Stretch),
                            (6, _mh.ResizeMode.Stretch), (7, _mh.ResizeMode.Stretch)):
            _mh.setSectionResizeMode(_col, _mode)
        self.media_table.setColumnWidth(0, 44)
        self.media_table.setColumnWidth(1, 40)
        self.media_table.setColumnWidth(7, 76)
        self.media_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.media_table.setMinimumHeight(150)
        self.media_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.media_stack.addWidget(self.media_table)
        self.media_table.itemChanged.connect(self._update_summary_counts)
        layout.addWidget(self.media_stack, 1)

    def _build_planning_step(self) -> None:
        card, layout = self._card("Chia lịch", "Bước 3", "StepPlan")
        self.planning_card = card
        self.account_combo = QComboBox()  # kept for profile/open helpers
        self.account_combo.hide()
        self.accounts_list = QListWidget()
        self.accounts_list.setMaximumHeight(96)
        self.accounts_list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.accounts_list.verticalScrollBar().setSingleStep(6)
        self.accounts_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.accounts_list.setToolTip("Tick nhiều tài khoản để cùng một clip đăng ở nhiều nơi")
        self.accounts_list.itemChanged.connect(self._update_privacy_availability)
        account_row = QHBoxLayout()
        account_row.setSpacing(8)
        account_row.addLayout(self._field("Tài khoản đăng (tick nhiều)", self.accounts_list), 1)
        dates = QHBoxLayout()
        dates.setSpacing(9)
        self.start_date = QDateEdit(QDate.currentDate().addDays(1))
        self.start_date.setCalendarPopup(True)
        self.start_date.setDisplayFormat("dd/MM/yyyy")
        self.end_date = QDateEdit(QDate.currentDate().addDays(30))
        self.end_date.setCalendarPopup(True)
        self.end_date.setDisplayFormat("dd/MM/yyyy")
        self.post_time = QTimeEdit(QTime(18, 30))
        self.post_time.setDisplayFormat("HH:mm")
        self.post_time.setButtonSymbols(QAbstractSpinBox.ButtonSymbols.NoButtons)
        for _w, _sections in (
            (self.start_date, (QDateTimeEdit.Section.DaySection, QDateTimeEdit.Section.MonthSection, QDateTimeEdit.Section.YearSection)),
            (self.end_date, (QDateTimeEdit.Section.DaySection, QDateTimeEdit.Section.MonthSection, QDateTimeEdit.Section.YearSection)),
            (self.post_time, (QDateTimeEdit.Section.HourSection, QDateTimeEdit.Section.MinuteSection)),
        ):
            _w.setToolTip("Bấm để chọn trên lịch, double-click vào ngày/tháng/năm (giờ/phút) để gõ số trực tiếp")
            _orig = _w.mouseDoubleClickEvent
            def _dbl(event, w=_w, sections=_sections, orig=_orig):
                frac = event.position().x() / max(1, w.width())
                idx = min(len(sections) - 1, int(frac * len(sections)))
                w.setFocus()
                w.setSelectedSection(sections[idx])
                event.accept()
            _w.mouseDoubleClickEvent = _dbl
        for label, widget in (("Từ ngày", self.start_date), ("Đến ngày", self.end_date), ("Giờ Việt Nam", self.post_time)):
            dates.addLayout(self._field(label, widget), 1)
        fields_row = QHBoxLayout()
        fields_row.setSpacing(8)
        fields_row.addLayout(account_row, 2)
        fields_row.addLayout(dates, 5)
        layout.addLayout(fields_row)

        self.privacy_combo = QComboBox()
        self.privacy_combo.setObjectName("PrivacyCombo")
        self.privacy_combo.addItem("Công khai", "everyone")
        self.privacy_combo.addItem("Chỉ mình tôi", "only_you")
        self.privacy_combo.addItem("Bạn bè", "friends")
        self.privacy_combo.setToolTip("Áp dụng cho video đăng bằng TikTok. Nền tảng khác dùng quyền riêng tư mặc định của trang đăng.")

        self.caption = QPlainTextEdit()
        self.caption.setPlaceholderText("Caption dùng chung cho các video đã chọn")
        self.caption.setMinimumHeight(44)
        self.caption.setMaximumHeight(54)
        self.caption.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        caption_field = QVBoxLayout()
        caption_field.setSpacing(5)
        caption_label = QLabel("Caption")
        caption_label.setObjectName("FieldLabel")
        caption_field.addWidget(caption_label)
        caption_field.addWidget(self.caption)
        caption_row = QHBoxLayout()
        caption_row.setSpacing(8)
        caption_row.addLayout(caption_field, 1)

        self.muse_caption_button = QPushButton("Muse gợi ý caption + giờ")
        self.muse_caption_button.setObjectName("BtnSecondary")
        self.muse_caption_button.setMinimumHeight(42)
        self.muse_caption_button.setToolTip("Gửi từng video đã chọn lên Muse để phân tích. Muse trả caption và thời điểm; app tạo lịch theo từng kết quả.")
        self.muse_caption_button.clicked.connect(self._suggest_with_muse)

        self.plan_button = QPushButton("Rải lịch đều cho video đã chọn")
        self.plan_button.setObjectName("Primary")
        self.plan_button.setMinimumHeight(42)
        self.plan_button.clicked.connect(self._make_schedule)
        self.pre_upload_combo = QComboBox()
        self.pre_upload_combo.addItem("Tự tính theo tốc độ mạng", "auto")
        self.pre_upload_combo.addItem("Tải lên trước (phút)", "pre")
        self.pre_upload_combo.addItem("Tới giờ mới mở Chrome đăng", "at_time")
        self.pre_upload_combo.setToolTip(
            "Tự tính: ước lượng thời gian tải theo dung lượng clip rồi mở Chrome sớm để đúng giờ bấm Đăng. "
            "TikTok dùng nút lên lịch sẵn trên web khi còn đủ thời gian.")
        self.pre_upload_minutes = QSpinBox()
        self.pre_upload_minutes.setRange(1, 120)
        self.pre_upload_minutes.setValue(10)
        self.pre_upload_minutes.setSuffix(" phút")
        self.caption_mode_combo = QComboBox()
        self.caption_mode_combo.addItem("Caption chung", "shared")
        self.caption_mode_combo.addItem("Caption từng video", "per_video")
        self.caption_mode_combo.addItem("Caption từng tài khoản", "per_account")
        self.caption_mode_combo.setToolTip("Nhập caption thủ công riêng cho từng video hoặc từng tài khoản")
        self.caption_edit_button = QPushButton("Nhập caption riêng…")
        self.caption_edit_button.setObjectName("BtnSecondary")
        self.caption_edit_button.setMinimumHeight(42)
        self.caption_edit_button.clicked.connect(self._edit_manual_captions)
        self._manual_captions: dict[str, dict[int, str]] = {"per_video": {}, "per_account": {}}
        for combo in (self.caption_mode_combo, self.pre_upload_combo, self.privacy_combo):
            combo.setMinimumContentsLength(24)
            combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToContents)
        layout.addLayout(caption_row)
        options_row = QHBoxLayout()
        options_row.setSpacing(8)
        options_row.addLayout(self._field("Kiểu caption", self.caption_mode_combo), 1)
        options_row.addWidget(self.caption_edit_button, 0, Qt.AlignmentFlag.AlignBottom)
        options_row.addLayout(self._field("Chuẩn bị đăng", self.pre_upload_combo), 1)
        options_row.addLayout(self._field("Trước", self.pre_upload_minutes))
        options_row.addLayout(self._field("Quyền riêng tư (TikTok)", self.privacy_combo), 1)
        self.max_windows_spin = QSpinBox()
        _cap = self._chrome_window_cap()
        self.max_windows_spin.setRange(1, _cap)
        self.max_windows_spin.setValue(max(1, min(_cap, int(getattr(self.ctx.config.app, "max_chrome_windows", 4) or 4))))
        self.max_windows_spin.setSuffix(" cửa sổ")
        self.max_windows_spin.setToolTip(f"Số cửa sổ Chrome mở cùng lúc khi đăng nhiều tài khoản. Máy này tối đa {_cap} cửa sổ để bảo vệ RAM.")
        self.max_windows_spin.valueChanged.connect(self._save_max_windows)
        options_row.addLayout(self._field("Chrome song song tối đa", self.max_windows_spin))
        layout.addLayout(options_row)
        actions_row = QHBoxLayout()
        actions_row.setSpacing(8)
        actions_row.addWidget(self.muse_caption_button, 1)
        actions_row.addWidget(self.plan_button, 1)
        layout.addLayout(actions_row)
        layout.addStretch(1)

    def _checked_account_ids(self) -> list[int]:
        return [
            int(self.accounts_list.item(row).data(Qt.ItemDataRole.UserRole))
            for row in range(self.accounts_list.count())
            if self.accounts_list.item(row).checkState() == Qt.CheckState.Checked
        ]

    def _update_privacy_availability(self, *_args) -> None:
        ids = set(self._checked_account_ids())
        self.privacy_combo.setEnabled(any(
            item.platform == "tiktok" for item in self.accounts if item.id in ids))

    def _build_schedule_panel(self) -> None:
        self.schedule_panel = QFrame()
        self.schedule_panel.setObjectName("SchedulePanel")
        self.schedule_panel.setMinimumWidth(0)
        self.schedule_panel.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        layout = QVBoxLayout(self.schedule_panel)
        layout.setContentsMargins(16, 14, 16, 15)
        layout.setSpacing(10)

        title_row = QHBoxLayout()
        title = QLabel("Lịch đã tạo")
        title.setObjectName("SectionTitle")
        title_row.addWidget(title)
        title_row.addStretch(1)
        layout.addLayout(title_row)

        actions = QVBoxLayout()
        actions.setSpacing(7)
        self.delete_button = QPushButton("Xóa lịch chờ")
        self.delete_button.clicked.connect(self._delete_selected)
        self.send_button = QPushButton("Gửi lịch đã chọn")
        self.send_button.clicked.connect(self._send_selected)
        self.send_all_button = QPushButton("Gửi tất cả lịch chờ")
        self.send_all_button.setObjectName("BtnSecondary")
        self.send_all_button.clicked.connect(self._send_all)
        actions.addWidget(self.delete_button)
        actions.addWidget(self.send_button)
        actions.addWidget(self.send_all_button)
        layout.addLayout(actions)

        self.schedule_stack = QStackedWidget()
        self.schedule_empty = QLabel("Chưa có lịch nào.\nLàm theo 3 bước: thêm tài khoản mạng xã hội, chọn video, rồi chia lịch.")
        self.schedule_empty.setObjectName("EmptyState")
        self.schedule_empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.schedule_empty.setWordWrap(True)
        self.schedule_empty.setMinimumHeight(130)
        self.schedule_stack.addWidget(self.schedule_empty)

        self.schedule_table = QTableWidget(0, 7)
        self.schedule_table.setHorizontalHeaderLabels(
            ["STT", "Thời gian", "Video", "Tài khoản", "Nền tảng", "Caption", "Trạng thái"])
        self.schedule_table.verticalHeader().setVisible(False)
        self.schedule_table.cellDoubleClicked.connect(self._copy_cell_text)
        self.schedule_table.setMinimumWidth(0)
        self.schedule_table.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding)
        self.schedule_table.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.schedule_table.setTextElideMode(Qt.TextElideMode.ElideMiddle)
        _sh = self.schedule_table.horizontalHeader()
        for _col, _mode in ((0, _sh.ResizeMode.Stretch), (1, _sh.ResizeMode.Stretch),
                            (2, _sh.ResizeMode.Stretch), (3, _sh.ResizeMode.Stretch),
                            (4, _sh.ResizeMode.Stretch), (5, _sh.ResizeMode.Stretch),
                            (6, _sh.ResizeMode.Stretch)):
            _sh.setSectionResizeMode(_col, _mode)
        self.schedule_table.setColumnWidth(0, 40)
        self.schedule_table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.schedule_table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.schedule_table.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.schedule_stack.addWidget(self.schedule_table)
        layout.addWidget(self.schedule_stack, 1)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        # Proportional columns so every table fits the window width exactly.
        for table, ratios in (
            (getattr(self, "accounts_table", None), (0.30, 0.20, 0.14, 0.36)),
            (getattr(self, "media_table", None), (0.05, 0.05, 0.34, 0.07, 0.11, 0.11, 0.16, 0.11)),
            (getattr(self, "schedule_table", None), (0.05, 0.16, 0.22, 0.18, 0.11, 0.18, 0.10)),
        ):
            if table is None:
                continue
            width = table.viewport().width()
            if width <= 0:
                continue
            if table is getattr(self, "accounts_table", None):
                # Action column fixed wide enough for Chrome + Xóa buttons.
                action = 196
                rest = max(120, width - action)
                widths = [int(rest * 0.46), int(rest * 0.30), rest - int(rest * 0.46) - int(rest * 0.30), action]
                for col, w in enumerate(widths):
                    table.setColumnWidth(col, w)
                continue
            for col, ratio in enumerate(ratios):
                table.setColumnWidth(col, max(36, int(width * ratio)))

    def _refresh_vpn_notice(self) -> None:
        result = self.ctx.vpn.last_exit_result
        safe = bool(result and result.ok and self.ctx.vpn._is_valid_exit(result) and not self.ctx.vpn.kill_switch_active)
        self.vpn_notice.setVisible(not safe)
        if not safe:
            self.vpn_notice.setText(
                "Bạn đang ở tab Lên lịch đăng. Kết nối và xác thực VPN để dùng tab Tạo video AI."
            )

    def _toggle_token(self) -> None:
        visible = self.page_token.echoMode() == QLineEdit.EchoMode.Password
        self.page_token.setEchoMode(QLineEdit.EchoMode.Normal if visible else QLineEdit.EchoMode.Password)
        self.page_show.setText("Ẩn" if visible else "Hiện")

    @staticmethod
    def _video_duration(path: str) -> str:
        cache = getattr(ScheduleTab, "_duration_cache", None)
        if cache is None:
            cache = ScheduleTab._duration_cache = {}
        if path in cache:
            return cache[path]
        text = "—"
        try:
            import cv2

            cap = cv2.VideoCapture(path)
            fps = cap.get(cv2.CAP_PROP_FPS) or 0
            frames = cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0
            cap.release()
            if fps > 0 and frames > 0:
                total = int(round(frames / fps))
                text = f"{total // 60}:{total % 60:02d}"
        except Exception:
            pass
        cache[path] = text
        return text

    def refresh_data(self) -> None:
        self.media, self.accounts, self.posts = self.service.list_data()
        self.media_table.setRowCount(len(self.media))
        for row, asset in enumerate(self.media):
            check = QTableWidgetItem()
            check.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            check.setCheckState(Qt.CheckState.Unchecked)
            check.setData(Qt.ItemDataRole.UserRole, asset.id)
            self.media_table.setItem(row, 0, check)
            self.media_table.setItem(row, 1, QTableWidgetItem(str(row + 1)))
            name_item = QTableWidgetItem(asset.file_name)
            name_item.setToolTip(asset.file_name)
            self.media_table.setItem(row, 2, name_item)
            suffix = Path(asset.file_name).suffix.lstrip(".").upper() or "—"
            self.media_table.setItem(row, 3, QTableWidgetItem(suffix))
            size_mb = asset.file_size / 1024 / 1024
            size_text = f"{size_mb:.1f} MB" if size_mb >= 0.1 else f"{asset.file_size / 1024:.0f} KB"
            self.media_table.setItem(row, 4, QTableWidgetItem(size_text))
            self.media_table.setItem(row, 5, QTableWidgetItem(self._video_duration(asset.file_path)))
            self.media_table.setItem(row, 6, QTableWidgetItem(asset.added_at.astimezone().strftime("%d/%m/%Y %H:%M")))
            del_btn = QPushButton("Xóa")
            del_btn.setObjectName("BtnDanger")
            del_btn.setFixedHeight(32)
            del_btn.setStyleSheet("padding: 2px 4px;")
            del_btn.setMinimumWidth(72)
            del_btn.setToolTip("Xóa video khỏi app và các lịch của video này (file gốc giữ nguyên)")
            del_btn.clicked.connect(lambda _c=False, mid=asset.id, name=asset.file_name: self._delete_media(mid, name))
            _wrap = QWidget()
            _wl = QHBoxLayout(_wrap)
            _wl.setContentsMargins(6, 6, 6, 6)
            _wl.addWidget(del_btn)
            self.media_table.setCellWidget(row, 7, _wrap)
            self.media_table.setRowHeight(row, 58)
        self.media_stack.setCurrentIndex(1 if self.media else 0)

        platform_names = {"facebook_page": "Fanpage", "facebook_personal": "Facebook cá nhân",
                          "instagram": "Instagram", "tiktok": "TikTok", "x": "X"}
        selected_id = self.account_combo.currentData()
        self.account_combo.clear()
        for account in self.accounts:
            platform = platform_names.get(account.platform, account.platform)
            mode = "API" if account.auth_mode == "official_api" else "Chrome tự đăng"
            self.account_combo.addItem(f"{account.display_name} — {platform} ({mode})", account.id)
        index = self.account_combo.findData(selected_id)
        if index >= 0:
            self.account_combo.setCurrentIndex(index)
        checked_before = set(self._checked_account_ids()) if hasattr(self, "accounts_list") else set()
        self.accounts_list.blockSignals(True)
        self.accounts_list.clear()
        for account in self.accounts:
            platform = platform_names.get(account.platform, account.platform)
            item = QListWidgetItem(f"{account.display_name} — {platform}")
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable)
            item.setCheckState(Qt.CheckState.Checked if account.id in checked_before else Qt.CheckState.Unchecked)
            item.setData(Qt.ItemDataRole.UserRole, account.id)
            self.accounts_list.addItem(item)
        self.accounts_list.blockSignals(False)
        self._update_privacy_availability()

        self.accounts_table.setRowCount(len(self.accounts))
        for row, account in enumerate(self.accounts):
            name_item = QTableWidgetItem(account.display_name)
            name_item.setToolTip(account.display_name)
            self.accounts_table.setItem(row, 0, name_item)
            self.accounts_table.setItem(row, 1, QTableWidgetItem(platform_names.get(account.platform, account.platform)))
            login_text = "Token API" if account.auth_mode == "official_api" else "Cookie"
            self.accounts_table.setItem(row, 2, QTableWidgetItem(login_text))
            act = QWidget()
            act_lay = QHBoxLayout(act)
            act_lay.setContentsMargins(6, 6, 6, 6)
            act_lay.setSpacing(5)
            if account.profile_dir:
                open_btn = QPushButton("Chrome")
                open_btn.setFixedHeight(32)
                open_btn.setStyleSheet("padding: 2px 4px;")
                open_btn.setMinimumWidth(92)
                open_btn.setToolTip("Mở hồ sơ Chrome của tài khoản này")
                open_btn.clicked.connect(lambda _c=False, aid=account.id: self._open_profile_of(aid))
                act_lay.addWidget(open_btn, 1)
            del_btn = QPushButton("Xóa")
            del_btn.setObjectName("BtnDanger")
            del_btn.setFixedHeight(32)
            del_btn.setStyleSheet("padding: 2px 4px;")
            del_btn.setMinimumWidth(72)
            del_btn.clicked.connect(lambda _c=False, aid=account.id: self._delete_account(aid))
            act_lay.addWidget(del_btn, 1)
            self.accounts_table.setCellWidget(row, 3, act)
            self.accounts_table.setRowHeight(row, 68)

        self.schedule_table.setRowCount(len(self.posts))
        media_by_id = {item.id: item for item in self.media}
        accounts_by_id = {item.id: item for item in self.accounts}
        for row, post in enumerate(self.posts):
            account = accounts_by_id.get(post.account_id)
            video_name = media_by_id[post.media_id].file_name if post.media_id in media_by_id else "Video đã bị xóa"
            status_text = {"planned": "Chờ đăng", "uploading": "Đang tải", "scheduled": "Đã lên Meta",
                           "published": "Đã đăng",
                           "failed": f"Lỗi: {post.error or 'không rõ'}"}.get(post.status, post.status)
            values = [
                str(row + 1),
                post.scheduled_at.astimezone().strftime("%d/%m/%Y %H:%M"),
                video_name,
                account.display_name if account else "Tài khoản đã gỡ",
                platform_names.get(account.platform, account.platform) if account else "—",
                post.caption,
                status_text,
            ]
            for col, value in enumerate(values):
                item = QTableWidgetItem(value)
                item.setData(Qt.ItemDataRole.UserRole, post.id)
                if col in (2, 3, 5, 6):
                    item.setToolTip(value + "\n(double-click để copy)")
                self.schedule_table.setItem(row, col, item)
        self.schedule_stack.setCurrentIndex(1 if self.posts else 0)
        self._update_action_states()
        self._update_summary_counts()

    @staticmethod
    def _chrome_window_cap() -> int:
        """Cap parallel Chrome windows by installed RAM (~2 GB per window, max 8)."""
        try:
            import ctypes, os
            if os.name == "nt":
                class _MS(ctypes.Structure):
                    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                                ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                                ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                                ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                                ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
                ms = _MS(); ms.dwLength = ctypes.sizeof(_MS)
                ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms))
                gb = ms.ullTotalPhys / (1024 ** 3)
            else:
                gb = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / (1024 ** 3)
        except Exception:
            gb = 8
        return max(1, min(8, int(gb // 2)))

    def _save_max_windows(self, value: int) -> None:
        try:
            self.ctx.config.app.max_chrome_windows = int(value)
            self.ctx.config.save()
        except Exception:
            pass

    def _copy_cell_text(self, row: int, col: int) -> None:
        item = self.schedule_table.item(row, col)
        if item is not None and item.text():
            QApplication.clipboard().setText(item.toolTip().split("\n(double-click")[0] or item.text())
            self.notify("Đã copy nội dung ô vào clipboard.")

    def _update_action_states(self) -> None:
        has_posts = bool(self.posts)
        has_pending = any(post.status == "planned" for post in self.posts)
        self.delete_button.setEnabled(has_posts)
        self.send_button.setEnabled(has_pending)
        self.send_all_button.setEnabled(has_pending)
        self.delete_button.setToolTip(
            "Xóa các lịch đang chờ đã chọn" if has_posts else "Chưa có lịch nào để xóa"
        )
        self.send_button.setToolTip(
            "Gửi các lịch đang chờ đã chọn lên Fanpage"
            if has_pending else "Chưa có lịch đang chờ để gửi — hãy chia lịch ở Bước 3 trước"
        )
        self.send_all_button.setToolTip(
            "Gửi toàn bộ lịch đang chờ lên Fanpage"
            if has_pending else "Chưa có lịch đang chờ để gửi — hãy chia lịch ở Bước 3 trước"
        )

    def _update_summary_counts(self, *_args) -> None:
        selected = sum(
            1
            for row in range(self.media_table.rowCount())
            if self.media_table.item(row, 0) is not None
            and self.media_table.item(row, 0).checkState() == Qt.CheckState.Checked
        )
        waiting = sum(1 for post in self.posts if post.status == "planned")
        self.video_count_value.setText(str(selected))
        self.scheduled_count_value.setText(str(waiting))

    def _import_videos(self) -> None:
        files, _ = QFileDialog.getOpenFileNames(self, "Chọn video", "", "Video (*.mp4 *.mov)")
        if not files:
            return
        self.import_button.setEnabled(False)

        async def work():
            return await asyncio.to_thread(self.service.import_videos, files)

        def done(result):
            self.import_button.setEnabled(True)
            self.refresh_data()
            imported, duplicates, rejected = result
            message = f"Đã thêm {imported} video; bỏ qua {duplicates} video trùng."
            if rejected:
                message += " File không nhận: " + ", ".join(rejected)
            QMessageBox.information(self, "Đã nhập video", message)

        self.runner.submit(
            work(), on_success=done,
            on_error=lambda exc: (self.import_button.setEnabled(True), QMessageBox.warning(self, "Không nhập được video", str(exc))),
        )

    def _connect_page(self) -> None:
        page_id, token = self.page_id.text().strip(), self.page_token.text().strip()
        if not page_id or not token:
            QMessageBox.warning(self, "Thiếu thông tin", "Nhập Page ID và Page access token của chính chủ.")
            return
        self.connect_button.setEnabled(False)

        async def work():
            return await asyncio.to_thread(self.service.connect_facebook_page, page_id, token)

        def done(account):
            self.connect_button.setEnabled(True)
            self.page_id.clear()
            self.page_token.clear()
            self.refresh_data()
            self.notify(f"Đã kết nối Fanpage {account.display_name}.")

        self.runner.submit(
            work(), on_success=done,
            on_error=lambda exc: (self.connect_button.setEnabled(True), QMessageBox.warning(self, "Kết nối thất bại", str(exc))),
        )

    def _add_social_account(self) -> None:
        label, platform_key = self._selected_platform()
        chrome = locate_chrome()
        account_key = uuid4().hex
        profile_dir = self.ctx.config.storage_path / "publisher_profiles" / f"{platform_key}_{account_key}"
        self.add_social_button.setEnabled(False)
        self.notify(f"Đang mở Chrome để đăng nhập {label} — đăng nhập xong app sẽ tự lấy phiên.")

        async def work():
            from engine.social_login import capture_social_login

            result = await capture_social_login(platform_key, profile_dir, chrome)
            handle = result.get("handle") or ""
            display = f"@{handle.lstrip('@')}" if handle else label
            return self.service.save_browser_profile_account(
                platform_key, account_key, display, str(profile_dir),
                cookies=result.get("cookies") or {},
            )

        def done(account):
            self.add_social_button.setEnabled(True)
            self.refresh_data()
            QMessageBox.information(
                self, "Đã đăng nhập",
                f"Đã lấy phiên đăng nhập {label} ({account.display_name}) và lưu mã hóa trong app. "
                "Lần sau mở lại không cần đăng nhập lại.",
            )

        self.runner.submit(
            work(), on_success=done,
            on_error=lambda exc: (
                self.add_social_button.setEnabled(True),
                QMessageBox.warning(self, "Chưa đăng nhập được", str(exc)),
            ),
        )

    def _open_selected_profile(self) -> None:
        account_id = self.account_combo.currentData()
        account = next((item for item in self.accounts if item.id == account_id), None)
        if account is None or not account.profile_dir:
            QMessageBox.information(self, "Chưa có hồ sơ Chrome", "Tài khoản đã chọn không lưu hồ sơ Chrome riêng.")
            return
        chrome = locate_chrome()
        if chrome is None:
            QMessageBox.warning(self, "Không tìm thấy Chrome", "Cài Google Chrome rồi thử lại.")
            return
        profile_dir = Path(account.profile_dir)
        if not profile_dir.is_dir():
            QMessageBox.warning(self, "Không tìm thấy hồ sơ", "Thư mục hồ sơ Chrome đã bị xóa hoặc chuyển vị trí.")
            return
        launched = QProcess.startDetached(
            str(chrome), [f"--user-data-dir={profile_dir}", "--no-first-run", "--new-window"]
        )
        if isinstance(launched, tuple):
            launched = launched[0]
        if not launched:
            QMessageBox.warning(self, "Không mở được Chrome", "Chrome không khởi chạy được với hồ sơ đã lưu.")

    def _open_profile_of(self, account_id: int) -> None:
        index = self.account_combo.findData(account_id)
        if index >= 0:
            self.account_combo.setCurrentIndex(index)
        self._open_selected_profile()

    def _delete_account(self, account_id: int) -> None:
        index = self.account_combo.findData(account_id)
        if index >= 0:
            self.account_combo.setCurrentIndex(index)
        self._disconnect_page()

    def _disconnect_page(self) -> None:
        account_id = self.account_combo.currentData()
        if account_id is None:
            QMessageBox.information(self, "Chưa chọn tài khoản", "Chọn tài khoản ở Bước 3 rồi bấm Xóa tài khoản.")
            return
        account = next((item for item in self.accounts if item.id == account_id), None)
        name = account.display_name if account else "tài khoản đã chọn"
        answer = QMessageBox.question(
            self, "Xóa tài khoản",
            f"Xóa {name} khỏi app? Lịch đăng của tài khoản này và hồ sơ Chrome đã đăng nhập cũng bị xóa. "
            "Tài khoản trên nền tảng không bị ảnh hưởng.",
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.service.delete_account(int(account_id))
            self.refresh_data()
            self.notify(f"Đã xóa tài khoản {name}.")
        except Exception as exc:
            QMessageBox.warning(self, "Chưa thể xóa tài khoản", str(exc))

    def _delete_selected(self) -> None:
        ids = self._selected_post_ids()
        if not ids:
            QMessageBox.information(self, "Chọn lịch", "Chọn một hoặc nhiều lịch trước.")
            return
        try:
            for post_id in ids:
                self.service.delete_planned_post(post_id)
            self.refresh_data()
        except Exception as exc:
            QMessageBox.warning(self, "Không xóa được lịch", str(exc))

    def _selected_post_ids(self) -> list[int]:
        ids = []
        for row in sorted({item.row() for item in self.schedule_table.selectedItems()}):
            cell = self.schedule_table.item(row, 0)
            if cell is not None:
                ids.append(int(cell.data(Qt.ItemDataRole.UserRole)))
        return ids

    def _delete_media(self, media_id: int, name: str) -> None:
        answer = QMessageBox.question(
            self, "Xóa video",
            f"Xóa {name} khỏi app? Các lịch của video này cũng bị xóa, file gốc trên máy giữ nguyên.")
        if answer != QMessageBox.StandardButton.Yes:
            return
        try:
            self.service.delete_media(int(media_id))
            self.refresh_data()
            self.notify(f"Đã xóa video {name}.")
        except Exception as exc:
            QMessageBox.warning(self, "Không xóa được video", str(exc))

    def _edit_manual_captions(self) -> None:
        mode = str(self.caption_mode_combo.currentData() or "shared")
        if mode == "shared":
            QMessageBox.information(self, "Caption chung", "Đang ở chế độ caption chung — nhập ở ô Caption. Chọn 'Caption từng video' hoặc 'Caption từng tài khoản' để nhập riêng.")
            return
        if mode == "per_video":
            items = [(int(self.media_table.item(r, 0).data(Qt.ItemDataRole.UserRole)),
                      self.media_table.item(r, 2).text())
                     for r in range(self.media_table.rowCount())
                     if self.media_table.item(r, 0).checkState() == Qt.CheckState.Checked]
            title = "Caption cho từng video"
        else:
            names = {a.id: a.display_name for a in self.accounts}
            items = [(aid, names.get(aid, str(aid))) for aid in self._checked_account_ids()]
            title = "Caption cho từng tài khoản"
        if not items:
            QMessageBox.information(self, title, "Tick video/tài khoản trước rồi nhập caption riêng.")
            return
        dialog = QDialog(self)
        dialog.setWindowTitle(title)
        dialog.setMinimumWidth(560)
        lay = QVBoxLayout(dialog)
        fields: dict[int, QPlainTextEdit] = {}
        for key, label in items:
            lay.addWidget(QLabel(label))
            field = QPlainTextEdit(self._manual_captions[mode].get(key, ""))
            field.setPlaceholderText("Caption riêng (để trống thì dùng caption chung)")
            field.setMaximumHeight(56)
            fields[key] = field
            lay.addWidget(field)
        buttons = QHBoxLayout()
        save = QPushButton("Lưu caption")
        save.setObjectName("Primary")
        save.clicked.connect(dialog.accept)
        cancel = QPushButton("Hủy")
        cancel.clicked.connect(dialog.reject)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        lay.addLayout(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            for key, field in fields.items():
                text = field.toPlainText().strip()
                if text:
                    self._manual_captions[mode][key] = text
                else:
                    self._manual_captions[mode].pop(key, None)
            self.notify(f"Đã lưu caption riêng cho {len(self._manual_captions[mode])} mục.")

    def _make_schedule(self) -> None:
        account_ids = self._checked_account_ids()
        account_id = account_ids[0] if account_ids else None
        selected = [
            self.media_table.item(row, 0)
            for row in range(self.media_table.rowCount())
            if self.media_table.item(row, 0).checkState() == Qt.CheckState.Checked
        ]
        media_ids = [int(item.data(Qt.ItemDataRole.UserRole)) for item in selected]
        if not account_ids:
            QMessageBox.warning(self, "Chưa chọn tài khoản", "Tick ít nhất một tài khoản đăng ở Bước 3.")
            return
        start = self.start_date.date().toPython()
        end = self.end_date.date().toPython()
        qtime = self.post_time.time()
        try:
            created = skipped = 0
            caption_mode = str(self.caption_mode_combo.currentData() or "shared")
            for aid in account_ids:
                account_caption = (
                    self._manual_captions["per_account"].get(int(aid))
                    if caption_mode == "per_account" else None
                ) or self.caption.toPlainText()
                c, s = self.service.schedule(
                    media_ids, int(aid), start, end, time(qtime.hour(), qtime.minute()),
                    account_caption, privacy=str(self.privacy_combo.currentData() or "everyone"),
                    caption_by_media=(self._manual_captions["per_video"] if caption_mode == "per_video" else None),
                    pre_upload_mode=str(self.pre_upload_combo.currentData() or "auto"),
                    pre_upload_minutes=int(self.pre_upload_minutes.value()),
                )
                created += c
                skipped += s
            self.refresh_data()
            QMessageBox.information(
                self, "Đã xếp lịch",
                f"Đã xếp {created} lịch cho {len(account_ids)} tài khoản; bỏ qua {skipped} lịch đã tồn tại.")
        except Exception as exc:
            QMessageBox.warning(self, "Không tạo được lịch", str(exc))

    def _suggest_with_muse(self) -> None:
        _ids = self._checked_account_ids()
        account_id = _ids[0] if _ids else self.account_combo.currentData()
        selected_ids = [
            int(item.data(Qt.ItemDataRole.UserRole))
            for row in range(self.media_table.rowCount())
            if (item := self.media_table.item(row, 0)) is not None
            and item.checkState() == Qt.CheckState.Checked
        ]
        if account_id is None:
            QMessageBox.warning(self, "Chưa chọn tài khoản", "Kết nối và chọn tài khoản đích trước khi tạo lịch.")
            return
        if not selected_ids:
            QMessageBox.warning(self, "Chưa chọn video", "Chọn ít nhất một video để gửi Muse phân tích.")
            return
        if self.ctx.config.use_mock_muse:
            QMessageBox.information(self, "Muse đang ở chế độ giả lập", "Tắt USE_MOCK_MUSE và đăng nhập tài khoản Muse để phân tích video thật.")
            return
        selected_set = set(selected_ids)
        assets = [asset for asset in self.media if asset.id in selected_set]
        self.muse_caption_button.setEnabled(False)
        self.muse_caption_button.setText("Muse đang phân tích…")

        async def work():
            suggestions = []
            for asset in assets:
                lease = await self.ctx.pool.acquire_account(allow_zero_credits=True)
                if lease is None:
                    raise RuntimeError("Không có tài khoản Muse đã đăng nhập để phân tích video.")
                try:
                    answer = await self.ctx.client.analyze_video_for_caption(
                        lease.account, asset.file_path, asset.file_name
                    )
                finally:
                    await lease.release()
                text = answer.strip()
                if text.startswith("```"):
                    text = text.split("\n", 1)[-1].rsplit("```", 1)[0].strip()
                start, end = text.find("{"), text.rfind("}")
                if start < 0 or end <= start:
                    raise ValueError(f"Muse trả về nội dung không đúng JSON cho {asset.file_name}: {answer[:300]}")
                suggestion = json.loads(text[start:end + 1])
                suggestion["media_id"] = int(asset.id)
                suggestions.append(suggestion)
            return suggestions

        def done(suggestions):
            self.muse_caption_button.setEnabled(True)
            self.muse_caption_button.setText("Muse gợi ý caption + giờ")
            try:
                # Each clip keeps its own Muse caption (never one shared
                # caption for many clips), for every ticked account.
                seen_captions: set[str] = set()
                for suggestion in suggestions:
                    caption_text = str(suggestion.get("caption", "")).strip()
                    if caption_text in seen_captions:
                        caption_text = f"{caption_text} ✨"
                    seen_captions.add(caption_text)
                    suggestion["caption"] = caption_text
                existing_post_ids = {post.id for post in self.posts if post.id is not None}
                account_ids = self._checked_account_ids() or [int(account_id)]
                created = skipped = 0
                for aid in account_ids:
                    c, s = self.service.schedule_suggestions(
                        suggestions, int(aid),
                        privacy=str(self.privacy_combo.currentData() or "everyone"),
                    )
                    created += c
                    skipped += s
                self.refresh_data()
                media_ids = {int(item["media_id"]) for item in suggestions}
                post_ids = [
                    post.id for post in self.posts
                    if post.id is not None and post.account_id in account_ids
                    and post.id not in existing_post_ids and post.media_id in media_ids and post.status == "planned"
                ]
                QMessageBox.information(
                    self, "Đã tạo lịch từ Muse",
                    f"Đã tạo {created} lịch, mỗi clip một caption riêng theo giờ Muse gợi ý; "
                    f"bỏ qua {skipped} lịch đã tồn tại.",
                )
                if post_ids:
                    self._send_post_ids(post_ids)
            except Exception as exc:
                QMessageBox.warning(self, "Muse đã phân tích nhưng chưa tạo lịch", str(exc))

        self.runner.submit(
            work(), on_success=done,
            on_error=lambda exc: (
                self.muse_caption_button.setEnabled(True),
                self.muse_caption_button.setText("Muse gợi ý caption + giờ"),
                QMessageBox.warning(self, "Không phân tích được video", str(exc)),
            ),
        )

    def _publish_due_browser_posts(self) -> None:
        if self._publishing_browser:
            return
        try:
            due_ids = self.service.due_browser_posts()
        except Exception:
            return
        if not due_ids:
            return
        self._publishing_browser = True
        self.notify(f"Đến giờ đăng {len(due_ids)} bài — đang mở Chrome tự đăng song song…")
        semaphore = asyncio.Semaphore(max(1, self.max_windows_spin.value()))

        async def one(post_id):
            async with semaphore:
                try:
                    await self.service.publish_scheduled_browser(post_id, locate_chrome())
                    return True
                except Exception:
                    return False

        async def work():
            return list(await asyncio.gather(*(one(post_id) for post_id in due_ids)))

        def done(results):
            self._publishing_browser = False
            self.refresh_data()
            self.notify(f"Đăng tự động xong {sum(results)}/{len(results)} bài đến giờ.")

        self.runner.submit(
            work(), on_success=done,
            on_error=lambda _exc: setattr(self, "_publishing_browser", False),
        )

    def _send_selected(self) -> None:
        self._send_post_ids(self._selected_post_ids())

    def _send_all(self) -> None:
        ids = [post.id for post in self.posts if post.status == "planned" and post.id is not None]
        self._send_post_ids(ids)

    def _send_post_ids(self, ids: list[int]) -> None:
        if not ids:
            QMessageBox.information(self, "Chọn lịch", "Chọn một hoặc nhiều dòng đang chờ gửi.")
            return
        posts_by_id = {post.id: post for post in self.posts}
        ids = [post_id for post_id in ids if post_id in posts_by_id and posts_by_id[post_id].status == "planned"]
        if not ids:
            QMessageBox.information(self, "Không có lịch chờ", "Chỉ gửi được dòng có trạng thái Chờ gửi.")
            return
        self.send_button.setEnabled(False)
        self.send_all_button.setEnabled(False)

        accounts_by_id = {item.id: item for item in self.accounts}
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        semaphore = asyncio.Semaphore(max(1, self.max_windows_spin.value()))

        async def one(post_id):
            post = posts_by_id[post_id]
            account = accounts_by_id.get(post.account_id)
            try:
                if account is not None and account.platform != "facebook_page":
                    if post.scheduled_at > now:
                        return (post_id, True, "Đã hẹn giờ — app sẽ tự mở Chrome đăng đúng giờ (giữ app đang chạy).")
                    async with semaphore:
                        result = await self.service.publish_scheduled_browser(post_id, locate_chrome())
                    return (post_id, True, result)
                result = await asyncio.to_thread(self.service.publish_scheduled, post_id)
                return (post_id, True, result)
            except Exception as exc:
                return (post_id, False, str(exc))

        async def work():
            # Nhiều tài khoản chạy song song, mỗi tài khoản một cửa sổ Chrome riêng.
            return list(await asyncio.gather(*(one(post_id) for post_id in ids)))

        def done(results):
            self.refresh_data()
            success = sum(1 for _, ok, _ in results if ok)
            errors = [message for _, ok, message in results if not ok]
            text = f"Đã xử lý {success}/{len(results)} lịch."
            if errors:
                text += "\n\n" + "\n".join(errors[:3])
            QMessageBox.information(self, "Kết quả gửi lịch", text)

        self.runner.submit(
            work(), on_success=done,
            on_error=lambda exc: (
                self.send_button.setEnabled(True), self.send_all_button.setEnabled(True),
                QMessageBox.warning(self, "Lỗi gửi lịch", str(exc)),
            ),
        )
