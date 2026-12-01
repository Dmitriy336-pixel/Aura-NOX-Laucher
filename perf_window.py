"""Окно «Режим производительности» (игровой хаб) на PySide6.

Главный экран — библиотека игр: крупные плитки с иллюзией 3D (одна большая по центру, две поменьше по бокам),
над ними показатели системы, под ними кнопки «Включить режим», «Играть» и тумблер «Включать режим вместе с игрой».
Игры добавляются поиском по названию, как в главном окне (add_program.py), значок берётся из файла игры.
Всё остальное (схема питания, уведомления, приоритет, список программ на закрытие) раскрывается кнопкой «Настройки».
Нажатие на «Процессор» и «Память» открывает системный Диспетчер задач или встроенный (proc_view.py, включается в настройках).
На карточке игры видно время за неделю и когда играли в последний раз (playtime.py); к карточке можно привязать
дополнительные процессы игры (perf_dialogs.py): так работают игры из Steam, Epic и других лаунчеров.

Само включение и выключение режима делает app.toggle_performance().
Игры из библиотеки получают приоритет, когда режим включён, а список имён процессов для автовключения
(settings["perf_games"]) ведётся из библиотеки (settings["perf_library"]) автоматически.

Интерфейс для app.py: bring_to_front(), refresh(), сигнал destroyed."""
import os
import subprocess
import time
import zlib

from PySide6.QtCore import (QEasingCurve, QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, QVariantAnimation,
                            Signal)
from PySide6.QtGui import (QBrush, QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QLinearGradient, QPainter,
                           QPainterPath, QPen, QPixmap, QPolygonF, QRadialGradient, QTransform)
from PySide6.QtWidgets import (QDialog, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit, QListWidget,
                               QListWidgetItem, QLayout, QMenu, QScrollArea, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget)

import add_program
import anim
import backdrop_view
import dialogs
import firstrun
import icon_tools
import perf_mode
import playtime
import powerplan
import proc_tools
import sounds
import storage
import theme
import tile_icons
from shiboken6 import isValid

from i18n import tr
from ui_kit import Switch, button, label, repolish

NAME_ROLE = Qt.ItemDataRole.UserRole
GREEN = "#3ddc84"       # «игра запущена»
TILE_BASE = "#0b0e14"   # тёмная основа плитки: цвет игры подмешивается к ней


def rgba(color, alpha):
    """Тот же цвет с другой непрозрачностью (alpha 0..255)."""
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


def exe_key(exe):
    """Ключ для сравнения имён программ: game и game.exe — одна и та же."""
    low = perf_mode.normalize(exe).lower()
    return low if low.endswith(".exe") else low + ".exe"


CLOSE_WAIT_S = 10   # сколько секунд ждём, пока игра закроется сама
WIDTH, MIN_WIDTH, MIN_HEIGHT = 1020, 880, 600   # ширина окна режима и наименьшие размеры
DRAG_HEIGHT = 84   # высота верхней полосы, за которую окно можно таскать


def spaced_font(base, pixel, bold=True, spacing=1.0):
    font = QFont(base)
    font.setPixelSize(int(pixel))
    font.setBold(bold)
    font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return font


def game_color(pixmap, name):
    """Фирменный цвет игры: самый яркий насыщенный цвет её значка (если значок серый, цвет берётся из названия)."""
    best, best_score = None, 0.0
    if pixmap is not None and not pixmap.isNull():
        image = pixmap.toImage().scaled(28, 28, Qt.AspectRatioMode.IgnoreAspectRatio,
                                        Qt.TransformationMode.SmoothTransformation)
        for y in range(image.height()):
            for x in range(image.width()):
                c = image.pixelColor(x, y)
                if c.alpha() < 140:
                    continue
                score = c.hsvSaturationF() * c.valueF() * (c.alpha() / 255)
                if score > best_score:
                    best, best_score = c, score
    if best is not None and best_score > 0.2:
        hue = max(0.0, best.hsvHueF())
        return QColor.fromHsvF(hue, max(0.6, min(1.0, best.hsvSaturationF())), max(0.75, best.valueF()))
    hue = (zlib.crc32((name or "").lower().encode("utf-8")) % 360) / 360.0
    return QColor.fromHsvF(hue, 0.65, 0.85)


# ── рисование плиток ─────────────────────────────────────────────────────────
def paint_game_tile(p, w, h, name, color, icon, sub, sub_color):
    """Плитка игры в стиле консольных лаунчеров: цветной градиент, косые блики, свечение за значком,
    угловые «прицельные» скобки, внизу название и подпись."""
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform
                     | QPainter.RenderHint.TextAntialiasing)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 20, 20)
    p.setClipPath(clip)

    base = QColor(TILE_BASE)
    grad = QLinearGradient(0, 0, 0, h)
    grad.setColorAt(0.0, anim.blend(color, base, 0.50))
    grad.setColorAt(1.0, anim.blend(color, base, 0.92))
    p.fillRect(QRectF(0, 0, w, h), QBrush(grad))

    p.setPen(Qt.PenStyle.NoPen)
    for k, alpha in enumerate((26, 14, 8)):  # косые полосы света
        x0 = w * (0.18 + 0.27 * k)
        band = QPolygonF([QPointF(x0, 0), QPointF(x0 + w * 0.13, 0),
                          QPointF(x0 + w * 0.13 - h * 0.35, h), QPointF(x0 - h * 0.35, h)])
        p.setBrush(QColor(255, 255, 255, alpha))
        p.drawPolygon(band)

    cx, cy = w / 2, h * 0.42
    glow = QRadialGradient(cx, cy, w * 0.58)  # свечение за значком
    glow.setColorAt(0.0, rgba(color, 150))
    glow.setColorAt(1.0, rgba(color, 0))
    p.setBrush(QBrush(glow))
    p.drawEllipse(QPointF(cx, cy), w * 0.58, w * 0.58)

    if icon is not None and not icon.isNull():
        size = icon.deviceIndependentSize()
        p.drawPixmap(QPointF(cx - size.width() / 2, cy - size.height() / 2), icon)
    else:
        p.setPen(QColor(255, 255, 255, 235))
        p.setFont(spaced_font(p.font(), w * 0.30, True, 0))
        p.drawText(QRectF(0, cy - w * 0.25, w, w * 0.5), Qt.AlignmentFlag.AlignCenter, (name[:1] or "?").upper())

    shade = QLinearGradient(0, h * 0.64, 0, h)  # затемнение под подписью
    shade.setColorAt(0.0, QColor(0, 0, 0, 0))
    shade.setColorAt(1.0, QColor(0, 0, 0, 215))
    p.fillRect(QRectF(0, h * 0.64, w, h * 0.36), QBrush(shade))

    p.setPen(QColor(255, 255, 255, 245))
    p.setFont(spaced_font(p.font(), max(13, w * 0.068), True, 1.0))
    text = p.fontMetrics().elidedText(name.upper(), Qt.TextElideMode.ElideRight, int(w - 36))
    p.drawText(QRectF(18, h - 64, w - 36, 28), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)
    p.setPen(QColor(sub_color))
    p.setFont(spaced_font(p.font(), 11, True, 1.2))
    sub = p.fontMetrics().elidedText(sub, Qt.TextElideMode.ElideRight, int(w - 36))
    p.drawText(QRectF(18, h - 36, w - 36, 20), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, sub)

    p.setClipping(False)
    pen = QPen(rgba(color.lighter(150), 235), 2)  # угловые скобки
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    for x, dx in ((16, 1), (w - 16, -1)):
        p.drawLine(QPointF(x, 16), QPointF(x + dx * 22, 16))
        p.drawLine(QPointF(x, 16), QPointF(x, 38))
    p.setPen(QPen(QColor(255, 255, 255, 40), 1))
    p.drawRoundedRect(QRectF(0.5, 0.5, w - 1, h - 1), 20, 20)


def paint_add_tile(p, w, h, caption, hint):
    """Плитка «+»: пунктирная рамка, крупный плюс и подпись."""
    p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
    accent = QColor(theme.color("accent"))
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(rgba(accent, 22))
    p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 20, 20)
    pen = QPen(rgba(accent, 190), 2, Qt.PenStyle.DashLine)
    p.setPen(pen)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(1, 1, w - 2, h - 2), 20, 20)

    cx, cy, arm = w / 2, h * 0.40, w * 0.11
    plus = QPen(accent, 6)
    plus.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(plus)
    p.drawLine(QPointF(cx - arm, cy), QPointF(cx + arm, cy))
    p.drawLine(QPointF(cx, cy - arm), QPointF(cx, cy + arm))

    p.setPen(QColor(theme.color("text")))
    p.setFont(spaced_font(p.font(), max(13, w * 0.062), True, 1.2))
    p.drawText(QRectF(14, h * 0.62, w - 28, 26), Qt.AlignmentFlag.AlignCenter,
               p.fontMetrics().elidedText(caption, Qt.TextElideMode.ElideRight, int(w - 28)))
    p.setPen(QColor(theme.color("text_dim")))
    p.setFont(spaced_font(p.font(), 11, False, 0.6))
    p.drawText(QRectF(14, h * 0.62 + 28, w - 28, 20), Qt.AlignmentFlag.AlignCenter,
               p.fontMetrics().elidedText(hint, Qt.TextElideMode.ElideRight, int(w - 28)))


