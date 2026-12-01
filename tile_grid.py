# tile_grid.py
"""Сетка плиток на PySide6. Только рисует. Что делать по клику, решает окно (app.py).
Каждая плитка — один виджет TileButton, который рисует себя сам (цвет, иконка, название, рамка, подпись).
Служебные плитки «+» и поиск рисуются линиями, но если в папке темы лежит plus.png или search.png, рисуется картинка."""

import textwrap

from PySide6.QtCore import (QAbstractAnimation, QEasingCurve, QEvent, QObject, QPoint, QPointF, QRect, QRectF, QSize, Qt,
                            QTimer, QVariantAnimation)
from PySide6.QtGui import QColor, QPainter, QPen, QPixmap
from PySide6.QtWidgets import QApplication, QFrame, QScrollArea, QWidget

import anim
import backdrop_view
import surface
import sounds
import theme
from i18n import tr
import tile_icons

DRAG_DISTANCE = 8     # на сколько px надо сдвинуть мышь, чтобы это стало перетаскиванием, а не кликом
EDGE = 40             # у верхнего и нижнего края области плиток перетаскивание прокручивает сетку
SCROLL_DELAY = 50     # как часто прокручиваем, мс
SCROLL_STEP = 14      # на сколько px за один шаг
LIFT_PAD = 14         # запас вокруг приподнятой плитки под увеличение и тень, px


SPECIAL_TILES = 2  # максимум служебных плиток: «+» (позиция 0) и поиск (позиция 1)


def special_count(settings):
    """Сколько служебных плиток сейчас: если «+» сам открывает поиск (add_tile_mode = search),
    отдельная плитка поиска не нужна — остаётся одна «+»."""
    return 1 if settings.get("add_tile_mode", "file") == "search" else SPECIAL_TILES


def gap():
    """Отступ вокруг плиток из темы; между плитками он вдвое больше."""
    return theme.shape("tile_gap")


