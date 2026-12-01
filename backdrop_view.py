"""Обои и стекло главного окна: что рисуется под плитками и на боковой панели (Qt-часть; картинки считает backdrop.py).

Два источника фона:
  обои темы (файл wallpaper в папке темы): рисуются под плитками, боковая панель при включённом стекле показывает
    их размытую и подкрашенную копию (матовое стекло);
  стекло без обоев: окно перед показом снимает экран, размывает снимок, и сквозь окно «просвечивает» размытый рабочий стол.
    Снимок привязан к экрану, а не к окну, поэтому при перетаскивании окна стекло показывает то, что под ним.

Картинки считаются под размер окна. Пока окно тянут мышью, рисуется прежняя картинка, а новая готовится,
когда размер перестал меняться: перетаскивание края остаётся плавным.

Смена обоев (backdrop.rotate): «по времени суток» зовёт rotation_due, и окно плавно растворяет старую картинку в новой;
«случайные» меняются по ROTATE_WHENS (запуск, показ окна или его закрытие): при закрытии новая картинка считается, пока
окна не видно, поэтому на показе ничего не тормозит."""
import os

from PySide6.QtCore import QEvent, QObject, QPoint, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget
from shiboken6 import isValid

import backdrop
import screen_blur
import theme

REBUILD_MS = 140     # через сколько после последнего изменения размера пересчитываются картинки
CLOCK_MS = 300_000   # как часто проверяется смена обоев по времени суток
CURRENT = None       # главный Backdrop приложения: по нему плитки и кнопки панели узнают, что они стеклянные


