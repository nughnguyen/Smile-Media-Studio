from __future__ import annotations

from pathlib import Path

import cv2
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGraphicsDropShadowEffect,
    QLabel,
    QPushButton,
    QSizePolicy,
    QTableWidget,
    QWidget,
)


# Design tokens ported from GumballZ Kit (nughnguyen.github.io/GumballZ-Kit),
# light theme: lavender paper, deep ink, 2px ink borders, hard offset shadows,
# yellow/mint accents. Component shapes mirror the site's .btn/.panel/.badge/
# .nav-link/.segmented styles, translated to Qt QSS + drop-shadow effects.
BACKGROUND = "#F6F3FF"      # --paper
SIDEBAR = "#ECE7FA"         # --sidebar
SURFACE = "#FDFCFF"         # --surface
INPUT = "#FFFFFF"           # --input
TEXT = "#24233E"            # --ink
MUTED = "#57536D"           # --muted
BORDER = "#A29BB6"          # --rule
CONTROL_BORDER = "#A29BB6"
PRIMARY = "#FFD84D"         # --yellow (accent button)
INK = "#24233E"
MINT = "#A0EFC9"            # --gumballz-mint
GREEN = "#64E7A5"           # --green
OUTLINE = "#0649B8"         # --outline (focus)
DISABLED_BG = "#E9E4F5"
DISABLED_TEXT = "#7A7590"
WARNING_BG = "#FFF3B0"

# Compatibility names used by older view modules. They resolve to this theme.
ACCENT = INK
ACCENT_TEXT = INK
ACCENT_YELLOW = PRIMARY
ACCENT_PINK = BACKGROUND
ACCENT_GREEN = MINT