class SelectionFrame(QWidget):
    """Рамка выбора: одна на всю сетку. Плитки её не рисуют: рамка плавно едет от плитки к плитке."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)  # клики проходят к плитке под ней
        self.color = QColor("#ffffff")
        self.width_px = 3  # по умолчанию; настоящая толщина из темы ставится в paintEvent
        self.hide()

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        width = theme.shape("select_width")
        half = width / 2
        radius = theme.shape("tile_radius")
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(self.color, width))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(half, half, -half, -half), radius, radius)


def snapshot(widget):
    """Картинка виджета с прозрачным фоном (для уходящей и приподнятой плитки)."""
    ratio = widget.devicePixelRatioF()
    pm = QPixmap(max(1, int(widget.width() * ratio)), max(1, int(widget.height() * ratio)))
    pm.setDevicePixelRatio(ratio)
    pm.fill(Qt.GlobalColor.transparent)
    widget.render(pm)
    return pm


class _Floater(QWidget):
    """Плавающая картинка плитки поверх сетки: уходящая плитка (гаснет) или приподнятая при перетаскивании
    (увеличена, с тенью и жёлтой каёмкой). Для мыши прозрачна. Масштаб считается вокруг центра квадрата плитки."""

    def __init__(self, parent, pixmap, square, pad=0):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        ratio = pixmap.devicePixelRatio() or 1.0
        self.pm = pixmap
        self.square = square
        self.pad = pad
        self.k = 1.0          # масштаб
        self.opacity = 1.0
        self.lift = 0.0       # 0 — лежит на сетке, 1 — приподнята (тень и каёмка)
        self._gen = 0
        self._anim = None
        self.resize(int(pixmap.width() / ratio) + 2 * pad, int(pixmap.height() / ratio) + 2 * pad)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        p.setOpacity(self.opacity)
        c = self.pad + self.square / 2
        p.translate(c, c)
        p.scale(self.k, self.k)
        p.translate(-c, -c)
        radius = theme.shape("tile_radius")
        square = QRectF(self.pad, self.pad, self.square, self.square)
        if self.lift > 0:  # тень: несколько слоёв, чем дальше от плитки, тем бледнее
            p.setPen(Qt.PenStyle.NoPen)
            for i in range(1, 8):
                shade = QColor(0, 0, 0)
                shade.setAlphaF(0.075 * self.lift * (1 - i / 8))
                p.setBrush(shade)
                p.drawRoundedRect(square.translated(0, 5 * self.lift).adjusted(-i, -i, i, i), radius + i, radius + i)
        p.drawPixmap(QPointF(self.pad, self.pad), self.pm)
        if self.lift > 0:
            p.setOpacity(self.opacity * self.lift)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.color("drag_source")), 2))
            p.drawRoundedRect(square.adjusted(1, 1, -1, -1), radius, radius)

    def tween(self, ms, k=None, opacity=None, lift=None, pos=None,
              easing=QEasingCurve.Type.OutCubic, done=None):
        """За ms миллисекунд доводит масштаб, прозрачность, подъём и положение до заданных (None — не менять).
        done вызывается по окончании, всегда чуть позже (не из текущего обработчика мыши)."""
        self._gen += 1
        gen = self._gen
        if self._anim is not None:
            self._anim.stop()
        start = (self.k, self.opacity, self.lift, QPoint(self.pos()))

        def apply(t):
            if k is not None:
                self.k = start[0] + (k - start[0]) * t
            if opacity is not None:
                self.opacity = start[1] + (opacity - start[1]) * t
            if lift is not None:
                self.lift = start[2] + (lift - start[2]) * t
            if pos is not None:
                self.move(QPoint(round(start[3].x() + (pos.x() - start[3].x()) * t),
                                 round(start[3].y() + (pos.y() - start[3].y()) * t)))
            self.update()

        def finish():
            if gen == self._gen and done is not None:
                done()

        if ms <= 0:
            apply(1.0)
            QTimer.singleShot(0, finish)
            return
        a = QVariantAnimation(self)
        a.setDuration(ms)
        a.setEasingCurve(easing)
        a.setStartValue(0.0)
        a.setEndValue(1.0)
        a.valueChanged.connect(lambda v: apply(float(v)) if gen == self._gen else None)
        a.finished.connect(finish)
        self._anim = a
        a.start()


class _LayoutWatcher(QObject):
    """Следит за размером поля плиток: когда плитки сдвинулись, рамка выбора встаёт на место.
    Отдельный объект, потому что у самого QScrollArea свой eventFilter (прокрутка), его нельзя подменять."""

    def __init__(self, callback, parent):
        super().__init__(parent)
        self.callback = callback

    def eventFilter(self, obj, event):
        if event.type() == QEvent.Type.Resize:
            self.callback()
        return False


class TileButton(QWidget):
    """Плитка (или «+» при is_plus). Рисуется вручную: так работают и иконка над названием, и подпись под плиткой."""

    def __init__(self, grid, parent=None):
        super().__init__(parent)
        self.grid = grid
        self.index = -1          # номер плитки без «+»
        self.tile = None
        self.is_plus = False     # служебная плитка («+» или поиск): без цвета, иконки и перетаскивания
        self.kind = "plus"       # какая служебная: "plus" или "search"
        self.action = None       # что делать по клику на служебной плитке
        self.color = "#2d6a4f"
        self.text = ""
        self.pixmap = None
        self.caption = ""
        self.size_px = 60
        self.caption_h = 0
        self.font_px = 12
        self.small_px = 11
        self.border_w = 0
        self.border_c = "#ffffff"
        self.hovered = False
        self.hover_t = 0.0       # насколько плитка «подсвечена»: 0 — нет, 1 — полностью (плавно меняется)
        self.hover_anim = None
        self.press_k = 1.0       # масштаб плитки: 1 — обычная, меньше — нажата
        self.press_anim = None
        self.appear_t = 1.0      # появление: 0 — не видна, 1 — на месте (меняется при каскаде)
        self.appear_anim = None
        self.appear_timer = None
        self.appear_from = 0.88  # с какого размера плитка вырастает при появлении (у новой плитки меньше)
        self.move_anim = None    # плавный переезд на другое место сетки
        self.drag_hidden = False  # плитку сейчас тащат: на её месте рисуется пустое место-подсказка
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # Tab и стрелки обрабатывает главное окно

    # --- настройка ---
    def configure(self, size, caption_h=0):
        self.size_px = size
        self.caption_h = caption_h
        self.setFixedSize(size, size + (caption_h + 4 if caption_h else 0))

    def set_border(self, width, color=None):
        self.border_w = width
        if color:
            self.border_c = color
        self.update()

    # --- рисование ---
    def paintEvent(self, _event):
        if self.appear_t <= 0.0:
            return  # плитка ещё не появилась (каскад)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        s = self.size_px
        box = QRectF(0, 0, s, s)

        if self.drag_hidden:  # саму плитку несёт плавающая копия, а здесь пока пусто: сюда она встанет
            mark = QColor(theme.color("drag_target"))
            fill = QColor(mark)
            fill.setAlpha(28)
            mark.setAlpha(150)
            pen = QPen(mark, 2)
            pen.setStyle(Qt.PenStyle.DashLine)
            p.setPen(pen)
            p.setBrush(fill)
            radius = theme.shape("tile_radius")
            p.drawRoundedRect(box.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)
            return

        k = self.press_k
        if self.appear_t < 1.0:
            p.setOpacity(self.appear_t)
            k *= self.appear_from + (1 - self.appear_from) * self.appear_t  # при появлении плитка ещё и вырастает
        if k != 1.0:  # масштаб вокруг центра плитки; он не больше 1, поэтому за края виджета не выходит
            c = s / 2
            p.translate(c, c)
            p.scale(k, k)
            p.translate(-c, -c)
        radius = theme.shape("tile_radius")

        t = self.hover_t
        if self.is_plus:
            fill = None
            if t > 0:
                fill = QColor(theme.color("ghost_hover"))
                fill.setAlphaF(fill.alphaF() * t)  # служебная плитка проявляется из прозрачной
            text_color = QColor(theme.color("ghost_text"))
        else:
            base = QColor(self.color)
            fill = anim.blend(base, base.lighter(112), t) if t > 0 else base
            text_color = QColor(theme.tile_text_color(self.color))

        glass = backdrop_view.CURRENT
        if fill is not None:
            if not self.is_plus and glass is not None and glass.paint_item(p, self, box, radius, fill, "tiles"):
                pass   # стеклянная плитка: размытый фон под ней и цвет плитки поверх (стиль поверхности не нужен)
            elif self.is_plus or theme.SURFACE == "flat":
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(fill)
                p.drawRoundedRect(box, radius, radius)
            else:   # выпуклая, вдавленная или объёмная плитка (стиль темы)
                surface.paint(p, box, fill, radius, theme.SURFACE, theme.SURFACE_DEPTH, pressed=self.press_k < 0.995)
        if self.border_w:
            half = self.border_w / 2
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(self.border_c), self.border_w))
            p.drawRoundedRect(box.adjusted(half, half, -half, -half), radius, radius)

        font = p.font()
        if theme.TILE_FONT:
            font.setFamily(theme.TILE_FONT)  # у темы свой шрифт для плиток
        if self.is_plus:
            # Картинка из темы (plus.png и search.png, для режимов _light и _dark свои) заменяет нарисованный значок,
            # как sidebar_<имя>.png заменяет значки боковой панели. Нет файла: значок рисуем линиями.
            custom = theme.image(self.kind, int(s * 0.6))
            if custom is not None:
                ratio = custom.devicePixelRatio() or 1.0
                pw, ph = custom.width() / ratio, custom.height() / ratio
                p.drawPixmap(QPointF((s - pw) / 2, (s - ph) / 2), custom)
                return
            # значки рисуем линиями: символ шрифта сидит не по центру (у него свой базовый уровень)
            pen = QPen(text_color, max(2.0, s * 0.045))
            if self.kind == "search":  # лупа: кружок и ручка вниз вправо
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                p.setPen(pen)
                p.setBrush(Qt.BrushStyle.NoBrush)
                r = s * 0.13
                cx = cy = s / 2 - r * 0.35
                p.drawEllipse(QPointF(cx, cy), r, r)
                edge = r * 0.7071
                p.drawLine(QPointF(cx + edge, cy + edge), QPointF(cx + edge + s * 0.1, cy + edge + s * 0.1))
                return
            half = s * 0.15
            pen.setCapStyle(Qt.PenCapStyle.FlatCap)
            p.setPen(pen)
            p.drawLine(QPointF(s / 2 - half, s / 2), QPointF(s / 2 + half, s / 2))
            p.drawLine(QPointF(s / 2, s / 2 - half), QPointF(s / 2, s / 2 + half))
            return

        font.setPixelSize(self.font_px)
        p.setFont(font)
        p.setPen(text_color)
        flags = Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap
        pm = self.pixmap
        if pm is not None:
            ratio = pm.devicePixelRatio() or 1.0
            pw, ph = pm.width() / ratio, pm.height() / ratio
            if self.text:
                # высота текста: если иконка с текстом не помещаются, иконку уменьшаем
                th = p.fontMetrics().boundingRect(QRect(0, 0, int(s - 8), 10000), int(flags), self.text).height()
                avail = s - 8 - th - 2
                if ph > avail:
                    new = max(16, int(avail))
                    pm = pm.scaled(int(new * ratio), int(new * ratio), Qt.AspectRatioMode.KeepAspectRatio,
                                   Qt.TransformationMode.SmoothTransformation)
                    pm.setDevicePixelRatio(ratio)
                    pw, ph = pm.width() / ratio, pm.height() / ratio
                top = max(4.0, (s - ph - 2 - th) / 2)
                p.drawPixmap(QPointF((s - pw) / 2, top), pm)
                y = top + ph + 2
                p.drawText(QRectF(4, y, s - 8, th + 2), Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop
                           | Qt.TextFlag.TextWordWrap, self.text)
            else:
                p.drawPixmap(QPointF((s - pw) / 2, (s - ph) / 2), pm)
        else:
            p.drawText(QRectF(4, 4, s - 8, s - 8), flags, self.text)

        if self.caption_h and self.caption:
            small = p.font()
            small.setPixelSize(self.small_px)
            p.setFont(small)
            p.setPen(QColor(theme.color("caption")))
            p.drawText(QRectF(0, s + 4, s, self.caption_h),
                       Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap,
                       self.caption)

    # --- нажатие и появление ---
    def set_pressed(self, down):
        """Плитка чуть уменьшается при нажатии и пружинит обратно при отпускании."""
        d = anim.duration(anim.PRESS_MS if down else anim.RELEASE_MS)
        if d <= 0 or not anim.enabled("fx_press"):
            return  # анимации выключены
        if self.press_anim is None:
            self.press_anim = QVariantAnimation(self)
            self.press_anim.valueChanged.connect(self._set_press_k)
        a = self.press_anim
        a.stop()
        a.setDuration(d)
        a.setEasingCurve(QEasingCurve.Type.OutCubic if down else QEasingCurve.Type.OutBounce)
        a.setStartValue(float(self.press_k))
        a.setEndValue(anim.PRESS_SCALE if down else 1.0)
        a.start()

    def _set_press_k(self, value):
        self.press_k = float(value)
        self.update()

    def stop_press(self):
        """Сразу вернуть обычный размер (перед снимком для перетаскивания)."""
        if self.press_anim is not None:
            self.press_anim.stop()
        self.press_k = 1.0
        self.update()

    # --- переезд по сетке ---
    def is_gliding(self):
        return self.move_anim is not None and self.move_anim.state() == QAbstractAnimation.State.Running

    def glide_to(self, pos, ms):
        """Плавно переехать на место pos (координаты в поле плиток). Если уже едем туда же, ничего не меняем."""
        pos = QPoint(pos)
        a = self.move_anim
        if a is not None and a.state() == QAbstractAnimation.State.Running:
            if a.endValue() == pos:
                return
            a.stop()
        if self.pos() == pos:
            return
        if ms <= 0:
            self.move(pos)
            self.grid.tile_moved(self)
            return
        if a is None:
            a = self.move_anim = QVariantAnimation(self)
            a.setEasingCurve(QEasingCurve.Type.OutCubic)
            a.valueChanged.connect(self._set_pos)
        a.setDuration(ms)
        a.setStartValue(QPoint(self.pos()))
        a.setEndValue(pos)
        a.start()

    def _set_pos(self, value):
        self.move(value)
        self.grid.tile_moved(self)

    def start_appear(self, delay, duration):
        """Плитка скрывается и через delay мс проявляется за duration мс (каскад при показе сетки)."""
        self.appear_t = 0.0
        self.update()
        if self.appear_anim is None:
            self.appear_anim = QVariantAnimation(self)
            self.appear_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.appear_anim.valueChanged.connect(self._set_appear_t)
            self.appear_timer = QTimer(self)
            self.appear_timer.setSingleShot(True)
            self.appear_timer.timeout.connect(self.appear_anim.start)
        self.appear_anim.stop()
        self.appear_timer.stop()
        self.appear_anim.setDuration(duration)
        self.appear_anim.setStartValue(0.0)
        self.appear_anim.setEndValue(1.0)
        self.appear_timer.start(max(0, int(delay)))

    def _set_appear_t(self, value):
        self.appear_t = float(value)
        self.update()

    # --- мышь ---
    def fade_hover(self, target):
        """Плавно довести подсветку до target (1.0 — наведено, 0.0 — нет)."""
        d = anim.duration(anim.HOVER_MS)
        if d <= 0:
            if self.hover_anim is not None:
                self.hover_anim.stop()
            self.hover_t = target
            self.update()
            return
        if self.hover_anim is None:
            self.hover_anim = QVariantAnimation(self)
            self.hover_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.hover_anim.valueChanged.connect(self.set_hover_t)
        self.hover_anim.stop()
        self.hover_anim.setDuration(d)
        self.hover_anim.setStartValue(float(self.hover_t))
        self.hover_anim.setEndValue(float(target))
        self.hover_anim.start()

    def set_hover_t(self, value):
        self.hover_t = float(value)
        self.update()

    def enterEvent(self, event):
        self.hovered = True
        if not self.is_plus:
            sounds.play("hover")
        self.fade_hover(1.0)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.hovered = False
        self.fade_hover(0.0)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_pressed(True)
        if self.is_plus:
            return
        pos = event.globalPosition().toPoint()
        if event.button() == Qt.MouseButton.LeftButton:
            self.grid.drag_press(self.index, pos)
        elif event.button() == Qt.MouseButton.RightButton:
            self.grid.on_menu(pos, self.index)

    def mouseMoveEvent(self, event):
        if not self.is_plus and event.buttons() & Qt.MouseButton.LeftButton:
            self.grid.drag_motion(event.globalPosition().toPoint())

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.set_pressed(False)
        if self.is_plus:
            if self.action is not None and self.rect().contains(event.position().toPoint()):
                self.action()
        else:
            self.grid.drag_release(event.globalPosition().toPoint(), self.tile)


class TileGrid(QScrollArea):
    """Плитки лежат в поле holder и расставляются вручную (не QGridLayout): так их можно плавно двигать,
    и раскладка не пересчитает позиции посреди анимации. Место каждой плитки — «ячейка» self.slots[номер]."""

    def __init__(self, parent, on_add, on_run, on_menu, on_move=None, can_drag=None, on_search=None):
        super().__init__(parent)
        self.on_add = on_add      # нажали "+"
        self.on_search = on_search  # нажали плитку поиска
        self.on_run = on_run      # нажали плитку: on_run(tile)
        self.on_menu = on_menu    # правый клик: on_menu(QPoint в экранных координатах, index)
        self.on_move = on_move    # перетащили: on_move(откуда, куда), номера плиток без "+"
        self.can_drag = can_drag or (lambda: True)  # False, когда перетаскивание заблокировано
        self.buttons = []         # все кнопки по порядку: [0] = "+", [1] = поиск, дальше плитки
        self.slots = []           # где стоит каждая кнопка (QPoint в координатах holder), в том же порядке
        self.columns = 0          # параметры последней отрисовки: по ним видно, изменилась ли сетка целиком
        self.tile_px = 0
        self.drag = None          # состояние текущего нажатия левой кнопкой на плитке
        self.proxy = None         # приподнятая копия перетаскиваемой плитки
        self.settling = False     # плитка садится на место после отпускания
        self.drop_token = 0
        self.selected_pos = None
        self.special_n = SPECIAL_TILES  # сколько служебных плиток в последней отрисовке

        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Стиль только для самой области, по имени: без селектора он наследуется вложенными виджетами,
        # в том числе подсказкой плитки, и делает её фон прозрачным (текст сливается с фоном).
        self.viewport().setObjectName("tileviewport")
        self.viewport().setStyleSheet("#tileviewport { background: transparent; }")
        anim.smooth_scroll(self)

        self.holder = QWidget()
        self.holder.setObjectName("tileholder")
        self.holder.setStyleSheet("#tileholder { background: transparent; }")
        self.setWidget(self.holder)

        self.scroll_timer = QTimer(self)
        self.scroll_timer.setInterval(SCROLL_DELAY)
        self.scroll_timer.timeout.connect(self.autoscroll)

        self.sel_frame = SelectionFrame(self.holder)   # рамка выбора, одна на всю сетку
        self.frame_anim = None
        self.holder.installEventFilter(_LayoutWatcher(self.snap_frame, self))  # поле изменилось: рамка на место

    def set_transparent(self, on):
        """Под плитками обои или стекло: само поле не закрашивается цветом окна, и фон виден между плитками."""
        self.setStyleSheet("TileGrid { background: transparent; }" if on else "")

    def tile_size(self, grid_width, columns, max_tile_size):
        usable = grid_width - 16 - 30 - columns * 2 * gap()  # рамки и полоса прокрутки
        return min(max_tile_size, max(60, usable // columns))

    def render(self, tiles, grid_width, selected, settings, animate=False):
        """Строит плитки заново. animate=True (добавили, удалили, переставили плитку): те, что остались, плавно
        переезжают на новые места, новая вырастает, удалённая гаснет."""
        columns = settings["columns"]
        max_tile_size = settings["max_tile_size"]
        mode = settings["tile_label"]  # inside / below / hover
        size = self.tile_size(grid_width, columns, max_tile_size)
        self.drag = None
        self.stop_autoscroll()
        self.reset_drag_visuals()

        # что было: откуда поедут плитки и какие надо показать уходящими
        flip = (animate and self.buttons and size == self.tile_px and columns == self.columns
                and anim.duration(anim.MOVE_MS) > 0 and anim.enabled("fx_tile_move") and self.isVisible())
        old_pos, ghosts = {}, []
        if flip:
            alive = {id(t) for t in tiles}
            for btn in self.buttons:
                if btn.is_plus or btn.tile is None:
                    continue
                old_pos[id(btn.tile)] = QPoint(btn.pos())
                if id(btn.tile) not in alive:
                    ghosts.append((snapshot(btn), QPoint(btn.pos()), btn.size_px))

        for btn in self.buttons:
            btn.hide()
            btn.setParent(None)
            btn.deleteLater()

        font_px = max(12, size // 8)
        small_px = max(11, size // 10)
        caption_h = int(small_px * 2.8) if mode == "below" else 0

        self.buttons = []
        self.special_n = special_count(settings)
        specials = (("plus", self.on_add, tr("Добавить программу")), ("search", self.on_search, tr("Поиск программ")))
        specials = specials[:self.special_n]
        for kind, action, tip in specials:
            special = TileButton(self, self.holder)
            special.is_plus = True
            special.kind = kind
            special.action = action
            special.configure(size)
            special.set_border(2, theme.color("tile_border"))
            special.setToolTip(tip)
            self.buttons.append(special)

        palette = theme.CURRENT_TILE_COLORS
        for i, tile in enumerate(tiles):
            ratio = settings["tile_icon_size"] / 100 if mode == "inside" else 0.8
            icon = tile_icons.load(tile.get("icon"), int(size * ratio))
            text_inside = mode == "inside" or icon is None  # без иконки название всегда на плитке

            btn = TileButton(self, self.holder)
            btn.index = i
            btn.tile = tile
            btn.color = tile.get("color") or palette[i % len(palette)]
            btn.pixmap = icon
            btn.text = self.tile_text(tile, settings["tile_show_key"]) if text_inside else ""
            btn.font_px, btn.small_px = font_px, small_px
            btn.configure(size, caption_h)
            if mode == "below" and icon is not None:
                btn.caption = self.caption_text(tile, settings["tile_show_key"])
            elif mode == "hover" and icon is not None:
                key = tile.get("key")
                btn.setToolTip(tile["name"] + (f"   [{key.upper()}]" if key else ""))
            self.buttons.append(btn)

        self.columns, self.tile_px = columns, size
        self.place_buttons()

        if flip:
            move_ms, grow_ms = anim.duration(anim.MOVE_MS), anim.duration(anim.APPEAR_MS)
            for btn in self.buttons[self.special_n:]:
                start = old_pos.get(id(btn.tile))
                if start is None:      # новая плитка: вырастает
                    btn.appear_from = anim.ADD_FROM
                    btn.start_appear(anim.duration(anim.ADD_DELAY_MS), grow_ms)
                elif start != btn.pos():  # осталась, но место изменилось: переезжает со старого места
                    slot = QPoint(btn.pos())
                    btn.move(start)
                    btn.glide_to(slot, move_ms)
            for pixmap, pos, square in ghosts:
                self.spawn_ghost(pixmap, pos, square)

        self.select(selected)

    def place_buttons(self):
        """Расставляет плитки по ячейкам и задаёт полю нужную высоту (от неё зависит прокрутка)."""
        cols = max(1, self.columns)
        step_x = self.tile_px + 2 * gap()
        self.slots = []
        y = gap()
        for first in range(0, len(self.buttons), cols):
            row = self.buttons[first:first + cols]
            for c in range(len(row)):
                self.slots.append(QPoint(gap() + c * step_x, y))
            y += max(btn.height() for btn in row) + 2 * gap()
        content_h = y - gap()   # внизу тоже отступ gap(), как и сверху
        for btn, slot in zip(self.buttons, self.slots):
            btn.move(slot)
            btn.show()
        self.holder.setMinimumHeight(content_h)
        self.holder.resize(self.holder.width(), max(content_h, self.viewport().height()))

    def spawn_ghost(self, pixmap, pos, square):
        """Удалённая плитка гаснет и уменьшается на своём прежнем месте, пока соседи занимают пустоту."""
        ghost = _Floater(self.holder, pixmap, square)
        ghost.move(pos)
        ghost.show()
        ghost.lower()
        ghost.tween(anim.duration(anim.REMOVE_MS), k=anim.REMOVE_TO, opacity=0.0,
                    easing=QEasingCurve.Type.InCubic, done=ghost.deleteLater)

    def tile_moved(self, btn):
        """Плитка переезжает: рамка выбора едет вместе с ней."""
        pos = self.selected_pos
        if pos is None or not 0 <= pos < len(self.buttons) or self.buttons[pos] is not btn:
            return
        if self.sel_frame.isHidden() or self.frame_is_sliding():
            return
        self.sel_frame.setGeometry(QRect(btn.pos(), QSize(btn.size_px, btn.size_px)))

    def tile_text(self, tile, show_key=True):
        """Название на плитке; сверху быстрая клавиша (если включено)."""
        name = textwrap.fill(tile["name"], 12, break_long_words=False)  # длинное слово не рвём
        key = tile.get("key")
        return f"[{key.upper()}]\n{name}" if key and show_key else name

    def caption_text(self, tile, show_key=True):
        """Название под плиткой: быстрая клавиша в начале (если включено), дальше название."""
        key = tile.get("key")
        return f"[{key.upper()}] {tile['name']}" if key and show_key else tile["name"]

    def select(self, pos, animate=False):
        """Ставит рамку выбора на плитку pos (None — убрать). animate=True: рамка плавно едет от прежней плитки
        (стрелки на клавиатуре), иначе встаёт сразу (перерисовка сетки, переход с панели)."""
        self.selected_pos = pos
        for i, btn in enumerate(self.buttons):
            if i < self.special_n:
                btn.set_border(2, theme.color("tile_border"))  # служебные плитки всегда с рамкой
            else:
                btn.set_border(0)  # а выбранную обводит общая рамка self.sel_frame
        if pos is None or not 0 <= pos < len(self.buttons):
            self.stop_frame_anim()
            self.sel_frame.hide()
            return
        btn = self.buttons[pos]
        target = self.frame_rect(pos)
        self.sel_frame.color = QColor(theme.color("tile_select"))
        slide = animate and not self.sel_frame.isHidden() and anim.duration(anim.SLIDE_MS) > 0
        if btn.is_gliding():  # плитка сама переезжает: рамка едет вместе с ней (tile_moved)
            self.stop_frame_anim()
            self.sel_frame.setGeometry(QRect(btn.pos(), target.size()))
        elif slide and self.sel_frame.geometry() != target:
            self.slide_frame(target)
        else:
            self.stop_frame_anim()
            self.sel_frame.setGeometry(target)
        self.sel_frame.show()
        self.sel_frame.raise_()
        # прокрутка к ячейке плитки (сама плитка может ещё ехать), с запасом сверху и снизу
        self.ensureVisible(target.x(), target.y(), 0, gap())
        self.ensureVisible(target.x(), target.y() + btn.height(), 0, gap())

    def frame_rect(self, pos):
        """Где должна стоять рамка: ровно на квадрате ячейки плитки (подпись под плиткой в рамку не входит)."""
        size = self.buttons[pos].size_px
        return QRect(self.slots[pos], QSize(size, size))

    def slide_frame(self, target):
        """Рамка плавно едет к target. Если она уже в пути (стрелку держат нажатой), едет дальше с того места, где была."""
        if self.frame_anim is None:
            self.frame_anim = QVariantAnimation(self)
            self.frame_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self.frame_anim.valueChanged.connect(self._set_frame_geometry)
        a = self.frame_anim
        a.stop()
        a.setDuration(anim.duration(anim.SLIDE_MS))
        a.setStartValue(self.sel_frame.geometry())
        a.setEndValue(target)
        a.start()

    def _set_frame_geometry(self, rect):
        self.sel_frame.setGeometry(rect)

    def frame_is_sliding(self):
        return self.frame_anim is not None and self.frame_anim.state() == QAbstractAnimation.State.Running

    def stop_frame_anim(self):
        if self.frame_anim is not None:
            self.frame_anim.stop()

    def snap_frame(self):
        """Поле изменилось (размер окна, перерисовка): рамка встаёт на свою плитку, если сейчас ничего не едет."""
        pos = self.selected_pos
        if self.sel_frame.isHidden() or pos is None or not 0 <= pos < len(self.buttons) or pos >= len(self.slots):
            return
        if self.frame_is_sliding() or self.buttons[pos].is_gliding():
            return
        target = self.frame_rect(pos)
        if self.sel_frame.geometry() != target:
            self.sel_frame.setGeometry(target)

    # --- каскадное появление ---
    def play_cascade(self):
        """Плитки появляются по очереди: слева направо, сверху вниз. Зовётся при показе окна."""
        d = anim.duration(anim.APPEAR_MS)
        for btn, delay in zip(self.buttons, anim.cascade_delays(len(self.buttons))):
            if d <= 0 or not anim.enabled("fx_cascade"):
                btn.appear_t = 1.0  # анимации выключены: всё сразу на месте
                btn.update()
            else:
                btn.start_appear(delay, d)

    # --- клик и перетаскивание ---
    # Нажатая плитка остаётся на месте пустой ячейкой-подсказкой, а её приподнятая копия (self.proxy) едет за мышью.
    # Пока мышь над какой-то ячейкой, остальные плитки уже стоят так, как будут после переноса.
    def drag_press(self, index, pos: QPoint):
        if self.settling:
            return  # прошлая плитка ещё садится на место
        self.drag = {"index": index, "x": pos.x(), "y": pos.y(), "px": pos.x(), "py": pos.y(),
                     "moved": False, "active": False, "target": None, "slot": index, "grab": QPoint(0, 0)}

    def drag_motion(self, pos: QPoint):
        d = self.drag
        if d is None:
            return
        d["px"], d["py"] = pos.x(), pos.y()
        if not d["moved"]:
            if abs(pos.x() - d["x"]) < DRAG_DISTANCE and abs(pos.y() - d["y"]) < DRAG_DISTANCE:
                return
            d["moved"] = True  # мышь утащили: после отпускания плитку запускать уже не нужно
            if 0 <= d["index"] + self.special_n < len(self.buttons):
                self.buttons[d["index"] + self.special_n].set_pressed(False)  # плитку отпустили, дальше её тащат
            if self.on_move is None or not self.can_drag():
                return         # перетаскивание заблокировано
            d["active"] = True
            sounds.play("drag_start")
            self.stop_frame_anim()
            self.sel_frame.hide()  # во время перетаскивания место показывает пустая ячейка, общая рамка мешает
            self.begin_lift(d)
        if not d["active"]:
            return
        self.move_proxy()
        self.update_target()
        if not self.scroll_timer.isActive() and self.edge_step() != 0:
            self.scroll_timer.start()

    def begin_lift(self, d):
        """Плитку поднимают: вместо неё остаётся пустая ячейка, а её копия с тенью следует за мышью."""
        btn = self.buttons[d["index"] + self.special_n]
        btn.stop_press()
        slot = QPoint(self.slots[d["index"] + self.special_n])
        d["grab"] = self.holder.mapFromGlobal(QPoint(d["px"], d["py"])) - slot  # за какое место плитки взялись
        proxy = _Floater(self.holder, snapshot(btn), btn.size_px, LIFT_PAD)
        proxy.move(slot - QPoint(LIFT_PAD, LIFT_PAD))
        proxy.show()
        proxy.raise_()
        proxy.tween(anim.duration(anim.LIFT_MS), k=anim.LIFT_SCALE, lift=1.0)
        self.proxy = proxy
        btn.drag_hidden = True
        btn.update()

    def move_proxy(self):
        d = self.drag
        if d is None or self.proxy is None:
            return
        cursor = self.holder.mapFromGlobal(QPoint(d["px"], d["py"]))  # с учётом прокрутки
        self.proxy.move(cursor - d["grab"] - QPoint(LIFT_PAD, LIFT_PAD))

    def update_target(self):
        """Пересчитывает, на чью ячейку встанет плитка, и если цель сменилась, остальные плитки расступаются."""
        d = self.drag
        target = self.target_at(d)
        d["target"] = target
        slot = target if target is not None else d["index"]  # мышь вне плиток: плитка вернётся на своё место
        if slot != d["slot"]:
            d["slot"] = slot
            self.reflow(d["index"], slot)

    def reflow(self, src, dst):
        """Плитки плавно встают так, как будет после переноса плитки src на место dst."""
        order = [i for i in range(len(self.buttons) - self.special_n) if i != src]
        order.insert(dst, src)
        ms = anim.duration(anim.SHIFT_MS)
        for slot, i in enumerate(order):
            self.buttons[i + self.special_n].glide_to(self.slots[slot + self.special_n], ms)

    def view_rect(self):
        view = self.viewport()
        top_left = view.mapToGlobal(QPoint(0, 0))
        return top_left.x(), top_left.y(), view.width(), view.height()

    def edge_step(self):
        """-1, если мышь у верхнего края области плиток, +1 у нижнего, иначе 0."""
        d = self.drag
        if d is None or not d["active"]:
            return 0
        left, top, width, height = self.view_rect()
        x, y = d["px"], d["py"]
        if not (left <= x < left + width and top <= y < top + height):
            return 0
        if y < top + EDGE:
            return -1
        if y >= top + height - EDGE:
            return 1
        return 0

    def autoscroll(self):
        step = self.edge_step()
        if step == 0 or not (QApplication.mouseButtons() & Qt.MouseButton.LeftButton):
            # кнопку отпустили (событие могло потеряться): прокрутку и перетаскивание прекращаем
            self.scroll_timer.stop()
            if step != 0:
                d, self.drag = self.drag, None
                if d is not None and d["active"]:
                    self.finish_drag(d, None)
            return
        bar = self.verticalScrollBar()
        bar.setValue(bar.value() + step * SCROLL_STEP)
        self.move_proxy()   # сетка уехала под мышью, плитка за ней
        self.update_target()

    def stop_autoscroll(self):
        self.scroll_timer.stop()

    def drag_release(self, pos: QPoint, tile):
        d, self.drag = self.drag, None
        self.stop_autoscroll()
        if d is None:
            return
        if d["active"]:
            d["px"], d["py"] = pos.x(), pos.y()
            self.finish_drag(d, self.target_at(d))
        elif not d["moved"]:
            self.on_run(tile)  # обычный клик

    def finish_drag(self, d, target):
        """Плитка плавно садится на ячейку target (None или своя — возвращается на прежнее место), потом
        сообщаем окну о переносе. Саму плитку отпускает мышь внутри своего обработчика, поэтому on_move зовём
        позже, из анимации."""
        src = d["index"]
        dst = src if target is None else target
        if dst != d["slot"]:
            d["slot"] = dst
            self.reflow(src, dst)
        self.settling = True
        token = self.drop_token
        btn = self.buttons[src + self.special_n]
        proxy = self.proxy

        def done():
            if token != self.drop_token:
                return  # сетку перерисовали раньше
            self.settling = False
            self.proxy = None
            if proxy is not None:
                proxy.hide()
                proxy.deleteLater()
            if dst != src and self.on_move is not None:
                self.on_move(src, dst)   # окно перерисует сетку: пустая ячейка исчезнет вместе со старой плиткой
            else:
                btn.drag_hidden = False
                btn.update()
                self.select(self.selected_pos)  # отмена: возвращаем рамку выбора

        if proxy is None:
            QTimer.singleShot(0, done)
            return
        proxy.tween(anim.duration(anim.DROP_MS), k=1.0, lift=0.0,
                    pos=self.slots[dst + self.special_n] - QPoint(LIFT_PAD, LIFT_PAD), done=done)

    def reset_drag_visuals(self):
        """Перерисовка сетки посреди перетаскивания: убираем плавающую копию и отменяем посадку."""
        self.drop_token += 1
        self.settling = False
        if self.proxy is not None:
            self.proxy.hide()
            self.proxy.deleteLater()
            self.proxy = None

    def target_at(self, d):
        """Номер плитки (без служебных), чья ячейка ближе всего к центру несомой плитки; None, если мышь вне поля."""
        left, top, width, height = self.view_rect()
        x, y = d["px"], d["py"]
        if not (left <= x < left + width and top <= y < top + height):
            return None
        half = self.tile_px // 2
        centre = self.holder.mapFromGlobal(QPoint(x, y)) - d["grab"] + QPoint(half, half)
        best, best_dist = None, None
        for i, slot in enumerate(self.slots[self.special_n:]):
            dist = (centre.x() - slot.x() - half) ** 2 + (centre.y() - slot.y() - half) ** 2
            if best_dist is None or dist < best_dist:
                best, best_dist = i, dist
        return best
