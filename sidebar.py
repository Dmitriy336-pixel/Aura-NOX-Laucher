# sidebar.py
"""Правая узкая панель на PySide6. Кнопки управляются мышью и клавиатурой (Tab, стрелки, Enter).
Состояние «включена» задаётся свойством active (стиль QPushButton[active="true"] лежит в theme.py).
Если в теме есть texture_button.png, кнопка целиком становится картинкой (textures.py); иначе, если есть
sidebar_<имя>.png, значок-картинка лежит на цветной кнопке; ничего нет: цветная кнопка с символом."""

from PySide6.QtCore import QEasingCurve, QPointF, QRect, QRectF, QSize, Qt, QVariantAnimation
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QApplication, QFrame, QPushButton, QVBoxLayout

import anim
import backdrop
import backdrop_view
import surface
import sounds
import textures
import theme
from i18n import tr

MIN_WIDTH = 64  # кнопка 44 px + по 10 px отступа с каждой стороны
LOCK_ON_TEXT = tr("Плитки закреплены: перетаскивание выключено.\nНажми, чтобы включить")
LOCK_OFF_TEXT = tr("Плитки можно перетаскивать, чтобы менять местами.\nНажми, чтобы закрепить")


class SideButton(QPushButton):
    """Кнопка панели. Рисует себя сама, чтобы подсветка при наведении и «включено» менялись плавно:
    с текстурой темы картинки плавно перетекают одна в другую, без текстуры плавно меняется цвет.
    Нажатая кнопка чуть уменьшается и пружинит обратно; при pulse_on_activate в момент включения бежит кольцо."""

    def __init__(self, text, font_size, parent=None, size=44):
        super().__init__(text, parent)
        self.px = size     # сторона кнопки: 44 на панели, меньше в командной строке
        self.glyph = text
        self.skin = None   # оформление с текстурой (если тема его даёт)
        self.state = {"active": False, "selected": False, "hover": False}
        self.hover_t = 0.0    # насколько кнопка «подсвечена» (плавно, 0..1)
        self.active_t = 0.0   # насколько «включена» (плавно, 0..1)
        self.press_k = 1.0    # масштаб: меньше 1 — кнопка нажата
        self.pulse_t = 1.0    # ход кольца-пульса: 1 — его нет
        self.pulse_on_activate = False
        self._anims = {}
        self.setFixedSize(size, size)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # фокус клавиатуры всегда у главного окна
        self.setProperty("side", True)              # без внутренних отступов кнопки: значок помещается в 44 px
        self.font_size = font_size
        self.apply_glyph_font()

    def apply_glyph_font(self):
        """Шрифт символа кнопки: у значков он из темы (при смене темы обновляется)."""
        font = QFont(theme.ICON_FONT if self.glyph != ">_" else QApplication.font().family())
        font.setPixelSize(self.font_size)
        if self.glyph == ">_":
            font.setBold(True)
        self.setFont(font)

    # --- плавные переходы ---
    def _tween(self, name, target, ms, easing=QEasingCurve.Type.OutCubic, setter=None):
        """Плавно довести число self.<name> до target за ms мс (сразу, если анимации выключены или кнопки не видно)."""
        a = self._anims.get(name)
        ms = anim.duration(ms)
        if ms <= 0 or not self.isVisible():
            if a is not None:
                a.stop()
            setattr(self, name, target)
            self.update()
            return
        if a is None:
            a = self._anims[name] = QVariantAnimation(self)
            a.valueChanged.connect(lambda v, n=name: self._set_number(n, float(v)))
        a.stop()
        a.setEasingCurve(easing)
        a.setDuration(ms)
        a.setStartValue(float(getattr(self, name)))
        a.setEndValue(float(target))
        a.start()

    def _set_number(self, name, value):
        setattr(self, name, value)
        self.update()

    def set_pressed(self, down):
        """Нажатие: кнопка уменьшается, при отпускании пружинит обратно."""
        if not anim.enabled("fx_press"):
            return
        if down:
            self._tween("press_k", anim.PRESS_SCALE, anim.PRESS_MS)
        else:
            self._tween("press_k", 1.0, anim.RELEASE_MS, QEasingCurve.Type.OutBounce)

    def pulse(self):
        """Кольцо расходится от кнопки, а сама она на миг сжимается и подпрыгивает."""
        if anim.duration(anim.PULSE_MS) <= 0 or not anim.enabled("fx_pulse") or not self.isVisible():
            return
        self.pulse_t = 0.0
        self._tween("pulse_t", 1.0, anim.PULSE_MS)
        self.press_k = anim.PRESS_SCALE - 0.05
        self._tween("press_k", 1.0, anim.RELEASE_MS, QEasingCurve.Type.OutBounce)

    # --- мышь ---
    def enterEvent(self, event):
        sounds.play("hover")
        self.set_state(hover=True)
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.set_state(hover=False)
        super().leaveEvent(event)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_pressed(True)
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.set_pressed(False)
        super().mouseReleaseEvent(event)

    def set_state(self, **changes):
        if all(self.state[key] == value for key, value in changes.items()):
            return
        self.state.update(changes)
        if "hover" in changes:
            self._tween("hover_t", 1.0 if changes["hover"] else 0.0, anim.HOVER_MS)
        if "active" in changes:
            on = changes["active"]
            self._tween("active_t", 1.0 if on else 0.0, anim.BTN_ACTIVE_MS)
            if on and self.pulse_on_activate:
                self.pulse()
        self.update()

    def draw(self):
        """Перерисовать кнопку (после смены оформления)."""
        self.update()

    # --- рисование ---
    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        k = self.press_k
        if k != 1.0:  # масштаб вокруг центра; он не больше 1, поэтому за края кнопки не выходит
            c = self.width() / 2
            p.translate(c, c)
            p.scale(k, k)
            p.translate(-c, -c)
        if self.skin is not None:
            self.paint_skin(p)
        else:
            self.paint_flat(p)
        if self.pulse_t < 1.0:
            self.paint_pulse(p)

    def paint_skin(self, p):
        """Картинки состояний перетекают одна в другую: обычная, при наведении, включённая."""
        selected = self.state["selected"]
        shown = self.skin.shown
        offset = (self.width() - shown) // 2  # отступ от края (shapes.texture_inset), картинка по центру
        rect = QRect(offset, offset, shown, shown)

        def layer(kind, opacity):
            pixmap = self.skin.image(kind, selected)
            if pixmap is not None and opacity > 0:
                p.setOpacity(opacity)
                p.drawPixmap(rect, pixmap)

        a = self.active_t
        if a < 1.0:
            layer("normal", 1.0)
            layer("hover", self.hover_t * (1.0 - a))
        layer("active", a)

    def paint_flat(self, p):
        """Кнопка без текстуры: плитка цвета темы, цвет плавно переходит между состояниями."""
        radius = theme.shape("sidebar_radius")
        h, a = self.hover_t, self.active_t
        plain = anim.blend(QColor(theme.color("button")), QColor(theme.color("button_hover")), h)
        lit = anim.blend(QColor(theme.color("active")), QColor(theme.color("active_hover")), h)
        box = QRectF(0, 0, self.width(), self.height())
        color = anim.blend(plain, lit, a)
        glass = backdrop_view.CURRENT
        if glass is None or not glass.paint_item(p, self, box, radius, color, "buttons"):
            surface.paint(p, box, color, radius, theme.SURFACE, theme.SURFACE_DEPTH, pressed=self.press_k < 0.995)
        p.setPen(anim.blend(QColor(theme.color("button_text")), QColor(theme.color("active_text")), a))
        icon = self.icon()
        if not icon.isNull():
            size = self.iconSize()
            pm = icon.pixmap(size)
            p.drawPixmap(QPointF((self.width() - size.width()) / 2, (self.height() - size.height()) / 2), pm)
        elif self.glyph:
            p.setFont(self.font())
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, self.glyph)
        if self.state["selected"]:  # рамка выбора (клавиатура)
            width = 4 if theme.current_mode() == "light" else 3  # на светлой теме толще
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(theme.color("select_border")), width))
            half = width / 2
            p.drawRoundedRect(box.adjusted(half, half, -half, -half), radius, radius)

    def paint_pulse(self, p):
        """Кольцо расходится от центра к краям кнопки и гаснет."""
        t = self.pulse_t
        k = 0.5 + 0.5 * t
        w, h = self.width() * k, self.height() * k
        ring = QColor(theme.color("pulse_ring"))
        ring.setAlphaF(0.85 * (1.0 - t))
        p.setOpacity(1.0)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(ring, 3.0 - 1.5 * t))
        radius = theme.shape("sidebar_radius") * k
        p.drawRoundedRect(QRectF((self.width() - w) / 2, (self.height() - h) / 2, w, h).adjusted(1.5, 1.5, -1.5, -1.5),
                          radius, radius)

    def apply_texture(self, name):
        """Оформление из выбранной темы (см. описание модуля)."""
        self.apply_glyph_font()
        self.setIcon(QIcon())   # значок прошлой темы не должен остаться, если у новой его нет
        self.skin = textures.skin(name, self.glyph, self.px)
        if self.skin is not None:
            self.setText("")
            self.setStyleSheet("QPushButton { background: transparent; border: none; }")
            self.draw()
            return
        self.setStyleSheet("")
        pixmap = theme.image("sidebar_" + name, 30)
        if pixmap is not None:
            self.setText("")
            self.setIcon(QIcon(pixmap))
            self.setIconSize(QSize(30, 30))
        else:
            self.setText(self.glyph)   # стандартный значок-символ: текст стирался при прошлой теме с картинками
        self.draw()


