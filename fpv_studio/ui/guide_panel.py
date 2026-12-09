"""Panneau accordéon dépliable en bas de la fenêtre (Module 4)."""

from __future__ import annotations

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import QFrame, QLabel, QScrollArea, QVBoxLayout, QWidget

from .guide_content import SECTIONS
from .widgets.card import AccordionSection

EXPANDED_HEIGHT = 340


def _rich_label(html: str) -> QFrame:
    frame = QFrame()
    frame.setObjectName("Card")
    layout = QVBoxLayout(frame)
    layout.setContentsMargins(16, 10, 16, 12)
    label = QLabel(html)
    label.setTextFormat(Qt.TextFormat.RichText)
    label.setWordWrap(True)
    label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    layout.addWidget(label)
    return frame


class GuidePanel(QWidget):
    expanded_changed = pyqtSignal(bool)

    def __init__(self, expanded: bool = False) -> None:
        super().__init__()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("Panel")
        scroll.setWidgetResizable(True)
        scroll.setFixedHeight(EXPANDED_HEIGHT)
        inner = QWidget()
        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(16, 10, 16, 14)
        inner_layout.setSpacing(8)
        self.sections = [AccordionSection(title, _rich_label(html), expanded=index == 0)
                         for index, (title, html) in enumerate(SECTIONS)]
        for section in self.sections:
            inner_layout.addWidget(section)
        inner_layout.addStretch(1)
        scroll.setWidget(inner)

        self.bar = AccordionSection("📘  Guide d'installation, tutoriels & impact système", scroll,
                                    expanded=expanded, header_name="GuideBar")
        self.bar.toggled.connect(self.expanded_changed)
        layout.addWidget(self.bar)

    def toggle(self) -> None:
        self.bar.set_expanded(not self.bar.header.isChecked())
