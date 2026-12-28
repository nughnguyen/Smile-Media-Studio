from __future__ import annotations

from pathlib import Path

import cv2
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QLabel, QWidget


BACKGROUND = "#F6F7F9"
SURFACE = "#FFFFFF"
INPUT = "#FFFFFF"
TEXT = "#16181D"
MUTED = "#5B6270"
BORDER = "#E2E5EA"
CONTROL_BORDER = "#C9CED6"
PRIMARY = "#2456D6"
DISABLED_BG = "#F1F2F4"
DISABLED_TEXT = "#6B7280"
WARNING_BG = "#FFF6DB"

# Compatibility names used by older view modules. They resolve to this theme.
ACCENT = PRIMARY
ACCENT_TEXT = SURFACE
ACCENT_YELLOW = WARNING_BG
ACCENT_PINK = BACKGROUND
ACCENT_GREEN = BACKGROUND


STUDIO_STYLESHEET = f"""
QWidget {{
    background: {BACKGROUND}; color: {TEXT};
    font-family: "Segoe UI"; font-size: 14px;
}}
QMainWindow, QDialog {{ background: {BACKGROUND}; }}
QFrame#SidebarRail {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QFrame#TopHeader, QFrame#WorkspacePage {{ background: {BACKGROUND}; border: none; }}
QFrame#Card, QFrame#KpiCard, QFrame#SubCard, QFrame#StepConnect,
QFrame#StepVideos, QFrame#StepPlan, QFrame#SchedulePanel {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 12px;
}}
QFrame#HardwareNotice {{ background: {WARNING_BG}; border: 1px solid #E8D9A8; border-radius: 8px; }}
QLabel#InfoPanel {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 10px; }}
QLabel#LicenseStatus[ok="true"] {{ color: #276749; }}
QLabel#LicenseStatus[ok="false"] {{ color: #A33131; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#PageTitle {{ color: {TEXT}; font-size: 24px; font-weight: 700; }}
QLabel#SectionTitle {{ color: {TEXT}; font-size: 16px; font-weight: 650; }}
QLabel#PageSubtitle, QLabel#FieldLabel, QLabel#MutedText {{ color: {MUTED}; }}
QLabel#NavTitle {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}
QLabel#NavSubtitle {{ color: {MUTED}; font-size: 12px; }}
QLabel#MetricTitle {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
QLabel#MetricValue {{ color: {TEXT}; font-size: 21px; font-weight: 700; }}
QLabel#MetricIcon {{ color: {PRIMARY}; background: {BACKGROUND}; border-radius: 6px; }}
QLabel#StatusBadge {{ color: {MUTED}; background: transparent; border: none; padding: 2px 6px; font-size: 12px; }}
QLabel#StatusBadge[tone="green"] {{ color: #276749; }}
QLabel#StatusBadge[tone="red"] {{ color: #A33131; }}
QLabel#StatusBadge[tone="amber"] {{ color: #805B00; }}
QLabel#StatusBadge[tone="blue"], QLabel#StatusBadge[tone="teal"] {{ color: {PRIMARY}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDateEdit, QTimeEdit,
QSpinBox, QDoubleSpinBox {{
    background: {INPUT}; color: {TEXT}; border: 1px solid {CONTROL_BORDER};
    border-radius: 8px; padding: 8px 10px; min-height: 22px;
    selection-background-color: #DCE6FF; selection-color: {TEXT};
}}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover, QComboBox:hover,
QDateEdit:hover, QTimeEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {PRIMARY}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
QDateEdit:focus, QTimeEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 1px solid {PRIMARY}; }}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled,
QDateEdit:disabled, QTimeEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER};
}}
QLineEdit::placeholder, QTextEdit::placeholder, QPlainTextEdit::placeholder {{ color: {MUTED}; }}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER}; outline: none; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 5px 8px; }}
QComboBox QAbstractItemView::item:selected {{ background: #EAF0FF; color: {TEXT}; }}
QCalendarWidget QWidget {{ background: {SURFACE}; color: {TEXT}; alternate-background-color: {BACKGROUND}; }}
QCalendarWidget QToolButton {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER}; border-radius: 6px; min-height: 30px; }}
QCalendarWidget QToolButton:hover {{ background: #EEF2FA; }}
QCalendarWidget QAbstractItemView:enabled {{ background: {SURFACE}; color: {TEXT}; selection-background-color: #DCE6FF; selection-color: {TEXT}; }}
QPushButton, QToolButton {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER}; border-radius: 8px; padding: 8px 12px; min-height: 22px; font-weight: 500; }}
QPushButton:hover, QToolButton:hover {{ background: #F7F8FA; border-color: #AEB5C0; }}
QPushButton:focus, QToolButton:focus {{ border-color: {PRIMARY}; }}
QPushButton:pressed, QToolButton:pressed {{ background: #E9EDF5; }}
QPushButton:disabled, QToolButton:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QPushButton#Primary {{ background: {PRIMARY}; color: {SURFACE}; border-color: {PRIMARY}; }}
QPushButton#Primary:hover {{ background: #1D49BB; color: {SURFACE}; }}
QPushButton#Primary:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QPushButton#BtnWarning, QPushButton#BtnDanger, QPushButton#BtnSecondary,
QPushButton#BtnGhost, QPushButton#BtnSuccess, QPushButton#BtnTeal {{ background: {SURFACE}; color: {TEXT}; border-color: {CONTROL_BORDER}; }}
QPushButton#BtnWarning:disabled, QPushButton#BtnDanger:disabled,
QPushButton#BtnSecondary:disabled, QPushButton#BtnGhost:disabled,
QPushButton#BtnSuccess:disabled, QPushButton#BtnTeal:disabled {{
    background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER};
}}
QPushButton#BtnNav {{ background: transparent; color: {TEXT}; border: 1px solid transparent; text-align: left; }}
QPushButton#BtnNav:hover, QPushButton#BtnNav:checked {{ background: #F3F5F9; border-color: {BORDER}; }}
QPushButton#IngredientPicker {{ text-align: left; font-size: 13px; }}
QPushButton#IngredientPicker[hasSelection="true"] {{ border-color: {PRIMARY}; font-weight: 600; }}
QTableWidget, QTableView, QTreeWidget, QTreeView, QListWidget {{
    background: {SURFACE}; alternate-background-color: #FAFBFC; color: {TEXT};
    border: 1px solid {BORDER}; border-radius: 8px; gridline-color: {BORDER};
    selection-background-color: #EAF0FF; selection-color: {TEXT}; outline: none;
}}
QTableWidget::item, QTableView::item, QTreeWidget::item, QListWidget::item {{ padding: 6px 8px; }}
QHeaderView::section {{ background: {SURFACE}; color: {MUTED}; font-weight: 600; padding: 8px; border: none; border-bottom: 1px solid {BORDER}; }}
QCheckBox, QRadioButton {{ color: {TEXT}; spacing: 8px; }}
QProgressBar {{ background: {DISABLED_BG}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 6px; text-align: center; min-height: 14px; }}
QProgressBar::chunk {{ background: {PRIMARY}; border-radius: 5px; }}
QTabWidget::pane {{ background: {BACKGROUND}; border: none; }}
QTabBar::tab {{ background: {SURFACE}; color: {MUTED}; padding: 8px 12px; border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {PRIMARY}; border-bottom-color: {PRIMARY}; }}
QMenuBar, QMenu {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; }}
QMenu::item:selected {{ background: #EAF0FF; color: {TEXT}; }}
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER}; padding: 5px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: #C9CED6; border-radius: 4px; min-height: 28px; min-width: 28px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QStatusBar {{ background: {SURFACE}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QMessageBox {{ background: {SURFACE}; color: {TEXT}; }}
"""