# ── свои виджеты ─────────────────────────────────────────────────────────────
class Heading(QWidget):
    """Подпись с разрядкой между буквами (QSS так не умеет): заголовки в «геймерском» стиле."""

    def __init__(self, text, pixel, color_key="text", spacing=2.0, bold=True):
        super().__init__()
        self.text, self.pixel, self.color_key, self.spacing, self.bold = text, pixel, color_key, spacing, bold
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def _font(self):
        return spaced_font(self.font(), self.pixel, self.bold, self.spacing)

    def sizeHint(self):
        fm = QFontMetrics(self._font())
        return QSize(fm.horizontalAdvance(self.text) + 4, fm.height() + 2)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setFont(self._font())
        p.setPen(QColor(theme.color(self.color_key)))
        p.drawText(self.rect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.text)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class ElidedLabel(QLabel):
    """Подпись в одну строку: если не влезает, посередине ставится «…» (длинные пути к играм)."""

    def __init__(self, dim=False, bold=False, size=None):
        super().__init__("")
        if dim:
            self.setProperty("dim", True)
        parts = []
        if bold:
            parts.append("font-weight: bold;")
        if size:
            parts.append(f"font-size: {size}px;")
        if parts:
            self.setStyleSheet(" ".join(parts))
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self._full = ""

    def set_full(self, text):
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, max(10, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class StatusPill(QWidget):
    """Плашка «включён / выключен» с точкой."""

    def __init__(self):
        super().__init__()
        self.on, self.text = False, ""
        self.setFixedHeight(34)

    def set(self, on, text):
        self.on, self.text = on, text
        self.updateGeometry()
        self.update()

    def sizeHint(self):
        fm = QFontMetrics(spaced_font(self.font(), 12, True, 1.4))
        return QSize(fm.horizontalAdvance(self.text) + 52, 34)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        tone = QColor(theme.color("active") if self.on else theme.color("text_dim"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(rgba(tone, 230 if self.on else 130), 1.5))
        p.setBrush(rgba(tone, 38 if self.on else 14))
        p.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(tone)
        p.drawEllipse(QPointF(18, self.height() / 2), 4.5, 4.5)
        p.setPen(tone)
        p.setFont(spaced_font(self.font(), 12, True, 1.4))
        p.drawText(QRectF(32, 0, self.width() - 40, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class StatCard(QWidget):
    """Показатель системы: подпись, крупное значение и тонкая полоска заполнения.
    clickable=True: карточка нажимается (сигнал clicked), в углу стоит стрелка-подсказка."""
    clicked = Signal()

    def __init__(self, caption, clickable=False, tip=""):
        super().__init__()
        self.caption, self.value, self.frac, self.sub = caption, "—", None, ""
        self.clickable, self._hover = clickable, False
        self.setFixedHeight(78)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        if clickable:
            self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
            self.setCursor(Qt.CursorShape.PointingHandCursor)
            self.setToolTip(tip)

    def set(self, value, frac=None, sub=""):
        if (value, frac, sub) != (self.value, self.frac, self.sub):
            self.value, self.frac, self.sub = value, frac, sub
            self.update()

    def event(self, event):
        kind = event.type()
        if self.clickable and kind in (QEvent.Type.HoverEnter, QEvent.Type.HoverLeave):
            self._hover = kind == QEvent.Type.HoverEnter
            self.update()
        return super().event(event)

    def mousePressEvent(self, event):
        if self.clickable and event.button() == Qt.MouseButton.LeftButton:
            event.accept()   # без этого release не придёт, а нажатие уйдёт окну (перетаскивание за верхнюю полосу)
            return
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if (self.clickable and event.button() == Qt.MouseButton.LeftButton
                and self.rect().contains(event.position().toPoint())):
            self.clicked.emit()
            return
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        accent = QColor(theme.color("accent"))
        card = QColor(theme.color("card_bg"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(anim.blend(card, QColor(theme.color("card_hover")), 0.6) if self._hover else card)
        p.drawRoundedRect(QRectF(0, 0, w, h), 12, 12)
        p.setBrush(accent)  # акцентная полоска слева
        p.drawRoundedRect(QRectF(0, 14, 3.5, h - 28), 1.7, 1.7)

        p.setPen(QColor(theme.color("text_dim")))
        p.setFont(spaced_font(self.font(), 10, True, 1.6))
        p.drawText(QRectF(18, 9, w - 30, 16), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.caption)
        if self.clickable:   # стрелка в углу: карточку можно нажать
            p.setPen(accent if self._hover else QColor(theme.color("text_dim")))
            p.setFont(spaced_font(self.font(), 12, True, 0))
            p.drawText(QRectF(w - 30, 7, 20, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, "↗")
        p.setPen(QColor(theme.color("text")))
        value_font = spaced_font(self.font(), 22, True, 0.5)
        p.setFont(value_font)
        p.drawText(QRectF(18, 25, w - 30, 30), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, self.value)
        if self.sub:
            p.setPen(QColor(theme.color("text_dim")))
            p.setFont(spaced_font(self.font(), 11, False, 0))
            p.drawText(QRectF(18, 27, w - 34, 26), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                       self.sub)
        if self.frac is not None:
            track = QRectF(18, h - 17, w - 36, 5)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.color("switch_off")))
            p.drawRoundedRect(track, 2.5, 2.5)
            fill = QColor(theme.color("error") if self.frac > 0.9 else theme.color("accent"))
            p.setBrush(fill)
            p.drawRoundedRect(QRectF(track.x(), track.y(), max(5.0, track.width() * min(1.0, self.frac)), 5), 2.5, 2.5)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class SectionTitle(QWidget):
    """Название раздела настроек: буквы с разрядкой в акцентном цвете и тонкая линия до края."""

    def __init__(self, text):
        super().__init__()
        self.text = text
        self.setFixedHeight(28)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        font = spaced_font(self.font(), 11, True, 3.0)
        width = QFontMetrics(font).horizontalAdvance(self.text) + 4
        p.setFont(font)
        p.setPen(QColor(theme.color("accent")))
        p.drawText(QRectF(0, 0, width, self.height()), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                   self.text)
        p.setPen(QPen(rgba(theme.color("text_dim"), 60), 1))
        y = self.height() / 2 + 0.5
        p.drawLine(QPointF(width + 14, y), QPointF(self.width(), y))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class OptionRow(QWidget):
    """Настройка-переключатель в стиле карточек хаба: значок, название, пояснение, тумблер справа.
    Акцентная полоска слева горит, когда пункт включён; нажатие в любом месте строки переключает."""
    toggled = Signal(bool)

    def __init__(self, glyph, title, desc, checked):
        super().__init__()
        self.glyph, self._hover = glyph, False
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(78, 14, 20, 14)
        lay.setSpacing(18)
        texts = QVBoxLayout()
        texts.setSpacing(3)
        head = label(title, bold=True, size=14)
        body = label(desc, dim=True)
        for lab in (head, body):
            lab.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            texts.addWidget(lab)
        lay.addLayout(texts, 1)
        self.switch = Switch()
        self.switch.setChecked(bool(checked))
        self.switch.toggled.connect(self._changed)
        lay.addWidget(self.switch, 0, Qt.AlignmentFlag.AlignVCenter)

    def isChecked(self):
        return self.switch.isChecked()

    def set_checked(self, value):
        """Поставить значение, не посылая сигнал (его меняет другой переключатель той же настройки)."""
        self.switch.blockSignals(True)
        self.switch.setChecked(bool(value))
        self.switch.blockSignals(False)
        self.update()

    def _changed(self, value):
        self.update()
        self.toggled.emit(bool(value))

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.switch.toggle()
        super().mouseReleaseEvent(event)

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.HoverEnter:
            self._hover = True
            self.update()
        elif kind == QEvent.Type.HoverLeave:
            self._hover = False
            self.update()
        return super().event(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        w, h = self.width(), self.height()
        on = self.switch.isChecked()
        accent = QColor(theme.color("accent"))
        card = QColor(theme.color("card_bg"))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(anim.blend(card, QColor(theme.color("card_hover")), 0.55) if self._hover else card)
        p.drawRoundedRect(QRectF(0, 0, w, h), 12, 12)
        p.setBrush(accent if on else rgba(theme.color("text_dim"), 90))   # полоска слева: горит, когда включено
        p.drawRoundedRect(QRectF(0, 14, 3.5, h - 28), 1.7, 1.7)
        tile = QRectF(20, (h - 44) / 2, 44, 44)                             # плитка со значком
        p.setBrush(rgba(accent, 46 if on else 18))
        p.drawRoundedRect(tile, 11, 11)
        p.setPen(QPen(rgba(accent, 150 if on else 50), 1.2))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(tile.adjusted(0.6, 0.6, -0.6, -0.6), 10.5, 10.5)
        font = QFont(self.font())
        font.setPixelSize(20)
        p.setFont(font)
        p.setPen(accent if on else QColor(theme.color("text_dim")))
        p.drawText(tile, Qt.AlignmentFlag.AlignCenter, self.glyph)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class FlowLayout(QLayout):
    """Раскладка «строками с переносом»: элементы идут слева направо, не влезло — на следующую строку."""

    def __init__(self, hspace=8, vspace=8):
        super().__init__()
        self._items, self._h, self._v = [], hspace, vspace

    def addItem(self, item):
        self._items.append(item)

    def count(self):
        return len(self._items)

    def itemAt(self, index):
        return self._items[index] if 0 <= index < len(self._items) else None

    def takeAt(self, index):
        return self._items.pop(index) if 0 <= index < len(self._items) else None

    def hasHeightForWidth(self):
        return True

    def heightForWidth(self, width):
        return self._flow(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect):
        super().setGeometry(rect)
        self._flow(rect, False)

    def sizeHint(self):
        return self.minimumSize()

    def minimumSize(self):
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        return size

    def _flow(self, rect, only_measure):
        x, y, line = rect.x(), rect.y(), 0
        for item in self._items:
            hint = item.sizeHint()
            if x + hint.width() > rect.right() + 1 and line > 0:
                x, y, line = rect.x(), y + line + self._v, 0
            if not only_measure:
                item.setGeometry(QRect(QPoint(x, y), hint))
            x += hint.width() + self._h
            line = max(line, hint.height())
        return y + line - rect.y()


class Chip(QWidget):
    """Плашка-«таблетка» с именем программы и крестиком (убрать) или кнопка «+ Добавить» (add=True)."""
    clicked = Signal()
    removed = Signal()

    def __init__(self, text, add=False):
        super().__init__()
        self.text, self.add, self._hover, self._cross = text, add, False, False
        self.setFixedHeight(32)
        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def _font(self):
        return spaced_font(self.font(), 12, self.add, 0.3)

    def sizeHint(self):
        fm = QFontMetrics(self._font())
        return QSize(fm.horizontalAdvance(self.text) + (36 if self.add else 52), 32)

    def _cross_rect(self):
        return QRectF(self.width() - 28, 0, 24, self.height())

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.HoverLeave:
            self._hover = self._cross = False
            self.update()
        elif kind in (QEvent.Type.HoverEnter, QEvent.Type.HoverMove):
            point = event.position() if hasattr(event, "position") else QPointF(event.pos())
            self._hover = True
            self._cross = (not self.add) and self._cross_rect().contains(point)
            self.update()
        return super().event(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            if not self.add and self._cross_rect().contains(event.position()):
                self.removed.emit()
            elif self.add:
                self.clicked.emit()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        accent = QColor(theme.color("accent"))
        radius = rect.height() / 2
        if self.add:
            p.setPen(QPen(rgba(accent, 230 if self._hover else 150), 1.4, Qt.PenStyle.DashLine))
            p.setBrush(rgba(accent, 34 if self._hover else 12))
            p.drawRoundedRect(rect, radius, radius)
            p.setPen(accent)
            p.setFont(self._font())
            p.drawText(rect, Qt.AlignmentFlag.AlignCenter, self.text)
            return
        p.setPen(QPen(rgba(theme.color("text_dim"), 90 if self._hover else 55), 1.2))
        p.setBrush(anim.blend(QColor(theme.color("window_bg")), QColor(theme.color("card_hover")), 0.45 if self._hover else 0.0))
        p.drawRoundedRect(rect, radius, radius)
        p.setPen(QColor(theme.color("text")))
        p.setFont(self._font())
        p.drawText(QRectF(14, 0, self.width() - 40, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)
        cross = self._cross_rect()
        if self._cross:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(rgba(theme.color("error"), 60))
            p.drawEllipse(cross.center(), 9.5, 9.5)
        p.setPen(QPen(QColor(theme.color("error") if self._cross else theme.color("text_dim")), 1.6,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c = cross.center()
        p.drawLine(QPointF(c.x() - 3.5, c.y() - 3.5), QPointF(c.x() + 3.5, c.y() + 3.5))
        p.drawLine(QPointF(c.x() - 3.5, c.y() + 3.5), QPointF(c.x() + 3.5, c.y() - 3.5))

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class KeyHint(QWidget):
    """Подсказка у шапки: клавиша в рамке и пояснение («Esc  закрыть»). Кнопки закрытия у окна нет."""

    def __init__(self, key, text):
        super().__init__()
        self.key, self.text = key, text
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def _fonts(self):
        return spaced_font(self.font(), 10, True, 0.6), spaced_font(self.font(), 12, False, 0.2)

    def sizeHint(self):
        key_font, text_font = self._fonts()
        return QSize(QFontMetrics(key_font).horizontalAdvance(self.key) + 16 + 8
                     + QFontMetrics(text_font).horizontalAdvance(self.text), 26)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        key_font, text_font = self._fonts()
        key_w = QFontMetrics(key_font).horizontalAdvance(self.key) + 16
        cap = QRectF(1, 3, key_w - 1, self.height() - 6)
        dim = QColor(theme.color("text_dim"))
        p.setPen(QPen(rgba(dim, 120), 1.2))
        p.setBrush(rgba(dim, 26))
        p.drawRoundedRect(cap, 6, 6)
        p.setFont(key_font)
        p.setPen(dim)
        p.drawText(cap, Qt.AlignmentFlag.AlignCenter, self.key)
        p.setFont(text_font)
        p.drawText(QRectF(key_w + 8, 0, self.width() - key_w - 8, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.update()


class WindowBorder(QWidget):
    """Тонкая рамка поверх безрамочного окна (без системной рамки окно иначе сливается с рабочим столом)."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground)
        parent.installEventFilter(self)
        self.setGeometry(parent.rect())

    def eventFilter(self, obj, event):
        if obj is self.parent() and event.type() in (QEvent.Type.Resize, QEvent.Type.Show):
            self.setGeometry(obj.rect())
            self.raise_()
        return False

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(rgba(theme.color("accent"), 120), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))


class Carousel(QWidget):
    """Карусель игр с иллюзией 3D: одна большая плитка по центру, две поменьше по бокам (повёрнуты к центру
    и уходят вглубь), снизу отражение и «свет сцены» цвета выбранной игры. Последняя плитка — «+ Добавить игру».

    Управление: стрелки (их ловит окно), колесо мыши, клик по боковой плитке, перетаскивание, клик по центральной
    плитке запускает игру. Сигналы: changed(индекс) — выбрана другая плитка, activated(индекс) — кликнули по
    центральной, menu_requested(индекс, точка) — правая кнопка."""
    changed = Signal(int)
    activated = Signal(int)
    menu_requested = Signal(int, QPoint)
    remove_requested = Signal(int)   # нажали крестик на карточке выбранной игры

    ASPECT = 0.86      # ширина / высота плитки
    TURN = 50.0        # на сколько градусов повёрнуты боковые плитки
    ICON_SIZE = 256

    def __init__(self):
        super().__init__()
        self.setMouseTracking(True)
        self.setMinimumHeight(270)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.games = []
        self.running = set()
        self.target = 0
        self.offset = 0.0          # положение карусели в индексах (дробное во время движения)
        self._cache = {}
        self._colors = []
        self._icons = []
        self._press = None
        self._drag_base = 0.0
        self._drag_from = 0
        self._dragging = False
        self._wheel = 0
        self._cross_hover = False
        self.caption_of = None     # функция(игра) -> подпись под названием (время за неделю), пока игра не запущена
        self._run_idx = set()      # номера запущенных игр (считаем при смене данных, а не в каждом кадре)
        self._subs = {}            # подписи плиток: время за неделю меняется медленно, пересчитываем раз в 15 секунд
        self._subs_at = 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_pos)

    # --- данные ---
    def count(self):
        return len(self.games) + 1

    def set_games(self, games, running):
        self.games = list(games)
        self.running = set(running)
        self._icons = [tile_icons.load(g.get("icon"), self.ICON_SIZE) for g in self.games]
        self._colors = [game_color(pm, g.get("name", "")) for pm, g in zip(self._icons, self.games)]
        self.target = max(0, min(self.target, self.count() - 1))
        self._anim.stop()
        self.offset = float(self.target)
        self._run_idx = self._calc_running()
        self._subs.clear()
        self._cache.clear()
        self.update()

    def set_running(self, running):
        running = set(running)
        if running != self.running:
            self.running = running
            self._run_idx = self._calc_running()
            self._subs.clear()
            self._cache.clear()
            self.update()

    def color_of(self, i):
        return self._colors[i] if i < len(self._colors) else QColor(theme.color("accent"))

    # --- движение ---
    def go(self, index):
        index = max(0, min(index, self.count() - 1))
        if index == self.target:
            return
        self.target = index
        self._animate()
        self.changed.emit(index)

    def step(self, delta):
        self.go(self.target + delta)

    def _animate(self):
        self._anim.stop()
        ms = anim.duration(380)
        if ms <= 0 or not self.isVisible():
            self.offset = float(self.target)
            self.update()
            return
        self._anim.setDuration(ms)
        self._anim.setStartValue(float(self.offset))
        self._anim.setEndValue(float(self.target))
        self._anim.start()

    def _set_pos(self, value):
        self.offset = float(value)
        self.update()

    # --- геометрия ---
    def metrics(self):
        w, h = self.width(), self.height()
        ch = int(max(150, min(h * 0.72, w * 0.36 / self.ASPECT)))
        cw = int(ch * self.ASPECT)
        return cw, ch, w / 2, h * 0.43

    def place(self, i, cw, ch, cx, cy):
        """(преобразование, расстояние от центра, прозрачность) плитки i или None, если её не видно."""
        d = i - self.offset
        a = abs(d)
        s = (d > 0) - (d < 0)
        near, far = min(a, 1.0), min(max(a - 1.0, 0.0), 1.0)
        opacity = 1.0 - 0.22 * near - 0.78 * far
        if opacity <= 0.01:
            return None
        scale = 1.0 - 0.30 * near - 0.12 * far
        x = cx + s * (cw * 0.90 * near + cw * 0.32 * far)
        t = QTransform()
        t.translate(x, cy)
        t.rotate(s * self.TURN * near, Qt.Axis.YAxis)  # внутренний край уходит вглубь
        t.scale(scale, scale)
        t.translate(-cw / 2, -ch / 2)
        return t, a, opacity

    def hit(self, point):
        cw, ch, cx, cy = self.metrics()
        for i in sorted(range(self.count()), key=lambda k: abs(k - self.offset)):
            placed = self.place(i, cw, ch, cx, cy)
            if placed is None or abs(i - self.offset) > 1.6:
                continue
            if placed[0].map(QPolygonF(QRectF(0, 0, cw, ch))).containsPoint(point, Qt.FillRule.OddEvenFill):
                return i
        return None

    CROSS = 30   # размер кружка с крестиком, px

    def cross_rect(self, cw):
        """Крестик «убрать из библиотеки» в углу карточки (в координатах самой карточки)."""
        return QRectF(cw - self.CROSS - 12, 12, self.CROSS, self.CROSS)

    def cross_at(self, point):
        """True, если точка попала в крестик выбранной игры (с учётом наклона и размера карточки)."""
        i = self.target
        if i >= len(self.games) or abs(i - self.offset) > 0.2:
            return False
        cw, ch, cx, cy = self.metrics()
        placed = self.place(i, cw, ch, cx, cy)
        if placed is None:
            return False
        return placed[0].map(QPolygonF(self.cross_rect(cw))).containsPoint(point, Qt.FillRule.OddEvenFill)

    def paint_cross(self, p, cw, focus):
        rect = self.cross_rect(cw)
        hot = self._cross_hover
        p.setOpacity(p.opacity() * min(1.0, focus * 1.4))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(rgba(theme.color("error"), 235) if hot else QColor(0, 0, 0, 150))
        p.drawEllipse(rect)
        p.setPen(QPen(QColor(255, 255, 255, 245 if hot else 215), 2.2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c, d = rect.center(), self.CROSS * 0.2
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))

    # --- плитки ---
    def tile_pixmaps(self, i, cw, ch):
        """(плитка, отражение) — рисуются один раз на размер, потом только преобразуются."""
        is_running = i in self._running_indexes()
        sub = self.sub_text(i, is_running)
        key = (i, cw, ch, is_running, sub, theme.current_name(), theme.current_mode())
        if key in self._cache:
            return self._cache[key]
        dpr = self.devicePixelRatioF()
        tile = QPixmap(int(cw * dpr), int(ch * dpr))
        tile.setDevicePixelRatio(dpr)
        tile.fill(Qt.GlobalColor.transparent)
        q = QPainter(tile)
        if i < len(self.games):
            game = self.games[i]
            paint_game_tile(q, cw, ch, game.get("name", ""), self.color_of(i), self._icons[i], sub,
                            GREEN if is_running else "#9aa3b5")
        else:
            paint_add_tile(q, cw, ch, tr("Добавить игру").upper(), tr("Найти по названию"))
        q.end()

        rh = int(ch * 0.42)
        mirror = QPixmap(int(cw * dpr), int(rh * dpr))
        mirror.setDevicePixelRatio(dpr)
        mirror.fill(Qt.GlobalColor.transparent)
        q = QPainter(mirror)
        q.translate(0, ch)
        q.scale(1, -1)
        q.drawPixmap(0, 0, tile)
        q.resetTransform()
        q.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
        fade = QLinearGradient(0, 0, 0, rh)
        fade.setColorAt(0.0, QColor(0, 0, 0, 95))
        fade.setColorAt(1.0, QColor(0, 0, 0, 0))
        q.fillRect(QRectF(0, 0, cw, rh), QBrush(fade))
        q.end()
        self._cache[key] = (tile, mirror)
        return self._cache[key]

    def sub_text(self, i, is_running):
        """Подпись внизу плитки: «● ЗАПУЩЕНА», время за неделю и когда играли, а если ещё не играли, имя файла."""
        if i >= len(self.games):
            return ""
        game = self.games[i]
        if is_running:
            return tr("● ЗАПУЩЕНА")
        now = time.monotonic()
        if now - self._subs_at > 15:
            self._subs.clear()
            self._subs_at = now
        if i not in self._subs:
            caption = self.caption_of(game) if self.caption_of is not None else ""
            self._subs[i] = caption or game.get("exe", "")
        return self._subs[i]

    def _calc_running(self):
        return {i for i, g in enumerate(self.games) if perf_mode.is_game_running(g, self.running)}

    def _running_indexes(self):
        return self._run_idx

    # --- рисование ---
    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
        cw, ch, cx, cy = self.metrics()
        n = self.count()

        lo = max(0, min(n - 1, int(self.offset)))  # цвет сцены плавно переходит от одной игры к другой
        hi = min(n - 1, lo + 1)
        scene = anim.blend(self.color_of(lo), self.color_of(hi), self.offset - lo)
        ambient = QRadialGradient(cx, cy, cw * 1.7)
        ambient.setColorAt(0.0, rgba(scene, 78))
        ambient.setColorAt(1.0, rgba(scene, 0))
        p.fillRect(self.rect(), QBrush(ambient))
        p.save()  # пятно света на «полу» под центральной плиткой
        p.translate(cx, cy + ch / 2 + 8)
        p.scale(1.0, 0.16)
        floor = QRadialGradient(0, 0, cw * 0.95)
        floor.setColorAt(0.0, rgba(scene, 120))
        floor.setColorAt(1.0, rgba(scene, 0))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QBrush(floor))
        p.drawEllipse(QPointF(0, 0), cw * 0.95, cw * 0.95)
        p.restore()

        for i in sorted(range(n), key=lambda k: -abs(k - self.offset)):  # дальние первыми
            placed = self.place(i, cw, ch, cx, cy)
            if placed is None:
                continue
            transform, a, opacity = placed
            tile, mirror = self.tile_pixmaps(i, cw, ch)
            color = self.color_of(i)
            p.save()
            p.setWorldTransform(transform)
            p.setOpacity(opacity)
            focus = max(0.0, 1.0 - a)
            if focus > 0:  # неоновое свечение вокруг выбранной плитки
                for k in range(7):
                    p.setPen(QPen(rgba(color, 52 * focus * (1 - k / 7)), 2 + k * 3))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(QRectF(0, 0, cw, ch), 20, 20)
            p.drawPixmap(0, 0, tile)
            p.drawPixmap(0, ch + 5, mirror)
            if focus > 0:
                p.setPen(QPen(rgba(color.lighter(140), 230 * focus), 2.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(1, 1, cw - 2, ch - 2), 20, 20)
            if focus > 0.5 and i < len(self.games) and i == self.target:
                self.paint_cross(p, cw, focus)
            p.restore()

    # --- мышь ---
    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._press = event.position()
            self._drag_base = self.offset
            self._drag_from = self.target
            self._dragging = False

    def mouseMoveEvent(self, event):
        if self._press is None:
            over = self.cross_at(event.position())
            if over != self._cross_hover:
                self._cross_hover = over
                self.update()
            self.setCursor(Qt.CursorShape.PointingHandCursor if over or self.hit(event.position()) is not None
                           else Qt.CursorShape.ArrowCursor)
            return
        dx = event.position().x() - self._press.x()
        if not self._dragging and abs(dx) > 8:
            self._dragging = True
            self._anim.stop()
        if self._dragging:
            cw = self.metrics()[0]
            self.offset = max(0.0, min(self.count() - 1.0, self._drag_base - dx / (cw * 0.9)))
            self.update()

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self._press is None:
            return
        dragged, self._press, self._dragging = self._dragging, None, False
        if dragged:
            self.target = max(0, min(self.count() - 1, round(self.offset)))
            self._animate()
            if self.target != self._drag_from:
                self.changed.emit(self.target)
            return
        if self.cross_at(event.position()):
            self.remove_requested.emit(self.target)
            return
        index = self.hit(event.position())
        if index is None:
            return
        if index == self.target:
            self.activated.emit(index)
        else:
            self.go(index)

    def leaveEvent(self, event):
        if self._cross_hover:
            self._cross_hover = False
            self.update()
        super().leaveEvent(event)

    def wheelEvent(self, event):
        delta = event.angleDelta()
        self._wheel += delta.y() or delta.x()
        steps = int(self._wheel / 120)
        if steps:
            self._wheel -= steps * 120
            self.step(-steps)
        event.accept()

    def contextMenuEvent(self, event):
        index = self.hit(QPointF(event.pos()))
        if index is not None:
            self.menu_requested.emit(index, event.globalPos())

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._cache.clear()

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self._cache.clear()
            self.update()


class ProcessPicker(QDialog):
    """Выбор программы: список запущенных (можно отфильтровать) или своё имя, например game.exe."""

    def __init__(self, master, existing, hide_protected):
        super().__init__(master)
        self.result_name = None
        self.setWindowTitle(tr("Добавить программу"))
        self.setModal(True)
        self.resize(420, 460)
        taken = {perf_mode.normalize(n).lower() for n in existing}

        layout = QVBoxLayout(self)
        layout.addWidget(label(tr("Выбери из запущенных программ или впиши имя файла, например game.exe"), dim=True))
        self.entry = QLineEdit()
        self.entry.setPlaceholderText(tr("Имя программы"))
        self.entry.textChanged.connect(self.apply_filter)
        self.entry.returnPressed.connect(self.accept_choice)
        layout.addWidget(self.entry)

        self.list = QListWidget()
        anim.smooth_scroll(self.list)
        for name, count, mem, _pid in proc_tools.running("", limit=300):
            if name.lower() in taken or (hide_protected and perf_mode.is_protected(name)):
                continue
            extra = f"{count} × " if count > 1 else ""
            item = QListWidgetItem(f"{name}    ({extra}{mem} {tr('МБ')})")
            item.setData(NAME_ROLE, name)
            self.list.addItem(item)
        self.list.itemDoubleClicked.connect(lambda _item: self.accept_choice())
        layout.addWidget(self.list, 1)

        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(button(tr("Отмена"), self.reject, ghost=True))
        row.addWidget(button(tr("Добавить"), self.accept_choice))
        layout.addLayout(row)
        self.entry.setFocus()

    def apply_filter(self, text):
        query = text.strip().lower()
        for i in range(self.list.count()):
            item = self.list.item(i)
            item.setHidden(bool(query) and query not in item.data(NAME_ROLE).lower())

    def accept_choice(self):
        item = self.list.currentItem()
        if item is not None and not item.isHidden():
            self.result_name = item.data(NAME_ROLE)
        else:
            self.result_name = perf_mode.normalize(self.entry.text())
        if self.result_name:
            self.accept()


class PerformanceWindow(QWidget):
    def __init__(self, master):
        framed = bool(master.settings.get("perf_frame", False))   # системная рамка: по умолчанию выключена, включается в настройках
        flags = Qt.WindowType.Window if framed else Qt.WindowType.Window | Qt.WindowType.FramelessWindowHint
        super().__init__(master, flags)  # без системной шапки окно закрывается по Esc
        self.FADE_IN = True  # появляется плавно (anim.py)
        self.SCALE_IN = True  # и чуть вырастает (anim.py)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("window_root", True)  # фон окна из темы
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.app = master
        self.chips = {}     # ключ настройки -> раскладка с плашками программ (страница настроек)
        self.library = []   # игры: [{"name", "path", "exe", "icon"}]
        self._tick = 0
        self._closing = None   # идёт вежливое закрытие игры: {"game", "left"}

        self.setWindowTitle(tr("Режим производительности"))
        self.border = WindowBorder(self)
        self.border.setVisible(not framed)
        self.apply_size(framed)
        firstrun.apply_icon(self)
        backdrop_view.attach_window_glass(self)   # стеклянный фон, если тема его просит
        self.load_library()
        self.build_ui()

        self.note_timer = QTimer(self)    # короткое сообщение под каруселью гаснет само
        self.note_timer.setSingleShot(True)
        self.note_timer.timeout.connect(lambda: self.note.hide())
        self.power_timer = QTimer(self)   # схему питания спрашиваем у powercfg уже после показа окна
        self.power_timer.setSingleShot(True)
        self.power_timer.timeout.connect(self.update_power)
        self.close_timer = QTimer(self)   # раз в полсекунды смотрим, закрылась ли игра
        self.close_timer.setInterval(500)
        self.close_timer.timeout.connect(self.on_close_tick)
        self.stats_timer = QTimer(self)
        self.stats_timer.setInterval(1500)
        self.stats_timer.timeout.connect(self.update_stats)

        ps = proc_tools._psutil()
        if ps is not None:
            ps.cpu_percent(None)  # первый вызов только запоминает точку отсчёта
        self.refresh()
        self.update_stats(force_games=True)
        self.stats_timer.start()
        self.center()

    # --- построение окна ---
    def card(self, horizontal=False):
        frame = QFrame()
        frame.setProperty("card", True)
        inner = QHBoxLayout(frame) if horizontal else QVBoxLayout(frame)
        inner.setContentsMargins(16, 14, 16, 14)
        inner.setSpacing(10)
        return frame, inner

    def switch(self, layout, text, key, default):
        sw = Switch(text)
        sw.setChecked(bool(self.app.settings.get(key, default)))
        sw.toggled.connect(lambda value, k=key: self.set_option(k, value))
        layout.addWidget(sw)
        return sw

    def build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.stack = QStackedWidget()
        outer.addWidget(self.stack)
        self.stack.addWidget(self.build_hub())
        self.stack.addWidget(self.build_settings())

    def big_button(self, text, callback):
        btn = button(text, callback)
        btn.setMinimumSize(160, 44)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # стрелки и Enter остаются у окна
        font = btn.font()
        font.setBold(True)
        btn.setFont(font)
        return btn

    def build_hub(self):
        hub = QWidget()
        lay = QVBoxLayout(hub)
        lay.setContentsMargins(28, 22, 28, 22)
        lay.setSpacing(14)

        top = QHBoxLayout()
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(Heading(tr("Игровой хаб").upper(), 11, "accent", 3.0), 0, Qt.AlignmentFlag.AlignLeft)
        titles.addWidget(Heading(tr("Режим производительности").upper(), 24, "text", 2.0), 0,
                         Qt.AlignmentFlag.AlignLeft)
        top.addLayout(titles)
        top.addStretch(1)
        self.pill = StatusPill()
        top.addWidget(self.pill, 0, Qt.AlignmentFlag.AlignVCenter)
        settings_btn = button("⚙  " + tr("Настройки"), self.show_settings, ghost=True)
        settings_btn.setMinimumHeight(34)
        settings_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        top.addSpacing(10)
        top.addWidget(settings_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        top.addSpacing(18)
        top.addWidget(KeyHint("Esc", tr("закрыть")), 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(top)

        stats = QHBoxLayout()
        stats.setSpacing(12)
        tip = tr("Нажми, чтобы посмотреть, что грузит систему")
        self.card_cpu = StatCard(tr("Процессор").upper(), clickable=True, tip=tip)
        self.card_ram = StatCard(tr("Память").upper(), clickable=True, tip=tip)
        self.card_cpu.clicked.connect(lambda: self.open_taskmgr("cpu"))
        self.card_ram.clicked.connect(lambda: self.open_taskmgr("mem"))
        self.card_power = StatCard(tr("Схема питания").upper())
        self.card_games = StatCard(tr("Игр запущено").upper())
        for card in (self.card_cpu, self.card_ram, self.card_power, self.card_games):
            stats.addWidget(card, 1)
        lay.addLayout(stats)

        self.carousel = Carousel()
        self.carousel.changed.connect(self.on_carousel_changed)
        self.carousel.activated.connect(lambda _i: self.on_primary())          # клик по карточке и Enter: только запуск
        self.carousel.remove_requested.connect(self.remove_game)
        self.carousel.menu_requested.connect(self.on_menu)
        self.carousel.caption_of = self.caption_of
        self.carousel.set_games(self.library, set())
        lay.addWidget(self.carousel, 1)

        self.note = label("", dim=True)
        self.note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.note.hide()
        lay.addWidget(self.note)

        bottom = QHBoxLayout()
        bottom.setSpacing(16)
        info = QVBoxLayout()
        info.setSpacing(2)
        self.game_title = ElidedLabel(bold=True, size=22)
        self.game_sub = ElidedLabel(dim=True)
        info.addWidget(self.game_title)
        info.addWidget(self.game_sub)
        bottom.addLayout(info, 1)

        self.auto_hub = Switch(tr("Включать режим вместе с игрой"))  # и на главном экране, и в настройках
        self.auto_hub.setChecked(bool(self.app.settings.get("perf_auto", False)))
        self.auto_hub.toggled.connect(self.on_auto_on)
        bottom.addWidget(self.auto_hub, 0, Qt.AlignmentFlag.AlignVCenter)
        self.toggle_btn = self.big_button("", self.on_toggle)
        bottom.addWidget(self.toggle_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.play_btn = self.big_button("", self.on_button)
        bottom.addWidget(self.play_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(bottom)
        return hub

    def build_settings(self):
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(28, 22, 28, 12)
        outer.setSpacing(12)

        head = QHBoxLayout()
        back = button("←  " + tr("К играм"), self.on_back, ghost=True)
        back.setMinimumHeight(34)
        back.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        head.addWidget(back, 0, Qt.AlignmentFlag.AlignVCenter)
        head.addSpacing(14)
        titles = QVBoxLayout()
        titles.setSpacing(2)
        titles.addWidget(Heading(tr("Игровой хаб").upper(), 11, "accent", 3.0), 0, Qt.AlignmentFlag.AlignLeft)
        titles.addWidget(Heading(tr("Настройки режима").upper(), 24, "text", 2.0), 0, Qt.AlignmentFlag.AlignLeft)
        head.addLayout(titles)
        head.addStretch(1)
        head.addWidget(KeyHint("Esc", tr("назад")), 0, Qt.AlignmentFlag.AlignVCenter)
        outer.addLayout(head)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        anim.smooth_scroll(scroll)
        outer.addWidget(scroll, 1)
        body = QWidget()
        scroll.setWidget(body)
        lay = QVBoxLayout(body)
        lay.setContentsMargins(0, 4, 10, 14)
        lay.setSpacing(10)

        lay.addWidget(label(tr("Готовит компьютер к игре или тяжёлой работе одной кнопкой, а при выключении "
                               "возвращает схему питания и уведомления как были."), dim=True))
        lay.addSpacing(4)

        lay.addWidget(SectionTitle(tr("При включении").upper()))
        self.option(lay, "⚡", tr("Схема питания: высокая производительность"),
                    tr("Процессор и видеокарта работают на полную. При выключении возвращается прежняя схема."),
                    "perf_power", True)
        self.option(lay, "☾", tr("Выключить уведомления Windows"),
                    tr("Всплывающие уведомления не мешают в игре. Если они не пропали сразу, "
                       "перезапусти Проводник или компьютер."), "perf_dnd", False)
        self.option(lay, "▲", tr("Поднимать приоритет играм из библиотеки"),
                    tr("Запущенным играм из библиотеки на главном экране поднимается приоритет процесса."),
                    "perf_priority", True)
        lay.addSpacing(6)

        lay.addWidget(SectionTitle(tr("Автоматика").upper()))
        self.auto_row = self.option(lay, "▶", tr("Включать режим вместе с игрой"),
                                    tr("Запустил игру из библиотеки, и режим включается сам."),
                                    "perf_auto", False, self.on_auto_on)
        self.option(lay, "⏻", tr("Выключать режим, когда игры закрыты"),
                    tr("Закрылась последняя игра из библиотеки: схема питания и уведомления возвращаются сами. "
                       "Работает и для режима, включённого вручную."), "perf_auto_off", True)
        lay.addSpacing(6)

        lay.addWidget(SectionTitle(tr("Библиотека и итог").upper()))
        self.option(lay, "★", tr("Последняя игра стоит первой"),
                    tr("Игра, в которую играли последней, в карусели идёт первой. Время за неделю и день последнего "
                       "запуска видно на карточке."), "perf_sort_recent", True)
        self.option(lay, "≡", tr("Показывать итог при выключении режима"),
                    tr("Окно с тем, что режим сделал и сколько проработал. Программы, которые режим закрыл, "
                       "предлагается вернуть в любом случае."), "perf_summary", True)
        lay.addSpacing(6)

        lay.addWidget(SectionTitle(tr("Диспетчер задач").upper()))
        self.option(lay, "▤", tr("Встроенный диспетчер процессов"),
                    tr("Нажатие на «Процессор» и «Память» открывает свой список процессов с нагрузкой и памятью. "
                       "Выключено: открывается системный Диспетчер задач Windows."), "perf_builtin_tm", False)
        lay.addSpacing(6)

        lay.addWidget(SectionTitle(tr("Закрывать программы").upper()))
        card, inner = self.card()
        inner.setContentsMargins(20, 16, 20, 18)
        inner.setSpacing(12)
        inner.addWidget(label(tr("Эти программы закрываются при включении режима. Закрытие принудительное: "
                                 "несохранённые данные пропадут. После выключения режима хаб предложит запустить их снова."), dim=True))
        holder = QWidget()
        flow = FlowLayout(8, 8)
        holder.setLayout(flow)
        inner.addWidget(holder)
        self.chips["perf_kill"] = flow
        lay.addWidget(card)
        self.fill_list("perf_kill")
        lay.addStretch(1)
        return page

    def option(self, layout, glyph, title, desc, key, default, on_change=None):
        """Строка-переключатель настройки key."""
        row = OptionRow(glyph, title, desc, self.app.settings.get(key, default))
        row.toggled.connect(on_change if on_change is not None else (lambda value, k=key: self.set_option(k, value)))
        layout.addWidget(row)
        return row

    def on_auto_on(self, value):
        """«Включать вместе с игрой» есть и на главном экране, и в настройках: держим их одинаковыми."""
        self.set_option("perf_auto", value)
        self.auto_hub.blockSignals(True)
        self.auto_hub.setChecked(bool(value))
        self.auto_hub.blockSignals(False)
        self.auto_hub.update()
        self.auto_row.set_checked(value)

    def on_back(self):
        sounds.play("nav")
        self.show_hub()

    # --- настройки (список программ на закрытие) ---
    def save(self):
        storage.save_settings(self.app.settings)

    def set_option(self, key, value):
        self.app.settings[key] = bool(value)
        self.save()
        sounds.play("toggle_on" if value else "toggle_off")

    def items(self, key):
        return list(self.app.settings.get(key) or [])

    def fill_list(self, key):
        """Плашки с программами: у каждой крестик (убрать), в конце плашка «+ Добавить»."""
        flow = self.chips[key]
        while flow.count():
            item = flow.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        holder = flow.parentWidget()
        for name in self.items(key):
            chip = Chip(name)
            chip.removed.connect(lambda n=name, k=key: self.remove_from(k, n))
            flow.addWidget(chip)
            chip.show()
        add = Chip("+  " + tr("Добавить программу"), add=True)
        add.clicked.connect(lambda k=key: self.add_to(k))
        flow.addWidget(add)
        add.show()
        flow.invalidate()
        holder.updateGeometry()

    def add_to(self, key):
        dialog = ProcessPicker(self, self.items(key), hide_protected=(key == "perf_kill"))
        if dialog.exec() != QDialog.DialogCode.Accepted or not dialog.result_name:
            return
        name = dialog.result_name
        if key == "perf_kill" and perf_mode.is_protected(name):
            dialogs.warning(self, tr("Режим производительности"),
                            tr("«{v}» закрывать нельзя: без неё Windows или сам лаунчер перестанут работать как надо",
                               v=name))
            return
        items = self.items(key)
        if name.lower() in (i.lower() for i in items):
            return
        items.append(name)
        self.app.settings[key] = items  # новый список, а не правка общего значения по умолчанию
        self.save()
        sounds.play("tile_add")
        self.fill_list(key)

    def remove_from(self, key, name):
        items = [i for i in self.items(key) if i.lower() != name.lower()]
        self.app.settings[key] = items
        self.save()
        sounds.play("tile_delete")
        self.fill_list(key)

    # --- библиотека игр ---
    def make_icon(self, path):
        """Значок из .exe (256 px) в папку icons. Возвращает имя файла или пустую строку."""
        if not path:
            return ""
        try:
            image = icon_tools.extract_icon(path)
            return icon_tools.save_png(image) if image is not None else ""
        except Exception:  # noqa: BLE001  значок не должен мешать добавить игру
            return ""

    def new_game(self, path, exe=None):
        exe = exe or os.path.basename(path)
        return {"name": os.path.splitext(exe)[0] or exe, "path": path or "", "exe": exe, "icon": self.make_icon(path)}

    def load_library(self):
        """Библиотека из настроек. Игры, которые раньше были просто списком имён процессов (perf_games),
        переезжают в неё: путь берём у запущенной программы, значок — из её файла."""
        s = self.app.settings
        stored = s.get("perf_library") or []
        lib = []
        for g in stored:
            if not isinstance(g, dict):
                continue
            path = g.get("path") or ""
            exe = os.path.basename(path.replace("\\", "/")) or g.get("exe") or ""
            if exe:
                item = {"name": g.get("name") or os.path.splitext(exe)[0], "path": path, "exe": exe,
                        "icon": g.get("icon") or ""}
                extra = [perf_mode.normalize(e) for e in (g.get("extra") or []) if isinstance(e, str) and e.strip()]
                if extra:   # дополнительные процессы игры (игры из лаунчеров)
                    item["extra"] = extra
                    if g.get("launcher_only"):
                        item["launcher_only"] = True
                lib.append(item)
        known = {exe_key(g["exe"]) for g in lib}
        for raw in s.get("perf_games") or []:
            exe = perf_mode.normalize(raw)
            if exe and exe_key(exe) not in known:
                known.add(exe_key(exe))
                lib.append(self.new_game(perf_mode.exe_path(exe), exe))
        if s.get("perf_sort_recent", True):   # последняя запущенная игра первой, остальные в прежнем порядке
            lib.sort(key=lambda g: -playtime.last_played(s, playtime.game_key(g)))
        self.library = lib
        if lib != stored:
            self.save_library()

    def save_library(self):
        s = self.app.settings
        s["perf_library"] = [dict(g) for g in self.library]
        s["perf_games"] = perf_mode.library_names(self.library)  # по этому списку работают приоритет и автовключение
        self.save()

    def reload_carousel(self):
        self.carousel.set_games(self.library, self.running_games())
        self.update_selected()
        self.update_stats(force_games=True)

    def running_games(self):
        try:
            return perf_mode.running_names(perf_mode.library_names(self.library))
        except Exception:  # noqa: BLE001  не вышло опросить процессы: просто не показываем «запущена»
            return set()

    def caption_of(self, game):
        """«12 ч за неделю · играл вчера» для карточки или пустая строка, если ещё не играли."""
        return playtime.card_caption(self.app.settings, playtime.game_key(game))

    def open_taskmgr(self, focus):
        """Нажали «Процессор» или «Память»: системный Диспетчер задач или свой (настройка хаба)."""
        sounds.play("nav")
        if self.app.settings.get("perf_builtin_tm", False):
            from proc_view import TaskManagerWindow
            window = getattr(self, "tm_window", None)
            if window is not None and isValid(window):
                window.sort_by(2 if focus == "cpu" else 3)
                window.show()
                window.raise_()
                window.activateWindow()
                return
            self.tm_window = TaskManagerWindow(self, focus)
            self.tm_window.show()
            return
        try:
            os.startfile("taskmgr.exe")   # ShellExecute: Windows сама спросит подтверждение, если нужны права
        except (OSError, AttributeError):
            self.say(tr("Не удалось открыть Диспетчер задач"))

    def current_game(self):
        i = self.carousel.target
        return self.library[i] if i < len(self.library) else None

    def pick_exe(self):
        path, _ = QFileDialog.getOpenFileName(
            self, tr("Выбери .exe игры"), "", f"{tr('Программы')} (*.exe);;{tr('Все файлы')} (*.*)")
        return os.path.normpath(path) if path else ""

    def resolve_target(self, path):
        """Ярлык из поиска ведёт на игру: берём настоящий .exe (по нему узнаём, что игра запущена)."""
        if os.path.splitext(path)[1].lower() == ".lnk" and hasattr(icon_tools, "_lnk_info"):
            try:
                target = icon_tools._lnk_info(path)[2]
            except Exception:  # noqa: BLE001  не вышло прочитать ярлык: оставим сам ярлык
                target = ""
            if target and target.lower().endswith(".exe") and os.path.isfile(target):
                return os.path.normpath(target)
        return path

    def add_search(self):
        """Главный способ добавить игру: тот же поиск по названию, что в главном окне
        (ярлыки из «Пуска», реестр, поиск на диске, «Обзор…»)."""
        dialog = add_program.AddProgramDialog(self, [g.get("path") for g in self.library])
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        for name, path in dialog.chosen:
            target = self.resolve_target(path)
            self.add_game(target, icon_from=path, title=name)

    def add_menu(self):
        menu = QMenu(self)
        from_search = menu.addAction(tr("Найти по названию…"))
        from_file = menu.addAction(tr("Выбрать .exe файл…"))
        from_running = menu.addAction(tr("Из запущенных программ…"))
        chosen = menu.exec(QCursor.pos())
        if chosen is from_search:
            self.add_search()
        elif chosen is from_file:
            path = self.pick_exe()
            if path:
                self.add_game(path)
        elif chosen is from_running:
            dialog = ProcessPicker(self, [g["exe"] for g in self.library], hide_protected=True)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.result_name:
                self.add_game(perf_mode.exe_path(dialog.result_name), dialog.result_name)

    def add_game(self, path, exe=None, icon_from=None, title=None):
        exe = exe or os.path.basename(path)
        for i, game in enumerate(self.library):
            if exe_key(game["exe"]) == exe_key(exe):
                self.carousel.go(i)
                self.say(tr("«{v}» уже в библиотеке", v=game["name"]))
                return
        game = self.new_game(path, exe)
        if title:
            game["name"] = title
        if icon_from and icon_from != path:  # у ярлыка значок бывает лучше, чем у самого .exe
            icon = self.make_icon(icon_from)
            if icon:
                if game.get("icon"):
                    tile_icons.remove_if_unused(game["icon"], [])
                game["icon"] = icon
        self.library.append(game)
        self.save_library()
        sounds.play("tile_add")
        self.reload_carousel()
        self.carousel.go(len(self.library) - 1)
        self.update_selected()

    def relink(self, game, path):
        """Указать другой файл для игры (например, после переезда папки): значок берётся из нового файла."""
        old_icon = game.get("icon")
        game["path"] = path
        game["exe"] = os.path.basename(path)
        game["icon"] = self.make_icon(path)
        if old_icon:
            tile_icons.remove_if_unused(old_icon, [])
        self.save_library()
        self.reload_carousel()

    def remove_game(self, index):
        game = self.library[index]
        if not dialogs.ask(self, tr("Режим производительности"),
                           tr("Убрать «{v}» из библиотеки? Сама игра не удаляется.", v=game["name"])):
            return
        del self.library[index]
        sounds.play("tile_delete")
        if game.get("icon"):
            tile_icons.remove_if_unused(game["icon"], [])
        self.save_library()
        self.reload_carousel()

    def show_in_folder(self, game):
        path = game.get("path") or ""
        if os.path.isfile(path):
            try:
                subprocess.Popen(["explorer", f"/select,{os.path.normpath(path)}"])
            except OSError:
                pass

    # --- запуск игры ---
    def launch(self, path):
        folder = os.path.dirname(path)
        try:
            os.startfile(path, cwd=folder)  # игры часто ищут свои файлы рядом: запускаем из их папки
        except TypeError:
            os.startfile(path)              # старый Python: без параметра cwd

    def play(self, game):
        path = game.get("path") or ""
        if not os.path.isfile(path):
            path = self.pick_exe()
            if not path:
                return
            self.relink(game, path)
        try:
            self.launch(path)
        except OSError as error:
            dialogs.error(self, tr("Режим производительности"), tr("Не удалось запустить игру: {v}", v=error))
            return
        sounds.play("launch")
        playtime.touch(self.app.settings, playtime.game_key(game))   # «играл сегодня» видно сразу
        self.app.playtime.dirty = True
        self.app.perf_expect_game()   # игра ещё грузится: по её закрытию режим выключится сам
        if self.app.performance_is_on():
            self.say(tr("Игра запускается, режим уже включён"))
        else:
            text, _error = self.app.toggle_performance(True)  # игра уже стартовала: схема и закрытие идут параллельно
            self.say(text)
        for ms in (2500, 5000, 9000):   # игра появляется не сразу: кнопка станет «Закрыть игру», как только процесс виден
            QTimer.singleShot(ms, self.poll_games)
        for ms in (6000, 20000):  # приоритет можно поднять, только когда процесс игры уже появился
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(self.boost_games)
            timer.start(ms)
        self.refresh()

    def boost_games(self):
        if self.app.performance_is_on() and self.app.settings.get("perf_priority", True):
            perf_mode.boost_priority(self.app.settings.get("perf_games") or [], self.app._perf_boosted)

    # --- действия ---
    def on_carousel_changed(self, _index):
        sounds.play("select")
        self.update_selected()

    def game_running(self, game):
        return game is not None and perf_mode.is_game_running(game, self.carousel.running)

    def on_primary(self):
        """Клик по карточке, Enter и пробел: запустить игру. Запущенную игру отсюда не закрываем (случайно не заденешь)."""
        game = self.current_game()
        if game is None:
            self.add_search()
        elif self.game_running(game):
            self.say(tr("«{v}» уже запущена. Закрыть её можно кнопкой «Закрыть игру».", v=game["name"]))
        else:
            self.play(game)

    def on_button(self):
        """Большая кнопка: «Играть» или, если игра уже запущена, «Закрыть игру»."""
        game = self.current_game()
        if self.game_running(game):
            self.close_game(game)
        else:
            self.on_primary()

    # --- закрытие игры ---
    def close_game(self, game):
        """Сначала вежливо (игра успевает сохраниться), потом, если не вышло, принудительно и только после подтверждения."""
        if self._closing is not None:
            return
        exes = perf_mode.game_exes(game)
        if not exes or all(perf_mode.is_protected(e) for e in exes):
            dialogs.warning(self, tr("Режим производительности"), tr("Эту программу закрывать нельзя."))
            return
        if not dialogs.ask(self, tr("Закрыть игру"),
                           tr("Закрыть «{v}»?\n\nИгре отправится обычный запрос на закрытие, как крестиком: "
                              "она сможет сохраниться. Если игра этого не сделает сама, несохранённый "
                              "прогресс может пропасть.", v=game["name"])):
            return
        sent = perf_mode.request_close(exes)
        if sent == 0:
            self.finish_close(game, waited=False)   # окна, которое можно закрыть вежливо, нет
            return
        sounds.play("nav")
        self.say(tr("Просим «{v}» закрыться… Жду до {n} секунд.", v=game["name"], n=CLOSE_WAIT_S))
        self._closing = {"game": game, "left": CLOSE_WAIT_S * 2}
        self.play_btn.setEnabled(False)
        self.play_btn.setText("■  " + tr("Закрывается…"))
        self.close_timer.start()

    def on_close_tick(self):
        state = self._closing
        if state is None:
            self.close_timer.stop()
            return
        game = state["game"]
        if not perf_mode.pids_of(perf_mode.game_exes(game)):
            self.close_timer.stop()
            self._closing = None
            self.play_btn.setEnabled(True)
            sounds.play("command_ok")
            self.say(tr("«{v}» закрыта.", v=game["name"]))
            self.poll_games()
            return
        state["left"] -= 1
        if state["left"] <= 0:
            self.close_timer.stop()
            self._closing = None
            self.play_btn.setEnabled(True)
            self.finish_close(game, waited=True)

    def finish_close(self, game, waited):
        """Игра не закрылась вежливо (или закрывать вежливо нечем): предлагаем завершить процесс принудительно."""
        self.poll_games()
        if not self.game_running(game):
            return
        reason = (tr("«{v}» не закрылась за {n} секунд.", v=game["name"], n=CLOSE_WAIT_S) if waited
                  else tr("У «{v}» нет окна, которое можно закрыть вежливо.", v=game["name"]))
        if not dialogs.ask(self, tr("Закрыть игру"),
                           reason + tr("\n\nЗавершить её принудительно? Всё несохранённое в игре будет потеряно.")):
            self.say(tr("Игра осталась запущенной."))
            return
        count, error = perf_mode.force_close(perf_mode.game_exes(game))
        self.poll_games()
        if error and not count:
            dialogs.error(self, tr("Закрыть игру"), tr("Не удалось завершить «{v}»: {e}", v=game["name"], e=error))
        else:
            sounds.play("tile_delete")
            self.say(tr("«{v}» завершена принудительно.", v=game["name"]))

    def poll_games(self):
        """Сразу спросить у системы, какие игры запущены (не ждать очередного опроса), и обновить кнопку."""
        running = self.running_games()
        self.carousel.set_running(running)
        active = sum(1 for g in self.library if perf_mode.is_game_running(g, running))
        self.card_games.set(f"{active} / {len(self.library)}")
        if self._closing is None:
            self.update_selected()

    def on_menu(self, index, point):
        if index >= len(self.library):
            self.carousel.go(index)
            self.add_menu()
            return
        game = self.library[index]
        menu = QMenu(self)
        play = menu.addAction(tr("Играть"))
        show = menu.addAction(tr("Показать в папке"))
        show.setEnabled(os.path.isfile(game.get("path") or ""))
        relink = menu.addAction(tr("Указать другой файл…"))
        procs = menu.addAction(tr("Процессы игры…"))
        menu.addSeparator()
        remove = menu.addAction(tr("Убрать из библиотеки"))
        chosen = menu.exec(point)
        if chosen is play:
            self.carousel.go(index)
            self.play(game)
        elif chosen is show:
            self.show_in_folder(game)
        elif chosen is relink:
            path = self.pick_exe()
            if path:
                self.relink(game, path)
        elif chosen is procs:
            self.edit_processes(game)
        elif chosen is remove:
            self.remove_game(index)

    def edit_processes(self, game):
        """Привязать к карточке процессы игры (игры из Steam, Epic и других лаунчеров)."""
        from perf_dialogs import GameProcessesDialog

        def changed():
            self.save_library()   # perf_games обновится: по нему работают приоритет и автовключение
            self.reload_carousel()

        GameProcessesDialog(self, game, changed).exec()

    def on_toggle(self):
        self.toggle_btn.setEnabled(False)  # закрытие программ и смена схемы занимают заметное время
        try:
            text, _error = self.app.toggle_performance(None)
        finally:
            self.toggle_btn.setEnabled(True)
        self.refresh()
        self.say(text)

    def say(self, text):
        self.note.setText(text)
        self.note.show()
        self.note_timer.start(7000)

    # --- состояние ---
    def refresh(self):
        """Показать, включён ли режим сейчас (его могли включить командой или автоматически)."""
        on = self.app.performance_is_on()
        self.pill.set(on, tr("Режим включён").upper() if on else tr("Режим выключен").upper())
        self.toggle_btn.setText(tr("Выключить режим") if on else tr("Включить режим"))
        self.toggle_btn.setProperty("active", on)
        repolish(self.toggle_btn)
        self.update_selected()
        self.power_timer.start(0)

    def update_selected(self):
        game = self.current_game()
        if game is not None:
            self.game_title.set_full(game["name"])
            path = game.get("path") or tr("Путь не указан: нажми «Играть» и выбери .exe")
            caption = self.caption_of(game)
            self.game_sub.set_full(f"{caption}    ·    {path}" if caption else path)
            if self._closing is None:
                self.play_btn.setText("■  " + tr("Закрыть игру") if self.game_running(game) else "▶  " + tr("Играть"))
        else:
            self.game_title.set_full(tr("Добавить игру"))
            self.game_sub.set_full(tr("Начни вводить название игры: найдём её в «Пуске», реестре или на диске"))
            self.play_btn.setText("+  " + tr("Добавить"))
            self.play_btn.setEnabled(True)

    def update_power(self):
        guid = powerplan.active_scheme()
        high = (powerplan.HIGH_PERFORMANCE, self.app.settings.get("perf_scheme"))
        if guid is None:
            name = "—"
        elif guid in high:
            name = tr("Высокая")
        elif guid == powerplan.BALANCED:
            name = tr("Сбалансированная")
        elif guid == powerplan.ULTIMATE:
            name = tr("Максимальная")
        else:
            name = tr("Другая")
        self.card_power.set(name)

    def update_stats(self, force_games=False):
        if not force_games and (not self.isVisible() or self.stack.currentIndex() != 0):
            return
        ps = proc_tools._psutil()
        if ps is not None:
            cpu = ps.cpu_percent(None)
            mem = ps.virtual_memory()
            self.card_cpu.set(f"{cpu:.0f}%", cpu / 100)
            self.card_ram.set(f"{mem.percent:.0f}%", mem.percent / 100,
                              f"{mem.used / 1024 ** 3:.1f} / {mem.total / 1024 ** 3:.1f} {tr('ГБ')}")
        else:
            self.card_cpu.set("—")
            self.card_ram.set("—")
        self._tick += 1
        if force_games or self._tick % 2 == 0:  # список процессов дороже: опрашиваем реже
            running = self.running_games()
            self.carousel.set_running(running)
            active = sum(1 for g in self.library if perf_mode.is_game_running(g, running))
            self.card_games.set(f"{active} / {len(self.library)}")
            if self._closing is None:
                self.update_selected()

    # --- страницы ---
    def show_settings(self):
        sounds.play("nav")
        self.stack.setCurrentIndex(1)
        anim.fade_widget(self.stack.currentWidget())

    def show_hub(self):
        self.stack.setCurrentIndex(0)
        anim.fade_widget(self.stack.currentWidget())
        self.setFocus()
        self.update_stats(force_games=True)

    def keyPressEvent(self, event):
        key = event.key()
        if self.stack.currentIndex() == 1:
            if key == Qt.Key.Key_Escape:
                self.on_back()
                return
            super().keyPressEvent(event)
            return
        if key in (Qt.Key.Key_Left, Qt.Key.Key_A):
            self.carousel.step(-1)
        elif key in (Qt.Key.Key_Right, Qt.Key.Key_D):
            self.carousel.step(1)
        elif key == Qt.Key.Key_Home:
            self.carousel.go(0)
        elif key == Qt.Key.Key_End:
            self.carousel.go(self.carousel.count() - 1)
        elif key in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.on_primary()
        elif key == Qt.Key.Key_Delete and self.current_game() is not None:
            self.remove_game(self.carousel.target)
        elif key == Qt.Key.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        """Окно без системной шапки: тащим за верхнюю полосу (заголовок и пустое место справа от него)."""
        frameless = bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)
        if frameless and event.button() == Qt.MouseButton.LeftButton and event.position().y() < DRAG_HEIGHT:
            handle = self.windowHandle()
            if handle is not None and handle.startSystemMove():
                return
        super().mousePressEvent(event)

    # --- окно ---
    def main_size(self):
        """Ширина прежняя, высота как у главного окна (но не меньше, чем нужно содержимому, и не больше экрана)."""
        main = self.app.geometry()
        screen = QGuiApplication.screenAt(main.center()) or QGuiApplication.primaryScreen()
        area = screen.availableGeometry()
        return min(WIDTH, area.width()), max(MIN_HEIGHT, min(main.height(), area.height()))

    def apply_size(self, framed):
        width, height = self.main_size()
        if framed:   # с системной рамкой окно можно тянуть
            self.setMinimumSize(min(MIN_WIDTH, width), MIN_HEIGHT)
            self.setMaximumSize(16777215, 16777215)
            self.resize(width, height)
        else:        # без рамки тянуть нечем: размер фиксированный
            self.setFixedSize(width, height)

    def apply_frame(self):
        """Настройку «системная рамка» переключили при открытом окне: пересоздаём окно на том же месте."""
        framed = bool(self.app.settings.get("perf_frame", False))
        if framed == (not bool(self.windowFlags() & Qt.WindowType.FramelessWindowHint)):
            return
        centre = self.frameGeometry().center()
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, not framed)
        self.border.setVisible(not framed)
        self.apply_size(framed)
        self.create()                      # рамка появляется только у созданного окна: без этого не узнать её размер
        self.move_centre_to(centre)
        self.show()
        self.raise_()
        self.activateWindow()

    def move_centre_to(self, centre):
        frame = self.frameGeometry()
        self.move(self.pos() + (centre - frame.center()))

    def center(self):
        """Встаёт ровно по центру главного окна (рамки учитываются у обоих)."""
        self.create()
        self.move_centre_to(self.app.frameGeometry().center())

    def showEvent(self, event):
        super().showEvent(event)
        self.setFocus()

    def bring_to_front(self):
        self.setWindowState((self.windowState() & ~Qt.WindowState.WindowMinimized) | Qt.WindowState.WindowActive)
        self.show()
        self.raise_()
        self.activateWindow()