class Sidebar(QFrame):
    def __init__(self, parent, on_settings, on_command, on_perf, on_notes, on_lock, width):
        super().__init__(parent)
        self.setFixedWidth(max(width, MIN_WIDTH))
        self.backdrop = None   # обои и стекло главного окна (backdrop_view.Backdrop); None: панель обычная
        self.restyle()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 10, 0, 10)
        layout.setSpacing(10)
        layout.addStretch(1)  # пустое место сверху прижимает кнопки вниз

        self.command_btn = SideButton(">_", 16, self)
        self.notes_btn = SideButton("✎", 22, self)
        self.lock_btn = SideButton("⇅", 22, self)
        self.perf_btn = SideButton("⚡", 20, self)
        self.settings_btn = SideButton("⚙", 22, self)
        self.perf_btn.pulse_on_activate = True  # при включении режима производительности бежит кольцо
        callbacks = {
            "command": on_command, "notes": on_notes, "lock": on_lock,
            "perf": on_perf, "settings": on_settings,
        }
        # Кнопки сверху вниз по именам; спрятать можно любую, кроме настроек
        self.named = {
            "command": self.command_btn, "notes": self.notes_btn, "lock": self.lock_btn,
            "perf": self.perf_btn, "settings": self.settings_btn,
        }
        for name, btn in self.named.items():
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)
            btn.clicked.connect(lambda _checked=False, f=callbacks[name]: f())
        self.lock_btn.setToolTip(LOCK_OFF_TEXT)

        self.visible = {name: True for name in self.named}
        self.buttons = list(self.named.values())  # видимые кнопки по порядку: по ним ходят стрелками
        self.apply_textures()

    def apply_textures(self):
        """Заново подобрать оформление кнопок (при старте и после смены светлой/тёмной темы)."""
        for name, btn in self.named.items():
            btn.apply_texture(name)
        self.restyle()

    def set_backdrop(self, backdrop):
        """Подключает обои и стекло: панель рисует матовое стекло, когда оно включено в теме."""
        self.backdrop = backdrop
        backdrop.changed.connect(self.update)
        self.restyle()

    def panel_radius(self):
        """Скругление самой панели (настройка темы, не больше половины её ширины)."""
        return max(0, min(theme.shape("sidebar_panel_radius"), self.width() // 2))

    def edge_gap(self):
        """Отступ панели от краёв окна (настройка темы «Отступ боковой панели»)."""
        return theme.shape("sidebar_gap")

    def restyle(self):
        """Фон панели: цвет темы, а у стеклянной панели прозрачный (стекло рисует paintEvent) с тонкой кромкой.
        Панель отступает от краёв окна на edge_gap(): 0 вплотную."""
        radius = self.panel_radius()
        glass = self.backdrop is not None and self.backdrop.panel_active()
        color = "transparent" if glass else theme.color("panel_bg")
        self.setStyleSheet(f"Sidebar {{ background-color: {color}; border: none; border-radius: {radius}px; }}")
        parent = self.parentWidget()
        layout = parent.layout() if parent is not None else None
        if layout is not None:   # отступ со стороны окна: сверху, справа и снизу
            gap = self.edge_gap()
            layout.setContentsMargins(0, gap, gap, gap)
        self.update()

    def paintEvent(self, event):
        if self.backdrop is not None and self.backdrop.panel_active():
            p = QPainter(self)
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            radius = self.panel_radius()
            rect = QRectF(self.rect())
            clip = QPainterPath()
            clip.addRoundedRect(rect, radius, radius)
            p.save()
            p.setClipPath(clip)    # стекло обрезается по скруглённым углам панели
            self.backdrop.paint_panel(p, self)
            p.restore()
            alpha = backdrop.edge_alpha(theme.GLASS)
            if alpha > 0:
                edge = QColor(0, 0, 0, alpha) if theme.current_mode() == "light" else QColor(255, 255, 255, alpha)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(edge, 1))
                p.drawRoundedRect(rect.adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
            p.end()
        super().paintEvent(event)

    def set_width(self, width):
        self.setFixedWidth(max(width, MIN_WIDTH))

    def set_button_visible(self, name, visible):
        """Показать или спрятать кнопку панели: "command", "notes", "lock" или "perf"."""
        self.visible[name] = visible
        self.named[name].setVisible(visible)
        self.buttons = [btn for key, btn in self.named.items() if self.visible[key]]

    def set_command_visible(self, visible):
        """Кнопка командной строки есть, только пока строка включена."""
        self.set_button_visible("command", visible)

    def _repolish(self, button):
        style = button.style()
        style.unpolish(button)
        style.polish(button)
        button.update()

    def set_button_active(self, button, is_active):
        """Подсветка кнопки, пока её функция включена (цвет «active» темы)."""
        button.setProperty("active", bool(is_active))
        button.set_state(active=bool(is_active))
        self._repolish(button)

    def set_perf_active(self, is_active):
        self.set_button_active(self.perf_btn, is_active)

    def set_lock_active(self, locked):
        """Подсветка кнопки блокировки и текст её подсказки."""
        self.set_button_active(self.lock_btn, locked)
        self.lock_btn.setToolTip(LOCK_ON_TEXT if locked else LOCK_OFF_TEXT)

    def select(self, index):
        """Рамка выбора вокруг кнопки номер index; None снимает рамку."""
        if index is not None:
            index = min(index, len(self.buttons) - 1)  # кнопок могло стать меньше
        for i, btn in enumerate(self.buttons):
            btn.set_state(selected=(i == index))  # рамку рисует сама кнопка (с текстурой она в самой картинке)

    def press(self, index):
        self.buttons[min(index, len(self.buttons) - 1)].click()