STUDIO_STYLESHEET = f"""
QWidget {{
    background: {BACKGROUND}; color: {TEXT};
    font-family: "Segoe UI Variable Text", "Segoe UI", Inter, "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
}}
QMainWindow, QDialog {{ background: {BACKGROUND}; }}
QFrame#SidebarRail {{ background: {SIDEBAR}; border-right: 2px solid {INK}; }}
QFrame#TopHeader {{ background: {SURFACE}; border: none; border-bottom: 2px solid {INK}; }}
QFrame#WorkspacePage {{ background: {BACKGROUND}; border: none; }}
QFrame#Card, QFrame#KpiCard, QFrame#StepConnect,
QFrame#StepVideos, QFrame#StepPlan, QFrame#SchedulePanel {{
    background: {SURFACE}; color: {TEXT}; border: 2px solid {INK}; border-radius: 8px;
}}
QFrame#SubCard {{
    background: {BACKGROUND}; color: {TEXT}; border: 2px solid {INK}; border-radius: 6px;
}}
QFrame#HardwareNotice {{ background: {WARNING_BG}; border: none; border-bottom: 2px solid {INK}; border-radius: 0; }}
QLabel#BrandLogo {{ background: {PRIMARY}; border: 2px solid {INK}; border-radius: 6px; }}
QLabel#BrandName {{ color: {TEXT}; font-size: 15px; font-weight: 800; }}
QLabel#BrandSub {{ color: {MUTED}; font-size: 11px; font-weight: 700; }}
QLabel#NavSection {{ color: {MUTED}; font-size: 11px; font-weight: 800; padding-left: 4px; }}
QLabel#HardwareTitle {{ color: {MUTED}; font-size: 11px; font-weight: 800; }}
QLabel#HardwareValue {{ color: {TEXT}; font-size: 12px; font-weight: 600; }}
QLabel#PageTitleSmall {{ color: {TEXT}; font-size: 20px; font-weight: 800; }}
QLabel#EmptyState {{ color: {MUTED}; background: {INPUT}; border: 2px dashed {BORDER}; border-radius: 7px; padding: 18px; font-size: 13px; }}
QLabel#StepBadge {{ background: {PRIMARY}; color: {INK}; border: 2px solid {INK}; border-radius: 4px; padding: 2px 8px; font-size: 12px; font-weight: 800; }}
QLabel#VpnNotice {{ background: {WARNING_BG}; color: {INK}; border: 2px solid {INK}; border-radius: 6px; padding: 8px 12px; font-weight: 700; }}
QPushButton#ModeBtn {{ background: transparent; color: {MUTED}; border: 2px solid transparent; border-radius: 4px; padding: 6px 4px; font-size: 13px; font-weight: 700; }}
QPushButton#ModeBtn:hover {{ background: {SIDEBAR}; color: {TEXT}; }}
QPushButton#ModeBtn:checked {{ background: {INK}; color: {BACKGROUND}; border-color: {INK}; font-weight: 800; }}
QLabel#InfoPanel {{ background: {INPUT}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 5px; padding: 10px; }}
QLabel#LicenseStatus[ok="true"] {{ color: #276749; }}
QLabel#LicenseStatus[ok="false"] {{ color: #A33131; }}
QLabel {{ color: {TEXT}; background: transparent; }}
QLabel#PageTitle {{ color: {TEXT}; font-size: 24px; font-weight: 900; }}
QLabel#SectionTitle {{ color: {TEXT}; font-size: 16px; font-weight: 700; }}
QLabel#PageSubtitle, QLabel#MutedText, QLabel#QueueSubtitle {{ color: {MUTED}; font-size: 13px; }}
QLabel#FieldLabel {{ color: {MUTED}; font-size: 12px; font-weight: 700; }}
QLabel#NavTitle {{ color: {TEXT}; font-size: 14px; font-weight: 600; }}
QLabel#NavSubtitle {{ color: {MUTED}; font-size: 12px; }}
QLabel#MetricTitle {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}
QLabel#MetricValue {{ color: {TEXT}; font-size: 24px; font-weight: 800; }}
QLabel#MetricIcon {{ color: {INK}; background: {MINT}; border: 1px solid {INK}; border-radius: 5px; }}
QLabel#StatusBadge {{ color: {INK}; background: #FFFCF3; border: 2px solid {INK}; border-radius: 4px; padding: 3px 8px; font-family: Consolas, "IBM Plex Mono", monospace; font-size: 11px; font-weight: 700; }}
QLabel#StatusBadge[tone="green"] {{ color: {INK}; background: {GREEN}; border-color: {INK}; }}
QLabel#StatusBadge[tone="red"] {{ color: {INK}; background: #FF8E83; border-color: {INK}; }}
QLabel#StatusBadge[tone="amber"] {{ color: {INK}; background: {PRIMARY}; border-color: {INK}; }}
QLabel#StatusBadge[tone="blue"], QLabel#StatusBadge[tone="teal"], QLabel#StatusBadge[tone="indigo"], QLabel#StatusBadge[tone="purple"] {{ color: {INK}; background: #A7C3FF; border-color: {INK}; }}
QLineEdit, QTextEdit, QPlainTextEdit, QComboBox, QDateEdit, QTimeEdit,
QSpinBox, QDoubleSpinBox {{
    background: {INPUT}; color: {TEXT}; border: 1px solid {CONTROL_BORDER};
    border-radius: 5px; padding: 7px 11px; min-height: 24px;
    selection-background-color: {PRIMARY}; selection-color: #141414;
}}
QLineEdit:hover, QTextEdit:hover, QPlainTextEdit:hover, QComboBox:hover,
QDateEdit:hover, QTimeEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{ border-color: {PRIMARY}; }}
QLineEdit:focus, QTextEdit:focus, QPlainTextEdit:focus, QComboBox:focus,
QDateEdit:focus, QTimeEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{ border: 2px solid {OUTLINE}; padding: 6px 10px; }}
QLineEdit:disabled, QTextEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled,
QDateEdit:disabled, QTimeEdit:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER};
}}
QLineEdit::placeholder, QTextEdit::placeholder, QPlainTextEdit::placeholder {{ color: {MUTED}; }}
QSpinBox::up-button, QSpinBox::down-button,
QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
QComboBox QAbstractItemView {{ background: {SURFACE}; color: {TEXT}; border: 2px solid {INK}; outline: none; padding: 4px; }}
QComboBox QAbstractItemView::item {{ min-height: 30px; padding: 5px 8px; }}
QComboBox QAbstractItemView::item:selected {{ background: {PRIMARY}; color: {INK}; }}
QCalendarWidget QWidget {{ background: {SURFACE}; color: {TEXT}; alternate-background-color: {BACKGROUND}; }}
QCalendarWidget QToolButton {{ background: {SURFACE}; color: {TEXT}; border: 1px solid {CONTROL_BORDER}; border-radius: 6px; min-height: 30px; }}
QCalendarWidget QToolButton:hover {{ background: #EEF2FA; }}
QCalendarWidget QAbstractItemView:enabled {{ background: {SURFACE}; color: {TEXT}; selection-background-color: #DCE6FF; selection-color: {TEXT}; }}
QPushButton, QToolButton {{ background: {SURFACE}; color: {TEXT}; border: 2px solid {INK}; border-radius: 5px; padding: 7px 13px; min-height: 24px; font-weight: 760; }}
QPushButton:hover, QToolButton:hover {{ background: {SIDEBAR}; }}
QPushButton:focus, QToolButton:focus {{ border: 2px solid {OUTLINE}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {SIDEBAR}; }}
QPushButton:disabled, QToolButton:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QPushButton#Primary {{ background: {PRIMARY}; color: #101010; border-color: {INK}; font-weight: 800; }}
QPushButton#Primary:hover {{ background: #FFE27A; color: #101010; }}
QPushButton#Primary:disabled {{ background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER}; }}
QPushButton#BtnSecondary, QPushButton#BtnGhost {{ background: {SURFACE}; color: {TEXT}; border-color: {INK}; }}
QPushButton#BtnSuccess, QPushButton#BtnTeal {{ background: {MINT}; color: {INK}; border-color: {INK}; font-weight: 800; }}
QPushButton#BtnSuccess:hover, QPushButton#BtnTeal:hover {{ background: {GREEN}; }}
QPushButton#BtnWarning {{ background: {PRIMARY}; color: #101010; border-color: {INK}; font-weight: 800; }}
QPushButton#BtnDanger {{ background: #FF8E83; color: {INK}; border-color: {INK}; font-weight: 800; }}
QPushButton#BtnWarning:disabled, QPushButton#BtnDanger:disabled,
QPushButton#BtnSecondary:disabled, QPushButton#BtnGhost:disabled,
QPushButton#BtnSuccess:disabled, QPushButton#BtnTeal:disabled {{
    background: {DISABLED_BG}; color: {DISABLED_TEXT}; border-color: {BORDER};
}}
QPushButton#BtnNav {{ background: transparent; color: {TEXT}; border: 2px solid transparent; border-radius: 5px; text-align: left; padding: 4px 6px; }}
QPushButton#BtnNav:hover {{ border-color: {BORDER}; background: transparent; }}
QPushButton#BtnNav:checked {{ background: {INK}; border-color: {INK}; }}

QPushButton#IngredientPicker {{ text-align: left; font-size: 13px; }}
QPushButton#IngredientPicker[hasSelection="true"] {{ background: {MINT}; font-weight: 800; }}
QTableWidget, QTableView, QTreeWidget, QTreeView, QListWidget {{
    background: {INPUT}; alternate-background-color: {BACKGROUND}; color: {TEXT};
    border: 1px solid {BORDER}; border-radius: 5px; gridline-color: {BORDER};
    selection-background-color: {PRIMARY}; selection-color: {INK}; outline: none;
}}
QTableWidget::item, QTableView::item, QTreeWidget::item, QListWidget::item {{ padding: 7px 9px; }}
QHeaderView::section {{ background: {SIDEBAR}; color: {TEXT}; font-family: Consolas, "IBM Plex Mono", monospace; font-size: 11px; font-weight: 700; padding: 9px 8px; border: none; border-bottom: 2px solid {INK}; }}
QCheckBox, QRadioButton {{ color: {TEXT}; spacing: 8px; }}
QProgressBar {{ background: {INPUT}; color: {TEXT}; border: 2px solid {INK}; border-radius: 5px; text-align: center; min-height: 14px; }}
QProgressBar::chunk {{ background: {GREEN}; border-radius: 3px; }}
QTabWidget::pane {{ background: {BACKGROUND}; border: none; }}
QTabBar::tab {{ background: {SURFACE}; color: {MUTED}; padding: 8px 12px; border: none; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom-color: {PRIMARY}; font-weight: 800; }}
QMenuBar, QMenu {{ background: {SURFACE}; color: {TEXT}; border: 2px solid {INK}; }}
QMenu::item:selected {{ background: {PRIMARY}; color: {INK}; }}
QToolTip {{ background: {SURFACE}; color: {TEXT}; border: 2px solid {INK}; border-radius: 4px; padding: 5px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: 11px; margin: 2px; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 5px; min-height: 32px; min-width: 32px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
QStatusBar {{ background: {SIDEBAR}; color: {MUTED}; border-top: 2px solid {INK}; font-family: Consolas, "IBM Plex Mono", monospace; font-size: 12px; }}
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
    shadow_names = {
        "Card", "KpiCard", "StepConnect", "StepVideos", "StepPlan",
        "SchedulePanel", "Primary", "BtnSuccess", "BtnTeal", "BtnWarning",
        "StatusBadge", "StepBadge", "BrandLogo",
    }
    for widget in root.findChildren(QWidget):
        # GumballZ Kit hard shadow: box-shadow: 2px 2px 0 var(--ink).
        # Qt QSS has no box-shadow, so use a zero-blur drop shadow effect.
        if widget.objectName() in shadow_names:
            shadow = QGraphicsDropShadowEffect(widget)
            shadow.setOffset(2, 2)
            shadow.setBlurRadius(0)
            shadow.setColor(QColor(INK))
            widget.setGraphicsEffect(shadow)
        else:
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
    for widget in root.findChildren(QPushButton):
        if widget.objectName() != "BtnNav":
            continue
        active = widget.isChecked()
        for label in widget.findChildren(QLabel):
            if label.objectName() == "NavTitle":
                label.setStyleSheet(f"color: {BACKGROUND if active else TEXT};")
            elif label.objectName() == "NavSubtitle":
                label.setStyleSheet(f"color: {MINT if active else MUTED};")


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