class Backdrop(QObject):
    changed = Signal()   # картинки или режим поменялись: окну и панели надо перерисоваться
    rotation_due = Signal()   # по времени суток пора сменить картинку: окно меняет её плавно (app.rotate_wallpaper)

    def __init__(self, parent=None):
        super().__init__(parent)
        global CURRENT
        CURRENT = self
        self.host = None            # BackdropHost: по его размеру считаются обои и стекло панели
        self.source = None          # обои темы (PIL, RGB) или None
        self.path = ""
        self._source_key = None
        self.bg = dict(backdrop.BG_DEFAULTS)
        self.glass = dict(backdrop.GLASS_DEFAULTS)
        self.shade = (0, 0, 0)
        self.fill = (36, 36, 36)    # цвет окна: им заливаются поля вокруг обоев, которые не заполняют окно
        self.window_rgb = (36, 36, 36)
        self.panel = (43, 43, 43)
        self._snap_small = None     # снимок экрана, уменьшенный (PIL)
        self.snap_pm = None         # он же размытый (QPixmap)
        self.snap_rect = None       # где экран лежит в общих координатах (QRect)
        self.generation = 0         # растёт при каждой настройке: окна по нему узнают, что их картинки устарели
        self.layers = {}            # "main" / "frost" -> (ключ размера, QPixmap)
        self._fit = None            # (ключ, вписанные обои): их делят слои main, items и frost, а не вписывают каждый свои
        self.ready = False          # окно уже показывали: его размер настоящий, слои можно готовить заранее
        self._wanted = set()        # какие слои пора пересчитать после изменения размера
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(REBUILD_MS)
        self.timer.timeout.connect(self._rebuild)
        self.clock = QTimer(self)   # обои «по времени суток»: раз в пять минут проверяем, не пора ли сменить картинку
        self.clock.setInterval(CLOCK_MS)
        self.clock.timeout.connect(self._tick)
        self.clock.start()

    # --- состояние ---
    def has_wallpaper(self):
        return self.source is not None

    def glass_any(self):
        """Стекло включено хоть где-то: на панели, на плитках или на кнопках."""
        return bool(self.glass["enabled"] or self.glass["tiles"] or self.glass["buttons"] or self.glass["windows"])

    def needs_snapshot(self):
        """Стекло без обоев поверх рабочего стола: нужен его снимок."""
        return self.glass_any() and self.source is None and self.glass["base"] == "desktop"

    def color_mode(self):
        """Стекло без обоев поверх цвета окна: окно остаётся сплошным, прозрачность плиток и панели видна на этом цвете."""
        return self.glass_any() and self.source is None and self.glass["base"] == "color"

    def has_snapshot(self):
        return self.snap_pm is not None

    def main_active(self):
        """Под плитками что-то рисуется (обои или размытый стол), и плиточное поле должно быть прозрачным."""
        return self.source is not None or self.color_mode() or (self.needs_snapshot() and self.has_snapshot())

    def windows_active(self):
        """Окна настроек, заметок и производительности стеклянные."""
        return bool(self.glass["windows"]) and self.main_active()

    def panel_active(self):
        """Боковая панель стеклянная."""
        return bool(self.glass["enabled"]) and self.main_active()

    # --- настройка по теме ---
    def configure(self, prebuild=False):
        """Прочитать обои и стекло включённой темы (после theme.apply и при смене светлой/тёмной темы).
        prebuild: сразу посчитать картинки под размер окна (когда окна не видно, чтобы на показе не считать)."""
        mode = theme.current_mode()
        folder = theme.current_dir()
        self.bg, self.glass = dict(theme.BACKGROUND), dict(theme.GLASS)
        self.shade = (255, 255, 255) if mode == "light" else (0, 0, 0)
        self.fill = self.window_rgb = backdrop.hex_rgb(theme.color("window_bg"))
        self.panel = backdrop.hex_rgb(theme.color("glass_tint"))   # оттенок стекла, отдельный от цвета панели
        if self.bg["rotate"] != "off":
            backdrop.ensure_pool_dir(folder)   # папка для набора обоев появляется сама
        path = backdrop.pick_wallpaper(folder, mode, self.bg["rotate"])
        key = None
        if path:
            try:
                key = (path, os.path.getmtime(path))
            except OSError:
                path = ""
        if key != self._source_key:
            self._source_key = key
            self.source = backdrop.open_source(path) if path else None
        self.path = path if self.source is not None else ""
        self.layers.clear()
        self._fit = None
        self.generation += 1
        if not self.needs_snapshot():
            self._snap_small = None   # стекла без обоев нет: снимок экрана не нужен, не держим его в памяти
        self._bake_snapshot()
        if prebuild:
            self.prebuild()
        self.changed.emit()

    # --- смена обоев ---
    def rotation_pool(self):
        """Набор картинок для смены в текущем режиме (светлая или тёмная тема); пусто, если смены нет."""
        if self.bg["rotate"] == "off":
            return []
        return backdrop.wallpaper_pool(theme.current_dir(), theme.current_mode())

    def reroll(self):
        """Случайный режим: выбрать другую картинку, чем сейчас. True, если выбор поменялся и надо вызвать configure."""
        pool = self.rotation_pool()
        if self.bg["rotate"] != "random" or len(pool) < 2:
            return False
        backdrop.reroll(len(pool))
        return True

    def wants_rotation(self, when):
        """Пора ли менять случайную картинку на событии when ("show" или "hide")."""
        return self.bg["rotate"] == "random" and self.bg["rotate_when"] == when and len(self.rotation_pool()) > 1

    def _tick(self):
        if self.bg["rotate"] != "daytime":
            return
        if backdrop.pick_wallpaper(theme.current_dir(), theme.current_mode(), "daytime") != self.path:
            self.rotation_due.emit()

    def prebuild(self):
        """Считает картинки под нынешний размер окна заранее. Окно ещё ни разу не показывали: размер ненастоящий, ждём показа."""
        if self.host is None or self.source is None or not self.ready:
            return
        kinds = ["main"]
        if self.panel_active():
            kinds.append("frost")
        if self.glass["tiles"] or self.glass["buttons"]:
            kinds.append("items")
        for kind in kinds:
            self.layer(kind, self.host)

    def set_snapshot(self, pixmap, screen_rect):
        """Снимок экрана для стекла без обоев (pixmap: QPixmap всего экрана, screen_rect: его место в общих координатах)."""
        try:
            self._snap_small = screen_blur.qimage_to_pil(pixmap.toImage()).reduce(backdrop.SNAPSHOT_DOWNSCALE)
            self.snap_rect = screen_rect
        except Exception:
            self._snap_small = None
        self._bake_snapshot()
        self.changed.emit()

    def _bake_snapshot(self):
        if self._snap_small is None:
            self.snap_pm = None
            return
        self.snap_pm = theme.pil_to_pixmap(backdrop.blur_image(self._snap_small, self.glass["blur"]))

    # --- слои под размер окна ---
    def _size_key(self, widget):
        dpr = widget.devicePixelRatioF()
        return (round(widget.width() * dpr), round(widget.height() * dpr), dpr)

    def _fitted(self, w, h):
        """Обои, вписанные в окно w×h. Три слоя (под плитками, стекло панели и плиток) берут одну картинку: вписывается
        она один раз, а размытие по одинаковой силе тоже считается один раз (backdrop.blur_image запоминает по картинке)."""
        bg = self.bg
        key = (w, h, self._source_key, bg["fit"], bg["zoom"], bg["off_x"], bg["off_y"], self.fill)
        if self._fit is None or self._fit[0] != key:
            self._fit = (key, backdrop.fit_image(self.source, (w, h), bg["fit"], self.fill, bg["zoom"], (bg["off_x"], bg["off_y"])))
        return self._fit[1]

    def _build(self, kind, key):
        w, h, dpr = key
        fitted = self._fitted(w, h)
        if kind == "main":
            image = backdrop.main_layer(self.source, (w, h), self.bg, self.fill, self.shade, fitted)
        elif kind == "items":
            image = backdrop.item_layer(self.source, (w, h), self.glass, self.bg, self.fill, self.shade, fitted)
        else:
            image = backdrop.frost_layer(self.source, (w, h), self.glass, self.fill, self.panel, self.bg, fitted)
        pixmap = theme.pil_to_pixmap(image)
        pixmap.setDevicePixelRatio(dpr)
        self.layers[kind] = (key, pixmap)

    def layer(self, kind, widget):
        """Картинка слоя под размер widget. Размер изменился: пока рисуется прежняя, а новая готовится в фоне таймера."""
        key = self._size_key(widget)
        have = self.layers.get(kind)
        if have is not None and have[0] == key:
            return have[1]
        if have is None:
            self._build(kind, key)
            return self.layers[kind][1]
        self._wanted.update(self.layers)   # размер окна один для всех слоёв: пересчитываем их вместе
        self.timer.start()
        return have[1]

    def _rebuild(self):
        if self.host is None or self.source is None:
            self._wanted.clear()
            return
        for kind in list(self._wanted):
            self._build(kind, self._size_key(self.host))
        self._wanted.clear()
        self.changed.emit()

    # --- рисование ---
    def _paint_snapshot(self, p, widget, tint_rgb, percent):
        origin = widget.mapToGlobal(QPoint(0, 0))
        target = QRectF(self.snap_rect).translated(-origin.x(), -origin.y())
        p.drawPixmap(target, self.snap_pm, QRectF(self.snap_pm.rect()))
        p.fillRect(widget.rect(), QColor(*tint_rgb, round(255 * max(0, min(100, percent)) / 100)))

    def _paint_flat(self, p, widget, tint_rgb, percent):
        """Цвет окна и поверх него оттенок tint_rgb (стекло на цвете окна)."""
        p.fillRect(widget.rect(), QColor(*self.window_rgb))
        p.fillRect(widget.rect(), QColor(*tint_rgb, round(255 * max(0, min(100, percent)) / 100)))

    def paint_main(self, p, widget):
        """Фон под плитками. False: рисовать нечего, видно обычный цвет окна."""
        if self.source is not None:
            pixmap = self.layer("main", widget)
            p.drawPixmap(QRectF(widget.rect()), pixmap, QRectF(pixmap.rect()))
            return True
        if self.color_mode():
            p.fillRect(widget.rect(), QColor(*self.window_rgb))
            return True
        if self.needs_snapshot() and self.has_snapshot():
            self._paint_snapshot(p, widget, self.window_rgb, self.glass["opacity"])
            return True
        return False

    def paint_panel(self, p, widget):
        """Стеклянная панель: то, что видно сквозь неё. False: панель не стеклянная, рисуется как обычно."""
        if not self.panel_active():
            return False
        if self.source is None:
            if self.color_mode():
                self._paint_flat(p, widget, self.panel, self.glass["opacity"])
            else:
                self._paint_snapshot(p, widget, self.panel, self.glass["opacity"])
            return True
        if self.host is None:
            return False
        pixmap = self.layer("frost", self.host)
        dpr = pixmap.devicePixelRatio()
        at = widget.mapTo(self.host, QPoint(0, 0))
        part = QRectF(at.x() * dpr, at.y() * dpr, widget.width() * dpr, widget.height() * dpr)
        p.drawPixmap(QRectF(widget.rect()), pixmap, part)
        return True

    def item_glass(self, kind):
        """Плитки (kind "tiles") или кнопки панели (kind "buttons") сейчас стеклянные. Кнопкам нужна стеклянная панель:
        на сплошной панели обои сквозь кнопку выглядели бы дырой."""
        if not self.glass[kind] or not self.main_active():
            return False
        return kind != "buttons" or self.panel_active()

    def paint_item(self, p, widget, box, radius, color, kind):
        """Рисует стеклянную плитку или кнопку: размытое то, что под ней, поверх цвет color с прозрачностью из темы и
        тонкая светлая кромка. box: прямоугольник в координатах widget. False: тут стекла нет, рисовать как обычно."""
        if not self.item_glass(kind) or self.host is None or not self.host.isAncestorOf(widget):
            return False   # (виджет вне главного окна, например в командной строке, стеклом не рисуется)
        clip = QPainterPath()
        clip.addRoundedRect(QRectF(box), radius, radius)
        p.save()
        p.setClipPath(clip)
        if self.source is not None:
            pixmap = self.layer("items", self.host)
            dpr = pixmap.devicePixelRatio()
            at = widget.mapTo(self.host, QPoint(0, 0))
            part = QRectF(at.x() * dpr, at.y() * dpr, widget.width() * dpr, widget.height() * dpr)
            p.drawPixmap(QRectF(widget.rect()), pixmap, part)
        elif self.color_mode():
            p.fillRect(widget.rect(), QColor(*self.window_rgb))
        elif self.has_snapshot():
            self._paint_snapshot(p, widget, self.window_rgb, 0)
        glass = QColor(color)
        glass.setAlpha(round(255 * self.glass["item_opacity"] / 100))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(glass)
        p.drawRoundedRect(QRectF(box), radius, radius)
        p.restore()
        alpha = backdrop.edge_alpha(self.glass)
        if alpha > 0:
            edge = QColor(0, 0, 0, alpha) if theme.current_mode() == "light" else QColor(255, 255, 255, alpha)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(edge, 1))
            p.drawRoundedRect(QRectF(box).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)
        return True


