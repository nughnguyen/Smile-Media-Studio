"""Compatibility re-export; the palette lives in :mod:`ui_desktop.theme`."""

from ui_desktop.theme import (
    ACCENT,
    ACCENT_GREEN,
    ACCENT_PINK,
    ACCENT_TEXT,
    ACCENT_YELLOW,
    BACKGROUND,
    BORDER,
    GREEN,
    INK,
    MINT,
    OUTLINE,
    SIDEBAR,
    CONTROL_BORDER,
    DISABLED_BG,
    DISABLED_TEXT,
    INPUT,
    MUTED,
    PRIMARY,
    SURFACE,
    TEXT,
    WARNING_BG,
)

__all__ = [name for name in globals() if name.isupper()]
