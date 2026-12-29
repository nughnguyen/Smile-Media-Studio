from __future__ import annotations

import os
from pathlib import Path
import shutil
from uuid import uuid4

from PySide6.QtCore import Qt, QProcess
from PySide6.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMessageBox, QPushButton, QVBoxLayout, QWidget,
)
from sqlmodel import select

from core.context import StudioContext
from core.database import Account
from ui_desktop.theme import studio_stylesheet, apply_studio_theme
from ui_desktop.design_tokens import BORDER, MUTED, SURFACE, TEXT


def locate_chrome() -> Path | None:
    candidates: list[Path] = []
    candidates.extend([
        Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        Path.home() / "Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    ])
    for env_name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA"):
        root = os.environ.get(env_name)
        if root:
            candidates.append(Path(root) / "Google/Chrome/Application/chrome.exe")
    for executable in ("chrome", "chrome.exe", "google-chrome", "chromium", "chromium-browser"):
        found = shutil.which(executable)
        if found:
            candidates.insert(0, Path(found))
    return next((candidate for candidate in candidates if candidate.is_file()), None)


class MuseProfilesDialog(QDialog):
    """Create/select an isolated real Chrome profile; the customer completes Muse sign-in themselves."""

    def __init__(self, ctx: StudioContext, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.ctx = ctx
        self.setWindowTitle("Tài khoản Muse · Smile Media Studio")
        self.setMinimumWidth(510)
        self.setStyleSheet(studio_stylesheet())
        root = QVBoxLayout(self); root.setContentsMargins(20, 20, 20, 20); root.setSpacing(12)
        title = QLabel("Thêm hoặc mở tài khoản Muse"); title.setObjectName("PageTitle"); title.setStyleSheet("font-size:20px;font-weight:800")
        intro = QLabel("Mỗi tài khoản dùng một hồ sơ Chrome riêng. Chrome sẽ mở Muse.ai; bạn tự đăng nhập trực tiếp trên trang Muse. App không hỏi hay lưu mật khẩu.")
        intro.setWordWrap(True); intro.setObjectName("PageSubtitle")
        root.addWidget(title); root.addWidget(intro)
        card = QFrame(); card.setObjectName("Card"); form = QVBoxLayout(card); form.setContentsMargins(16, 15, 16, 15); form.setSpacing(9)
        self.existing_profiles = QComboBox()
        self.existing_profiles.addItem("Chọn hồ sơ đã lưu", "")
        with self.ctx.db.session() as session:
            saved_accounts = session.exec(select(Account).order_by(Account.email)).all()
        for account in saved_accounts:
            self.existing_profiles.addItem(account.email, account.email)
        self.existing_profiles.currentIndexChanged.connect(self._select_existing_profile)
        saved_label = QLabel("Hồ sơ đã lưu"); saved_label.setObjectName("FieldLabel")
        form.addWidget(saved_label); form.addWidget(self.existing_profiles)
        self.email = QLineEdit(); self.email.setPlaceholderText("Email hoặc tên nhận biết tài khoản")
        email_label = QLabel("Tài khoản Muse"); email_label.setObjectName("FieldLabel")
        form.addWidget(email_label); form.addWidget(self.email); root.addWidget(card)
        warning = QLabel("Nếu Muse hiện captcha, giới hạn hoặc lỗi khu vực, hãy dừng và xử lý thủ công. Không tự động vượt captcha.")
        warning.setWordWrap(True); warning.setStyleSheet(f"color:{TEXT};background:{SURFACE};border:1px solid {BORDER};border-radius:8px;padding:10px")
        root.addWidget(warning)
        buttons = QHBoxLayout(); buttons.addStretch()
        close = QPushButton("Đóng"); close.clicked.connect(self.reject)
        self.open_button = QPushButton("Mở hồ sơ Chrome riêng"); self.open_button.setObjectName("Primary"); self.open_button.clicked.connect(self._open_profile)
        buttons.addWidget(close); buttons.addWidget(self.open_button); root.addLayout(buttons)
        self._chrome = locate_chrome()
        if self._chrome is None:
            self.open_button.setEnabled(False)
            intro.setText(intro.text() + "\nKhông tìm thấy Chrome trên máy này.")
        apply_studio_theme(self)

    def _select_existing_profile(self, index: int) -> None:
        email = str(self.existing_profiles.itemData(index) or "")
        if email:
            self.email.setText(email)

    def _open_profile(self) -> None:
        email = self.email.text().strip().lower()
        if not email or len(email) > 254:
            QMessageBox.warning(self, "Thiếu tên tài khoản", "Nhập email hoặc tên nhận biết tài khoản Muse."); return
        assert self._chrome is not None
        with self.ctx.db.session() as session:
            account = session.exec(select(Account).where(Account.email == email)).first()
            if account is None:
                profile_dir = self.ctx.config.profiles_dir / f"smile_{uuid4().hex}"
                profile_dir.mkdir(parents=True, exist_ok=True)
                account = Account(
                    email=email,
                    profile_dir=str(profile_dir),
                    browser_executable=str(self._chrome),
                    status="ready",
                    credits_remaining=self.ctx.config.muse.default_credits_per_account,
                    credits_limit=self.ctx.config.muse.default_credits_per_account,
                )
                session.add(account); session.commit(); session.refresh(account)
            else:
                if account.profile_dir:
                    profile_dir = Path(account.profile_dir)
                    if not profile_dir.is_absolute():
                        profile_dir = self.ctx.config.resolve_path(profile_dir)
                else:
                    profile_dir = self.ctx.config.profiles_dir / f"smile_{account.id}"
                    profile_dir.mkdir(parents=True, exist_ok=True)
                account.profile_dir = str(profile_dir)
                account.browser_executable = str(self._chrome)
                session.add(account); session.commit()
        args = [f"--user-data-dir={profile_dir}", "--no-first-run", "--new-window", "https://muse.ai"]
        launched = QProcess.startDetached(str(self._chrome), args)
        if isinstance(launched, tuple):
            launched = launched[0]
        if not launched:
            QMessageBox.critical(self, "Không mở được Chrome", "Chrome không khởi chạy được với hồ sơ riêng này."); return
        QMessageBox.information(self, "Chrome đã mở", "Đăng nhập Muse trực tiếp trong cửa sổ Chrome. Sau khi đăng nhập xong, đóng cửa sổ rồi quay lại Smile Media Studio.")
        self.accept()