class BackdropHost(QWidget):
    """Центральный виджет главного окна: под плитками и панелью рисует обои или размытый рабочий стол."""

    def __init__(self, backdrop_obj, parent=None):
        super().__init__(parent)
        self.backdrop = backdrop_obj
        backdrop_obj.host = self
        backdrop_obj.changed.connect(self.update)

    def showEvent(self, event):
        super().showEvent(event)
        self.backdrop.ready = True   # размер окна теперь настоящий

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        self.backdrop.paint_main(p, self)


class WindowGlass(QObject):
    """Стеклянный фон отдельного окна (настройки, заметки, производительность). Окно рисует подложку само,
    а мы перед его содержимым кладём размытые обои или рабочий стол. Дочерним виджетам стекло даёт стиль темы:
    у окна свойство glass_win="true" делает области прокрутки и боковые списки прозрачными (theme.py).
    Размер окна тянут мышью: пока рисуется прежняя картинка (растянутая), а новая считается по таймеру."""

    def __init__(self, window):
        super().__init__(window)
        self.window = window
        self.cache = None      # (ключ, QPixmap)
        self.state = None      # стеклянное ли окно сейчас
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.setInterval(REBUILD_MS)
        self.timer.timeout.connect(self._rebuild)
        window.installEventFilter(self)
        window.setProperty("glass_win", "true" if self.active() else "false")
        self.state = self.active()
        if CURRENT is not None:
            CURRENT.changed.connect(self.refresh)

    def active(self):
        bd = CURRENT
        if bd is None or not bd.windows_active():
            return False
        if bd.source is not None or bd.color_mode():
            return True
        center = self.window.mapToGlobal(self.window.rect().center())
        return bd.snap_rect is not None and bd.snap_rect.contains(center)   # снимок экрана годится, только если окно на этом экране

    def refresh(self):
        """Тема или обои поменялись: переключить стекло и перерисовать окно."""
        window = self.window
        if not isValid(window):
            return
        now = self.active()
        if now != self.state:
            self.state = now
            window.setProperty("glass_win", "true" if now else "false")
            for widget in [window] + window.findChildren(QWidget):   # правила стиля зависят от свойства окна
                widget.style().unpolish(widget)
                widget.style().polish(widget)
        window.update()

    def _key(self):
        w = self.window
        dpr = w.devicePixelRatioF()
        return (CURRENT.generation, round(w.width() * dpr), round(w.height() * dpr), dpr)

    def _build(self, key):
        bd = CURRENT
        _gen, w, h, dpr = key
        image = backdrop.frost_layer(bd.source, (w, h), bd.glass, bd.fill, bd.panel, bd.bg)
        pixmap = theme.pil_to_pixmap(image)
        pixmap.setDevicePixelRatio(dpr)
        self.cache = (key, pixmap)

    def _rebuild(self):
        if CURRENT is not None and CURRENT.source is not None and isValid(self.window):
            self._build(self._key())
            self.window.update()

    def eventFilter(self, obj, event):
        if obj is self.window and event.type() == QEvent.Type.Paint and self.state and CURRENT is not None:
            self._paint()
        return False

    def _paint(self):
        bd, window = CURRENT, self.window
        p = QPainter(window)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        if bd.source is not None:
            key = self._key()
            if self.cache is None or self.cache[0][0] != key[0]:
                self._build(key)
            elif self.cache[0] != key:
                self.timer.start()
            pixmap = self.cache[1]
            p.drawPixmap(QRectF(window.rect()), pixmap, QRectF(pixmap.rect()))
        elif bd.color_mode():
            bd._paint_flat(p, window, bd.panel, bd.glass["opacity"])
        elif bd.has_snapshot():
            bd._paint_snapshot(p, window, bd.panel, bd.glass["opacity"])
        p.end()


def attach_window_glass(window):
    """Включает для окна стеклянный фон темы (если она его просит). Вызывается в конструкторе окна."""
    if CURRENT is not None and getattr(window, "_window_glass", None) is None:
        window._window_glass = WindowGlass(window)
