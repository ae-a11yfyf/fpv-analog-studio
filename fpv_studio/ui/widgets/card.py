"""Briques d'interface : carte, ligne de formulaire, curseur légendé, accordéon."""

from __future__ import annotations

from collections.abc import Callable

from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSlider,
    QVBoxLayout,
    QWidget,
)


def hint(text: str, wrap: bool = True) -> QLabel:
    label = QLabel(text)
    label.setObjectName("Hint")
    label.setWordWrap(wrap)
    return label


def form_row(label: str, widget: QWidget, stretch: bool = True) -> QWidget:
    row = QWidget()
    layout = QHBoxLayout(row)
    layout.setContentsMargins(0, 0, 0, 0)
    title = QLabel(label)
    title.setMinimumWidth(110)
    layout.addWidget(title)
    layout.addWidget(widget, 1 if stretch else 0)
    return row


class Card(QFrame):
    def __init__(self, title: str, subtitle: str = "", header_widget: QWidget | None = None) -> None:
        super().__init__()
        self.setObjectName("Card")
        outer = QVBoxLayout(self)
        outer.setContentsMargins(14, 12, 14, 14)
        outer.setSpacing(8)
        header = QHBoxLayout()
        title_label = QLabel(title)
        title_label.setObjectName("CardTitle")
        header.addWidget(title_label)
        header.addStretch(1)
        if header_widget is not None:
            header.addWidget(header_widget)
        outer.addLayout(header)
        if subtitle:
            outer.addWidget(hint(subtitle))
        self.body = QVBoxLayout()
        self.body.setSpacing(8)
        outer.addLayout(self.body)

    def add(self, item: QWidget | QLayout) -> None:
        if isinstance(item, QLayout):
            self.body.addLayout(item)
        else:
            self.body.addWidget(item)


class LabeledSlider(QWidget):
    """Curseur entier avec libellé et valeur formatée (ex. « Netteté  0.80 »)."""

    valueChanged = pyqtSignal(int)

    def __init__(self, label: str, minimum: int, maximum: int, value: int,
                 formatter: Callable[[int], str] = str) -> None:
        super().__init__()
        self._formatter = formatter
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(2)
        top = QHBoxLayout()
        top.addWidget(QLabel(label))
        top.addStretch(1)
        self._value_label = QLabel()
        self._value_label.setObjectName("Mono")
        top.addWidget(self._value_label)
        layout.addLayout(top)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(minimum, maximum)
        self.slider.setValue(value)
        self.slider.valueChanged.connect(self._on_change)
        layout.addWidget(self.slider)
        self._on_change(value, emit=False)

    def _on_change(self, value: int, emit: bool = True) -> None:
        self._value_label.setText(self._formatter(value))
        if emit:
            self.valueChanged.emit(value)

    def value(self) -> int:
        return self.slider.value()

    def setValue(self, value: int) -> None:  # noqa: N802 - convention Qt
        self.slider.setValue(value)


class AccordionSection(QWidget):
    """Section dépliable : en-tête cliquable + contenu masquable."""

    toggled = pyqtSignal(bool)

    def __init__(self, title: str, content: QWidget, expanded: bool = False, header_name: str = "AccordionHeader"):
        super().__init__()
        self._title = title
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)
        self.header = QPushButton()
        self.header.setObjectName(header_name)
        self.header.setCheckable(True)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header.toggled.connect(self._apply)
        layout.addWidget(self.header)
        self.content = content
        layout.addWidget(content)
        self.header.setChecked(expanded)
        self._apply(expanded)

    def _apply(self, expanded: bool) -> None:
        self.header.setText(f"{'▾' if expanded else '▸'}  {self._title}".replace("&", "&&"))
        self.content.setVisible(expanded)
        self.toggled.emit(expanded)

    def set_expanded(self, expanded: bool) -> None:
        self.header.setChecked(expanded)
