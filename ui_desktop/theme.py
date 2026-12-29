from __future__ import annotations

from pathlib import Path

import cv2
from PySide6.QtCore import Qt
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QComboBox, QLabel, QPushButton, QSizePolicy, QTableWidget, QWidget


BACKGROUND = "#F4F6FA"
SURFACE = "#FFFFFF"
INPUT = "#FFFFFF"
TEXT = "#16181D"
MUTED = "#4B5565"
BORDER = "#DFE4EC"
CONTROL_BORDER = "#B9C2D0"
PRIMARY = "#1D4ED8"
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
    font-family: "Segoe UI Variable Text", "Segoe UI", Inter, "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
}}
QMainWindow, QDialog {{ background: {BACKGROUND}; }}
QFrame#SidebarRail {{ background: {SURFACE}; border-right: 1px solid {BORDER}; }}
QFrame#TopHeader, QFrame#WorkspacePage {{ background: {BACKGROUND}; border: none; }}
QFrame#Card, QFrame#KpiCard, QFrame#SubCard, QFrame#StepConnect,
QFrame#StepVideos, QFrame#StepPlan, QFrame#SchedulePanel {{
    background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 12px;
}}
QFrame#HardwareNotice {{ background: {WARNING_BG}; border: 1px solid #E8D9A8; border-radius: 8px; }}
QLabel#BrandLogo {{ background: {PRIMARY}; border-radius: 10px; }}
QLabel#BrandName {{ color: {TEXT}; font-size: 15px; font-weight: 800; }}
QLabel#BrandSub {{ color: {PRIMARY}; font-size: 11px; font-weight: 700; }}
QLabel#NavSection {{ color: {MUTED}; font-size: 11px; font-weight: 800; padding-left: 4px; }}
QLabel#HardwareTitle {{ color: {MUTED}; font-size: 11px; font-weight: 800; }}
QLabel#HardwareValue {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
QLabel#PageTitleSmall {{ color: {TEXT}; font-size: 20px; font-weight: 800; }}
QLabel#EmptyState {{ color: {MUTED}; background: #F8FAFC; border: 1.5px dashed {CONTROL_BORDER}; border-radius: 10px; padding: 18px; font-size: 13px; }}
QLabel#StepBadge {{ background: {PRIMARY}; color: #FFFFFF; border-radius: 9px; padding: 2px 8px; font-size: 12px; font-weight: 800; }}
QLabel#VpnNotice {{ background: {WARNING_BG}; color: #6B5300; border: 1px solid #E8D9A8; border-radius: 9px; padding: 8px 12px; font-weight: 600; }}
QPushButton#ModeBtn {{ background: transparent; color: {MUTED}; border: 1px solid transparent; border-radius: 8px; padding: 6px 4px; font-size: 13px; font-weight: 600; }}
QPushButton#ModeBtn:hover {{ background: #EEF2FA; color: {TEXT}; }}
QPushButton#ModeBtn:checked {{ background: {PRIMARY}; color: #FFFFFF; border-color: {PRIMARY}; font-weight: 700; }}
QLabel#InfoPanel {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 8px; padding: 10px; }}
QLabel#LicenseStatus[ok="true"] {{ color: #276749; }}
QLabel#LicenseStatus[ok="false"] {{ color: #A33131; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#PageTitle {{ color: {TEXT}; font-size: 23px; font-weight: 800; }}
QLabel#SectionTitle {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
QLabel#PageSubtitle, QLabel#MutedText, QLabel#QueueSubtitle {{ color: {MUTED}; font-size: 13px; }}
QLabel#FieldLabel {{ color: {MUTED}; font-size: 12px; font-weight: 700; }}
QLabel#NavTitle {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}
QLabel#NavSubtitle {{ color: {MUTED}; font-size: 12px; }}
QLabel#MetricTitle {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
QLabel#MetricValue {{ color: {TEXT}; font-size: 24px; font-weight: 800; }}
QLabel#MetricIcon {{ color: {PRIMARY}; background: {BACKGROUND}; border-radius: 6px; }}
QLabel#StatusBadge {{ color: {MUTED}; background: #EEF1F6; border: 1px solid {BORDER}; border-radius: 9px; padding: 3px 9px; font-size: 12px; font-weight: 600; }}
QLabel#StatusBadge[tone="green"] {{ color: #166534; background: #E7F6EC; border-color: #BFE6CC; }}
QLabel#StatusBadge[tone="red"] {{ color: #9B2226; background: #FDECEC; border-color: #F5C6C6; }}
QLabel#StatusBadge[tone="amber"] {{ color: #7A5200; background: #FFF4D6; border-color: #EBD9A0; }}
QLabel#StatusBadge[tone="blue"], QLabel#StatusBadge[tone="teal"], QLabel#StatusBadge[tone="indigo"], QLabel#StatusBadge[tone="purple"] {{ color: {PRIMARY}; background: #E8EFFF; border-color: #C3D4FB; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDateEdit, QTimeEdit,
QSpinBox, QDoubleSpinBox {{
    background: {INPUT}; color: {TEXT}; border: 1px solid {CONTROL_BORDER};
    border-radius: 9px; padding: 7px 11px; min-height: 24px;
    selection-background-color: #DCE6FF; selection-color: {TEXT};
}}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover, QComboBox:hover,
QDateEdit:hover, QTimeEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {PRIMARY}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
QDateEdit:focus, QTimeEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 2px solid {PRIMARY}; padding: 6px 10px; }}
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
QPushButton, QToolButton {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER}; border-radius: 9px; padding: 7px 13px; min-height: 24px; font-weight: 600; }}
QPushButton:hover, QToolButton:hover {{ background: #F7F8FA; border-color: #AEB5C0; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {PRIMARY}; padding: 6px 12px; }}
QPushButton:pressed, QToolButton:pressed {{ background: #E9EDF5; }}
QPushButton:disabled, QToolButton:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QPushButton#Primary {{ background: {PRIMARY}; color: {SURFACE}; border-color: {PRIMARY}; }}
QPushButton#Primary:hover {{ background: #1E40AF; color: {SURFACE}; }}
QPushButton#Primary:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QPushButton#BtnWarning, QPushButton#BtnDanger, QPushButton#BtnSecondary,
QPushButton#BtnGhost, QPushButton#BtnSuccess, QPushButton#BtnTeal {{ background: {SURFACE}; color: {TEXT}; border-color: {CONTROL_BORDER}; }}
QPushButton#BtnWarning:disabled, QPushButton#BtnDanger:disabled,
QPushButton#BtnSecondary:disabled, QPushButton#BtnGhost:disabled,
QPushButton#BtnSuccess:disabled, QPushButton#BtnTeal:disabled {{
    background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER};
}}
QPushButton#BtnNav {{ background: transparent; color: {TEXT}; border: 1px solid transparent; border-radius: 10px; text-align: left; padding: 4px 6px; }}
QPushButton#BtnNav:hover {{ background: #F1F5FB; }}
QPushButton#BtnNav:checked {{ background: #E8EFFF; border-color: #C3D4FB; }}
QPushButton#IngredientPicker {{ text-align: left; font-size: 13px; }}
QPushButton#IngredientPicker[hasSelection="true"] {{ border-color: {PRIMARY}; font-weight: 600; }}
QTableWidget, QTableView, QTreeWidget, QTreeView, QListWidget {{
    background: {SURFACE}; alternate-background-color: #FAFBFC; color: {TEXT};
    border: 1px solid {BORDER}; border-radius: 8px; gridline-color: {BORDER};
    selection-background-color: #EAF0FF; selection-color: {TEXT}; outline: none;
}}
QTableWidget::item, QTableView::item, QTreeWidget::item, QListWidget::item {{ padding: 7px 9px; }}
QHeaderView::section {{ background: #F8FAFC; color: {MUTED}; font-size: 12px; font-weight: 700; padding: 9px 8px; border: none; border-bottom: 1px solid {BORDER}; }}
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
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: #B9C2D0; border-radius: 5px; min-height: 32px; min-width: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QStatusBar {{ background: {SURFACE}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QMessageBox {{ background: {SURFACE}; color: {TEXT}; }}
"""


def apply_studio_theme(root: QWidget) -> None:
    """Apply the shared light QSS.

    Legacy per-widget inline styles come from the old dark theme, so they are
    cleared here; anything that must survive belongs in the QSS above under
    an object name (BrandLogo, StepBadge, ModeBtn, ...).
    """
    no_wrap = {"NavTitle", "NavSubtitle", "StatusBadge", "StepBadge",
               "BrandName", "BrandSub", "MetricTitle", "MetricValue",
               "SectionTitle", "PageTitle", "PageTitleSmall", "FieldLabel", "QueueSubtitle"}
    for widget in root.findChildren(QWidget):
        widget.setGraphicsEffect(None)
        if widget.styleSheet():
            widget.setStyleSheet("")
        # Long labels/inputs/tables must shrink to the window instead of
        # forcing the whole page wider than the viewport (1366px laptops).
        if isinstance(widget, QLabel):
            if widget.objectName() not in no_wrap and widget.pixmap().isNull():
                widget.setWordWrap(True)
            widget.setMinimumWidth(0)
        elif isinstance(widget, QComboBox):
            widget.setMinimumContentsLength(12)
            widget.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
        elif isinstance(widget, QPushButton):
            widget.setMinimumWidth(0)
        elif isinstance(widget, QTableWidget):
            widget.setMinimumWidth(0)
            widget.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Expanding
            )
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