def apply_studio_theme(root: QWidget) -> None:
    """Apply the shared QSS and remove legacy per-widget paint effects/styles."""
    for widget in root.findChildren(QWidget):
        widget.setGraphicsEffect(None)
        if widget.styleSheet():
            widget.setStyleSheet("")
    root.setStyleSheet(STUDIO_STYLESHEET)


def make_badge(text: str, color: str = "slate") -> QLabel:
    label = QLabel(text)
    label.setAlignment(Qt.AlignmentFlag.AlignCenter)
    style_badge(label, text, color)
    return label


def style_badge(label: QLabel, text: str, color: str = "slate") -> None:
    label.setObjectName("StatusBadge")
    label.setProperty("tone", color)
    label.setText(text)


def load_image_pixmap(path: str | Path, width: int = 72, height: int = 72) -> QPixmap | None:
    image_path = Path(path)
    if not image_path.exists():
        return None
    pixmap = QPixmap(str(image_path))
    if pixmap.isNull():
        return None
    return pixmap.scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)


def extract_video_thumbnail_pixmap(video_path: str | Path, width: int = 240, height: int = 135) -> QPixmap | None:
    path = Path(video_path)
    if not path.exists():
        return None
    capture = cv2.VideoCapture(str(path))
    if not capture.isOpened():
        return None
    try:
        total_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        if total_frames > 4:
            capture.set(cv2.CAP_PROP_POS_FRAMES, float(total_frames // 2))
        ok, frame = capture.read()
        if not ok or frame is None:
            return None
        rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)
        height_px, width_px, channels = rgb.shape
        image = QImage(rgb.data, width_px, height_px, channels * width_px, QImage.Format.Format_RGB888).copy()
        return QPixmap.fromImage(image).scaled(width, height, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    finally:
        capture.release()
