"""Charte graphique « Blanc & Beige Sable » : palette, polices et feuille de style Qt."""

from __future__ import annotations

import logging

from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication, QComboBox

from ..paths import assets_dir

log = logging.getLogger(__name__)

BG = "#FAF8F5"
PANEL = "#F3EFEA"
CARD = "#FFFFFF"
BORDER = "#E5DFD6"
TEXT = "#1F2421"
MUTED = "#6F6B64"
ACCENT = "#A8865A"
ACCENT_DARK = "#8A6B42"
ACCENT_SOFT = "#EFE6D8"
REC = "#D64541"
REC_DARK = "#B33631"
OK = "#3E8E5E"
WARN = "#D99A2B"
VIDEO_BG = "#16181A"
RADIUS = 10

UI_FONT = "Inter"
MONO_FONT = "JetBrains Mono"
UI_FALLBACK = "Segoe UI"
MONO_FALLBACK = "Consolas"

_resolved_families = {"ui": UI_FALLBACK, "mono": MONO_FALLBACK}


def load_fonts() -> tuple[str, str]:
    """Charge les polices embarquées (assets/fonts) ; repli sur Segoe UI / Consolas."""
    for font_file in (assets_dir() / "fonts").glob("*.ttf"):
        QFontDatabase.addApplicationFont(str(font_file))
    families = set(QFontDatabase.families())
    ui = UI_FONT if UI_FONT in families else UI_FALLBACK
    mono = MONO_FONT if MONO_FONT in families else MONO_FALLBACK
    _resolved_families.update(ui=ui, mono=mono)
    log.info("Polices : %s / %s", ui, mono)
    return ui, mono


def mono_font(size: int = 10, bold: bool = False) -> QFont:
    font = QFont(_resolved_families["mono"], size)
    font.setBold(bold)
    return font


