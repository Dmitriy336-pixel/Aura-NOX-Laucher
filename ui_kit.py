"""Мелкие общие помощники для окон на PySide6: подписи, кнопки, перерисовка стиля, очистка раскладки, открыть папку."""
import os

from PySide6.QtCore import QEasingCurve, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QCheckBox, QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

import anim
import theme


class Collapsible(QWidget):
    """Сворачиваемый блок: плавно раскрывается и сворачивается по высоте, лишнее обрезается.
    Содержимое (content) стоит без раскладки и всегда имеет полную высоту; блок сообщает окружающей
    раскладке только ту часть высоты, которая сейчас открыта."""

    def __init__(self, content, opened):
        super().__init__()
        self.content = content
        content.setParent(self)
        content.show()
        self.open = opened
        self.frac = 1.0 if opened else 0.0  # какая часть высоты открыта
        self._anim = None

    def content_height(self, width):
        lay = self.content.layout()
        lay.activate()
        height = lay.totalHeightForWidth(width) if lay.hasHeightForWidth() else lay.sizeHint().height()
        return max(height, lay.totalMinimumSize().height())

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return round(self.content_height(width) * self.frac)

    def sizeHint(self):
        width = self.content.sizeHint().width()
        return QSize(width, self.heightForWidth(width))

    def minimumSizeHint(self):
        return QSize(0, 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.content.setGeometry(0, 0, self.width(), self.content_height(self.width()))

    def set_open(self, opened, animate=True):
        if opened == self.open:
            return
        self.open = opened
        target = 1.0 if opened else 0.0
        ms = anim.duration(anim.EXPAND_MS)
        if self._anim is not None:
            self._anim.stop()
        if not animate or ms <= 0 or not anim.enabled("fx_expand") or not self.isVisible():
            self._set_frac(target)
            return
        if self._anim is None:
            self._anim = QVariantAnimation(self)
            self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._anim.valueChanged.connect(lambda v: self._set_frac(float(v)))
        self._anim.setDuration(ms)
        self._anim.setStartValue(float(self.frac))
        self._anim.setEndValue(target)
        self._anim.start()

    def _set_frac(self, frac):
        self.frac = frac
        self.updateGeometry()


def repolish(widget):
    """Применить QSS заново после смены свойства (active, ghost, selected...)."""
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.setParent(None)
            widget.deleteLater()
        elif item.layout() is not None:
            clear_layout(item.layout())


def label(text, dim=False, accent=False, bold=False, size=None, wrap=True):
    lab = QLabel(text)
    lab.setWordWrap(wrap)
    if dim:
        lab.setProperty("dim", True)
    if accent:
        lab.setProperty("accent", True)
    parts = []
    if bold:
        parts.append("font-weight: bold;")
    if size:
        parts.append(f"font-size: {size}px;")
    if parts:
        lab.setStyleSheet(" ".join(parts))
    return lab


def button(text, callback=None, width=None, ghost=False, danger=False, compact=False):
    btn = QPushButton(text)
    if compact:
        btn.setProperty("compact", True)
    if width:
        btn.setFixedWidth(width)
    if ghost:
        btn.setProperty("ghost", True)
    if danger:
        btn.setProperty("danger", True)
    if callback is not None:
        btn.clicked.connect(lambda _=False: callback())
    return btn


def open_folder(path):
    """Открывает папку в проводнике (создаёт, если ещё нет). Бросает OSError."""
    os.makedirs(path, exist_ok=True)
    os.startfile(path)  # только Windows


class Switch(QCheckBox):
    """Переключатель-тумблер как у customtkinter: дорожка 36x18, круглый бегунок, подпись справа."""
    W, H, GAP = 36, 18, 8

    def __init__(self, text="", parent=None):
        super().__init__(text, parent)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._t = 0.0       # положение бегунка во время движения: 0 — выключен, 1 — включён
        self._move = None   # анимация движения
        self.toggled.connect(self._slide)

    def _slide(self, checked):
        """Бегунок плавно переезжает в новое положение (если окно на виду и анимации включены)."""
        target = 1.0 if checked else 0.0
        d = anim.duration(anim.SWITCH_MS)
        start = self._t if self._moving() else 1.0 - target  # посреди движения разворачиваемся с того места
        if d <= 0 or not self.isVisible():
            if self._move is not None:
                self._move.stop()
            self._t = target
            self.update()
            return
        if self._move is None:
            self._move = QVariantAnimation(self)
            self._move.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._move.valueChanged.connect(self._set_t)
        self._move.stop()
        self._move.setDuration(d)
        self._move.setStartValue(float(start))
        self._move.setEndValue(target)
        self._move.start()

    def _moving(self):
        return self._move is not None and self._move.state() == QVariantAnimation.State.Running

    def _set_t(self, value):
        self._t = float(value)
        self.update()

    def sizeHint(self):
        fm = self.fontMetrics()
        extra = self.GAP + fm.horizontalAdvance(self.text()) + 2 if self.text() else 0
        return QSize(self.W + extra, max(self.H + 4, fm.height() + 4))

    def minimumSizeHint(self):
        return self.sizeHint()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = (self.height() - self.H) / 2
        # без движения положение всегда по состоянию (его могли поменять, не посылая сигнал toggled)
        t = self._t if self._moving() else (1.0 if self.isChecked() else 0.0)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(anim.blend(QColor(theme.color("switch_off")), QColor(theme.color("button")), t))
        p.drawRoundedRect(QRectF(0, y, self.W, self.H), self.H / 2, self.H / 2)
        knob = self.H - 4
        x = 2 + (self.W - knob - 4) * t
        p.setBrush(QColor("#ffffff"))
        p.drawEllipse(QRectF(x, y + 2, knob, knob))
        if self.text():
            p.setPen(QColor(theme.color("text")))
            p.drawText(QRectF(self.W + self.GAP, 0, self.width() - self.W - self.GAP, self.height()),
                       Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())


class Segmented(QFrame):
    """Выбор из вариантов в одной плашке (как CTkSegmentedButton): выбранный вариант цветной, остальные серые."""

    def __init__(self, options, current, on_pick, parent=None):
        super().__init__(parent)
        self.setProperty("seg", True)
        self.on_pick = on_pick  # on_pick(значение)
        self.buttons = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(3, 3, 3, 3)
        lay.setSpacing(0)
        for value, text in options.items():
            btn = QPushButton(text)
            btn.setProperty("seg", True)
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.clicked.connect(lambda _=False, v=value: self._clicked(v))
            lay.addWidget(btn)
            self.buttons[value] = btn
        self.set(current)

    def set(self, value):
        for v, btn in self.buttons.items():
            btn.setProperty("active", v == value)
            repolish(btn)

    def _clicked(self, value):
        self.set(value)
        self.on_pick(value)