def stylesheet(ui_font: str, mono: str) -> str:
    icons = (assets_dir() / "icons").as_posix()
    return f"""
* {{ font-family: "{ui_font}"; font-size: 10pt; color: {TEXT}; }}
QMainWindow, QWidget#Root {{ background: {BG}; }}
QWidget#Panel, QScrollArea#Panel > QWidget > QWidget {{ background: {PANEL}; }}
QScrollArea {{ border: none; background: transparent; }}
QFrame#Card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: {RADIUS}px; }}
QLabel {{ background: transparent; }}
QLabel#CardTitle {{ font-size: 11pt; font-weight: 600; }}
QLabel#Muted, QLabel#Hint {{ color: {MUTED}; }}
QLabel#Hint {{ font-size: 9pt; }}
QLabel#AppTitle {{ font-size: 14pt; font-weight: 700; }}
QLabel#Mono, QLabel#Metric {{ font-family: "{mono}"; }}
QLabel#Metric {{ font-size: 13pt; font-weight: 600; }}
QLabel#Pill {{ background: {ACCENT_SOFT}; border: 1px solid {BORDER}; border-radius: 9px; padding: 2px 10px;
              font-size: 9pt; }}
QLabel#PillOk {{ background: #E3F1E8; border: 1px solid #C5E0CF; border-radius: 9px; padding: 2px 10px;
                color: {OK}; font-size: 9pt; }}
QLabel#PillBad {{ background: #F8E3E2; border: 1px solid #EFC6C4; border-radius: 9px; padding: 2px 10px;
                 color: {REC_DARK}; font-size: 9pt; }}
QPushButton {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 8px; padding: 6px 12px; }}
QPushButton:hover {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; }}
QPushButton:pressed {{ background: #E6D9C4; }}
QPushButton:disabled {{ color: #B4AEA5; background: {PANEL}; }}
QPushButton:checked {{ background: {ACCENT_SOFT}; border-color: {ACCENT}; font-weight: 600; }}
QPushButton#Primary {{ background: {ACCENT}; border-color: {ACCENT_DARK}; color: white; font-weight: 600; }}
QPushButton#Primary:hover {{ background: {ACCENT_DARK}; }}
QPushButton#Primary:disabled {{ background: #CFC2AE; color: #F7F3EC; }}
QPushButton#Danger {{ color: {REC_DARK}; }}
QPushButton#NavButton {{ border: none; border-radius: 8px; padding: 7px 16px; background: transparent;
                        font-weight: 500; }}
QPushButton#NavButton:checked {{ background: {CARD}; border: 1px solid {BORDER}; font-weight: 600; }}
QPushButton#RecButton {{ background: {REC}; color: white; border: 3px solid #F2C9C7; border-radius: 34px;
                        font-size: 12pt; font-weight: 800; }}
QPushButton#RecButton:hover {{ background: {REC_DARK}; }}
QPushButton#RecButton[recording="true"] {{ background: {TEXT}; border-color: {REC}; }}
QPushButton#AccordionHeader {{ text-align: left; border: none; border-radius: 8px; padding: 9px 12px;
                              background: {CARD}; font-weight: 600; }}
QPushButton#AccordionHeader:hover {{ background: {ACCENT_SOFT}; }}
QPushButton#GuideBar {{ text-align: left; border: none; border-top: 1px solid {BORDER}; border-radius: 0;
                       padding: 9px 16px; background: {PANEL}; font-weight: 600; }}
QCheckBox {{ spacing: 8px; background: transparent; }}
QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid #CFC6B9; border-radius: 5px;
                       background: {CARD}; }}
QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}
QCheckBox::indicator:checked {{ background: {ACCENT}; border-color: {ACCENT_DARK};
                               image: url("{icons}/check.svg"); }}
QCheckBox:disabled {{ color: #B4AEA5; }}
QComboBox, QSpinBox, QDoubleSpinBox, QLineEdit {{ background: {CARD}; border: 1px solid {BORDER};
    border-radius: 7px; padding: 4px 8px; min-height: 22px; }}
QComboBox:hover, QSpinBox:hover, QDoubleSpinBox:hover, QLineEdit:focus {{ border-color: {ACCENT}; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: url("{icons}/chevron.svg"); width: 12px; height: 12px; }}
QComboBox QAbstractItemView {{ background: {CARD}; border: 1px solid {BORDER}; selection-background-color: {ACCENT_SOFT};
    selection-color: {TEXT}; outline: none; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ background: {ACCENT}; border-radius: 2px; }}
QSlider::handle:horizontal {{ width: 14px; height: 14px; margin: -6px 0; border-radius: 7px; background: {CARD};
    border: 2px solid {ACCENT}; }}
QProgressBar {{ background: {PANEL}; border: 1px solid {BORDER}; border-radius: 7px; height: 14px;
    text-align: center; font-family: "{mono}"; font-size: 9pt; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 6px; }}
QListWidget {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: {RADIUS}px; padding: 4px; outline: none; }}
QListWidget::item {{ border-radius: 8px; padding: 4px; }}
QListWidget::item:selected {{ background: {ACCENT_SOFT}; color: {TEXT}; }}
QListWidget::item:hover {{ background: {BG}; }}
QPlainTextEdit {{ background: {BG}; border: 1px solid {BORDER}; border-radius: 8px; font-family: "{mono}";
    font-size: 8.5pt; }}
QToolTip {{ background: {TEXT}; color: {BG}; border: none; padding: 5px 8px; border-radius: 6px; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: #D9D1C5; border-radius: 4px; min-height: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ height: 0; width: 0; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: #D9D1C5; border-radius: 4px; min-width: 30px; }}
QStatusBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QSplitter::handle {{ background: {BORDER}; }}
QMessageBox {{ background: {BG}; }}
"""


def compact_combo(combo: QComboBox, min_chars: int = 12) -> QComboBox:
    """Empêche une liste déroulante d'imposer la largeur de son plus long élément."""
    combo.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    combo.setMinimumContentsLength(min_chars)
    return combo


def apply_theme(app: QApplication) -> None:
    ui_font, mono = load_fonts()
    app.setFont(QFont(ui_font, 10))
    app.setStyle("Fusion")
    app.setStyleSheet(stylesheet(ui_font, mono))
