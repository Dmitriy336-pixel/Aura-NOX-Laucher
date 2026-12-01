"""Предпросмотр темы для редактора: мини-лаунчер (плитки, командная строка, карточка настроек, боковая панель),
нарисованный прямо из цветов и размеров редактируемой темы. От темы самого приложения он не зависит,
поэтому рядом можно показать и светлую, и тёмную. Щелчок по элементу сообщает, какие параметры его задают."""
from PySide6.QtCore import QElapsedTimer, QEasingCurve, QPointF, QRectF, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QSizePolicy, QWidget

import math

import anim
import backdrop
import surface
import theme
from i18n import tr

BASE_W, BASE_H = 820, 420   # размеры сцены; она масштабируется под окно
TILE_NAMES = ("Браузер", "Заметки", "Музыка", "Игра", "Почта")
CAPTIONS = ("Заметки", "Музыка", "Игра")
# Параметры, которых нет на главной сцене: для них предпросмотр переключается на свою сцену.
SCENE_KEYS = {
    "notes": {"textbox_bg", "textbox_border", "textbox_text", "notes_family"},
    "states": {"ghost_hover", "danger_hover", "card_hover"},
    "anim": set(anim.THEME_PARAMS),
    "windows": {"glass_windows"},   # стекло окон настроек, заметок и производительности
    "rotate": {"wp_rotate"},        # смена обоев из подпапки wallpapers
}
CYCLE_MS = 2400.0       # длина одного круга демонстрации анимации
BACK_SCALE = 1.5        # обои и стекло в предпросмотре считаются в полтора раза крупнее сцены: так чётче


def scene_of(keys):
    """Сцена, на которой видно эти параметры: заметки, состояния «под курсором» или главная."""
    for scene, names in SCENE_KEYS.items():
        if any(k in names for k in keys):
            return scene
    return "main"


class ThemePreview(QWidget):
    picked = Signal(list)   # ключи параметров (цвета и формы) элемента, по которому щёлкнули

    def __init__(self, parent=None):
        super().__init__(parent)
        self.colors = {}
        self.shapes = {}
        self.tiles = ["#2d6a4f"]
        self.fonts = {}
        self.textures = {}
        self.hits = []          # (прямоугольник, ключи) в координатах сцены
        self.highlight = []     # ключи, которые сейчас правятся: их элементы обводятся
        self.caption = ""       # что меняет подсвеченный параметр (плашка внизу сцены)
        self.scene = "main"
        self.surface = "flat"   # стиль кнопок и плиток темы
        self.depth = 50
        self.wall_main = None   # обои (или образец рабочего стола для стекла) под плитками: QPixmap или None
        self.wall_frost = None  # матовое стекло боковой панели: QPixmap или None
        self.wall_items = None  # то, что видно сквозь стеклянные плитки и кнопки: QPixmap или None
        self.glass_cfg = dict(backdrop.GLASS_DEFAULTS)   # блок glass темы (какие части стеклянные)
        self.sample_back = False  # под стеклом образец рабочего стола, а не обои темы
        self.rotation = {"mode": "off", "thumbs": [], "index": -1, "total": 0}   # смена обоев: режим, QPixmap-превью набора, какая сейчас
        self._back_key = None
        self._fit_cache = None
        self.anims = {}         # значения анимаций темы (что не задано, берётся стандартное)
        self.demo_key = "speed"  # какую анимацию показывает сцена «Анимации»
        self.clock = QElapsedTimer()
        self.clock.start()
        self.tick = QTimer(self)
        self.tick.setInterval(16)
        self.tick.timeout.connect(self.update)
        self.old_frame = None   # снимок прежней сцены: на время смены поверх рисуется угасающим
        self.fade = 1.0
        self._fade_anim = None
        self.setMinimumSize(360, 184)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMouseTracking(True)

    def set_state(self, colors, shapes, tiles, fonts):
        self.colors, self.shapes, self.tiles, self.fonts = colors, shapes, tiles or ["#2d6a4f"], fonts
        self.update()

    def set_textures(self, pixmaps):
        """Текстуры кнопок панели для этой темы: {"normal"|"hover"|"active": QPixmap}. Пусто: кнопки цветные."""
        self.textures = dict(pixmaps)
        self.update()

    def textured(self, p, rect, kind, radius):
        """Рисует текстуру кнопки вместо цветной заливки; False, если для этого состояния текстуры нет."""
        pix = self.textures.get(kind) or self.textures.get("normal")
        if pix is None or pix.isNull():
            return False
        inset = self.shape("texture_inset")
        inner = rect.adjusted(inset, inset, -inset, -inset)
        side = min(pix.width(), pix.height())
        source = QRectF((pix.width() - side) / 2, (pix.height() - side) / 2, side, side)   # квадрат по центру, как в лаунчере
        path = QPainterPath()
        path.addRoundedRect(inner, radius, radius)
        p.save()
        p.setClipPath(path)
        p.drawPixmap(inner, pix, source)
        p.restore()
        key = {"normal": "texture_normal", "hover": "texture_hover", "active": "texture_active"}[kind if kind in self.textures else "normal"]
        self.hits.append((rect, [key, "texture_inset"]))
        return True

    def set_style(self, kind, depth):
        self.surface, self.depth = kind, depth
        self.update()

    def set_backdrop(self, source, bg, glass, shade):
        """Обои темы (PIL или None), параметры обоев и стекла и цвет затемнения (чёрный или белый).
        Стекло без обоев показывается на образце рабочего стола: настоящего снимка экрана в редакторе нет.
        Вызывать после set_state: цвета окна и панели берутся оттуда."""
        size = (round(BASE_W * BACK_SCALE), round(BASE_H * BACK_SCALE))
        any_glass = bool(glass["enabled"] or glass["tiles"] or glass["buttons"] or glass["windows"])
        sample = source is None and any_glass
        self.glass_cfg = dict(glass)
        if source is None and not sample:
            self.wall_main = self.wall_frost = self.wall_items = None
            self.sample_back = False
            self._back_key = None
            self.update()
            return
        fill = backdrop.hex_rgb(self.colors.get("window_bg", "#242424"))
        if sample:   # стекло без обоев: образец стола или, если выбран цвет окна, просто он
            source = backdrop.flat_image(size, fill) if glass.get("base") == "color" else backdrop.sample_desktop(size)
        panel = backdrop.hex_rgb(self.colors.get("glass_tint") or self.colors.get("panel_bg", "#2b2b2b"))
        key = (id(source), size, tuple(sorted(bg.items())), tuple(sorted(glass.items())), fill, panel, tuple(shade), sample)
        if key == self._back_key:
            return
        self._back_key = key
        self.sample_back = sample
        fit = "cover" if sample else bg["fit"]
        view_bg = dict(bg, fit="cover", zoom=100, off_x=0, off_y=0) if sample else bg   # образец стола лежит как есть
        offset = (view_bg["off_x"], view_bg["off_y"])
        fit_key = (id(source), size, fit, fill, view_bg["zoom"], offset)
        if self._fit_cache is None or self._fit_cache[0] != fit_key:
            self._fit_cache = (fit_key, backdrop.fit_image(source, size, fit, fill, view_bg["zoom"], offset))
        fitted = self._fit_cache[1]
        if sample:   # как в лаунчере: размытый стол, подкрашенный цветом окна
            main = backdrop.tint(backdrop.blur_image(fitted, glass["blur"]), fill, glass["opacity"])
        else:
            main = backdrop.main_layer(source, size, bg, fill, tuple(shade), fitted)
        self.wall_main = theme.pil_to_pixmap(main)
        self.wall_frost = (theme.pil_to_pixmap(backdrop.frost_layer(source, size, glass, fill, panel, view_bg, fitted))
                           if glass["enabled"] or glass["windows"] else None)
        if glass["tiles"] or glass["buttons"]:
            items = (backdrop.add_grain(backdrop.blur_image(fitted, glass["blur"]), glass["grain"]) if sample
                     else backdrop.item_layer(source, size, glass, bg, fill, tuple(shade), fitted))
            self.wall_items = theme.pil_to_pixmap(items)
        else:
            self.wall_items = None
        self.update()

    def set_rotation(self, mode, thumbs, index, total=None, when="launch"):
        """Смена обоев для сцены «Смена обоев»: режим (off, random, daytime), превью картинок набора (QPixmap), номер той,
        что показывается сейчас (-1: набора нет или она не из него), и когда меняется случайная (launch, show, hide)."""
        self.rotation = {"mode": mode, "thumbs": list(thumbs), "index": index, "total": len(thumbs) if total is None else total,
                         "when": when}
        self.update()

    def glass_item(self, p, rect, radius, fill, keys, kind):
        """Стеклянная плитка (kind "tiles") или кнопка панели ("buttons"), как в лаунчере: размытый фон, цвет с прозрачностью,
        светлая кромка. False: тут стекла нет, и рисовать надо обычно."""
        cfg = self.glass_cfg
        if self.wall_items is None or not cfg.get(kind) or (kind == "buttons" and not cfg.get("enabled")):
            return False
        rect = QRectF(rect)
        self.hits.append((rect, list(keys) + ["glass_edge", "glass_grain", "glass_blur"]))
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        k = self.wall_items.width() / BASE_W
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(rect, self.wall_items, QRectF(rect.x() * k, rect.y() * k, rect.width() * k, rect.height() * k))
        color = QColor(fill)
        color.setAlpha(round(255 * cfg["item_opacity"] / 100))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(color)
        p.drawRoundedRect(rect, radius, radius)
        p.restore()
        self.glass_edge(p, rect, radius)
        return True

    def glass_edge(self, p, rect, radius):
        """Тонкая кромка стеклянной части (яркость из темы)."""
        alpha = backdrop.edge_alpha(self.glass_cfg)
        if alpha > 0:
            light = self.c("window_bg").lightness() > 128
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(0, 0, 0, alpha) if light else QColor(255, 255, 255, alpha), 1))
            p.drawRoundedRect(QRectF(rect).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def set_anims(self, values):
        self.anims = dict(values)
        self.update()

    def sync_tick(self):
        """Таймер кадров нужен, пока показана демонстрация анимации или идёт смена сцены."""
        if self.scene == "anim" or self._fade_anim is not None:
            if not self.tick.isActive():
                self.tick.start()
        else:
            self.tick.stop()

    def set_highlight(self, keys, caption=""):
        for key in keys:
            if key in anim.THEME_PARAMS:
                self.demo_key = key
        self.highlight = list(keys)
        self.caption = caption
        self.update()

    def set_scene(self, scene):
        """Меняет сцену предпросмотра; прежняя плавно угасает (если анимации включены)."""
        if scene == self.scene:
            return
        if self._fade_anim is not None:
            self._fade_anim.stop()
        if self.isVisible() and anim.enabled("fx_pages") and anim.duration(240) > 0:
            self.old_frame = self.grab()
            self.fade = 0.0
            a = QVariantAnimation(self)
            a.setStartValue(0.0)
            a.setEndValue(1.0)
            a.setDuration(anim.duration(240))
            a.setEasingCurve(QEasingCurve.Type.OutCubic)
            a.valueChanged.connect(self._on_fade)
            a.finished.connect(self._end_fade)
            self._fade_anim = a
            a.start()
        self.scene = scene
        self.sync_tick()
        self.update()

    def _on_fade(self, value):
        self.fade = float(value)
        self.update()

    def _end_fade(self):
        self.old_frame = None
        self.fade = 1.0
        self._fade_anim = None
        self.sync_tick()
        self.update()

    # --- масштаб и мышь ---
    def _scale(self):
        return min(self.width() / BASE_W, self.height() / BASE_H)

    def _origin(self):
        k = self._scale()
        return (self.width() - BASE_W * k) / 2, (self.height() - BASE_H * k) / 2

    def _to_scene(self, pos):
        k = self._scale()
        ox, oy = self._origin()
        return QPointF((pos.x() - ox) / k, (pos.y() - oy) / k)

    def _hit(self, pos):
        point = self._to_scene(pos)
        for rect, keys in reversed(self.hits):  # что нарисовано позже, то сверху
            if rect.contains(point):
                return keys
        return None

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            keys = self._hit(event.position())
            if keys:
                self.picked.emit(list(keys))

    def mouseMoveEvent(self, event):
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._hit(event.position()) else Qt.CursorShape.ArrowCursor)

    # --- рисование ---
    def c(self, key):
        return QColor(self.colors.get(key, "#ff00ff"))

    def shape(self, key, default=6):
        return self.shapes.get(key, default)

    def make_font(self, px, bold=False, family=None):  # не font(): это имя занято у QWidget
        f = QFont(family or self.fonts.get("family") or "Segoe UI")
        f.setPixelSize(px)
        f.setBold(bold)
        return f

    def box(self, p, rect, keys, fill=None, radius=0.0, border=None, border_w=1.0, dashed=False, surf=False):
        """Прямоугольник со скруглением; запоминает, какие параметры его задают.
        surf=True: кнопка или плитка, её вид зависит от стиля поверхностей темы."""
        if surf:
            keys = list(keys) + ["surface_style", "surface_depth"]
        self.hits.append((QRectF(rect), keys))
        if surf and fill is not None and self.surface != "flat":
            surface.paint(p, rect, QColor(fill), radius, self.surface, self.depth)
            fill = None
        p.setBrush(QColor(fill) if fill is not None else Qt.BrushStyle.NoBrush)
        if border is not None:
            pen = QPen(QColor(border), border_w)
            if dashed:
                pen.setStyle(Qt.PenStyle.DashLine)
            half = border_w / 2
            p.setPen(pen)
            p.drawRoundedRect(QRectF(rect).adjusted(half, half, -half, -half), radius, radius)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRectF(rect), radius, radius)

    def text(self, p, rect, keys, string, color_key, px=13, bold=False, align=Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
             family=None, color=None):
        self.hits.append((QRectF(rect), keys))
        p.setFont(self.make_font(px, bold, family))
        p.setPen(color if color is not None else self.c(color_key))
        p.drawText(QRectF(rect), int(align), string)

    def paintEvent(self, _event):
        if not self.colors:
            return
        self.hits = []
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        k = self._scale()
        ox, oy = self._origin()
        p.translate(ox, oy)
        p.scale(k, k)
        p.setClipRect(QRectF(0, 0, BASE_W, BASE_H))
        self.draw_window(p)
        if self.scene == "notes":
            self.draw_notes_scene(p)
        elif self.scene == "states":
            self.draw_states_scene(p)
        elif self.scene == "anim":
            self.draw_anim_scene(p)
        elif self.scene == "windows":
            self.draw_windows_scene(p)
        elif self.scene == "rotate":
            self.draw_rotate_scene(p)
        else:
            self.draw_tiles(p)
            self.draw_command_bar(p)
            self.draw_card(p)
            self.draw_sidebar(p)
        self.draw_highlight(p)
        self.draw_caption(p)
        if self.old_frame is not None and self.fade < 1.0:     # прежняя сцена угасает поверх новой
            p.resetTransform()
            p.setClipping(False)
            p.setOpacity(1.0 - self.fade)
            p.drawPixmap(0, 0, self.old_frame)

    def draw_highlight(self, p):
        """Элементы правящегося сейчас параметра обводятся, чтобы было видно, что он меняет."""
        if not self.highlight:
            return
        pen = QPen(QColor("#ff2d95"), 2)
        pen.setStyle(Qt.PenStyle.DashLine)
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        for rect, keys in self.hits:
            if any(key in self.highlight for key in keys) and rect.width() < BASE_W - 2:
                p.drawRoundedRect(rect.adjusted(-2, -2, 2, 2), 4, 4)

    def draw_caption(self, p):
        """Плашка внизу сцены: что меняет выбранный параметр."""
        if not self.caption:
            return
        p.setFont(self.make_font(13, True, "Segoe UI"))
        width = min(BASE_W - 40, p.fontMetrics().horizontalAdvance(self.caption) + 80)
        rect = QRectF((BASE_W - width) / 2, BASE_H - 40, width, 28)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(20, 22, 26, 225))
        p.drawRoundedRect(rect, 14, 14)
        p.setPen(QColor("#ffffff"))
        p.drawText(rect, int(Qt.AlignmentFlag.AlignCenter), self.caption)

    def frost_rect(self, p, rect, radius):
        """Размытые обои из слоя стекла под прямоугольником rect (в координатах сцены)."""
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        k = self.wall_frost.width() / BASE_W
        p.save()
        p.setClipPath(clip)
        p.drawPixmap(rect, self.wall_frost, QRectF(rect.x() * k, rect.y() * k, rect.width() * k, rect.height() * k))
        p.restore()

    def mock_window(self, p, rect, title, nav, selected, glass_on):
        """Макет окна (настройки или заметки): стеклянный фон, если включено «Стекло на окнах», иначе сплошной цвет окна.
        Боковой список становится прозрачным (оттенок стекла), карточки остаются сплошными."""
        fr = float(min(self.shape("frame_radius"), 14))
        keys = ["glass_windows", "glass_opacity", "glass_blur", "glass_tint", "glass_grain"]
        if glass_on:
            self.hits.append((rect, keys))
            self.frost_rect(p, rect, fr)
        else:
            self.box(p, rect, ["window_bg", "glass_windows"], self.c("window_bg"), fr)
        self.text(p, QRectF(rect.x() + 16, rect.y() + 8, rect.width() - 32, 26), ["text"], title, "text", 14, True)
        side = QRectF(rect.x() + 8, rect.y() + 40, 112, rect.height() - 48)
        if glass_on:
            tint = QColor(self.c("glass_tint") if "glass_tint" in self.colors else self.c("panel_bg"))
            tint.setAlpha(round(255 * self.glass_cfg["opacity"] / 100))
            self.box(p, side, ["glass_tint", "glass_opacity"], tint, min(fr, 10))
        else:
            self.box(p, side, ["panel_bg"], self.c("panel_bg"), min(fr, 10))
        for i, name in enumerate(nav):
            row = QRectF(side.x() + 6, side.y() + 8 + i * 30, side.width() - 12, 26)
            if i == selected:
                self.box(p, row, ["nav_selected"], self.c("nav_selected"), 6)
            self.text(p, row.adjusted(8, 0, 0, 0), ["text"], name, "text", 12, i == selected)
        area = QRectF(side.right() + 10, side.y(), rect.right() - side.right() - 18, rect.height() - 48)
        for i in range(2):
            card = QRectF(area.x(), area.y() + i * 64, area.width(), 56)
            self.box(p, card, ["card_bg", "frame_radius"], self.c("card_bg"), min(fr, 10))
            self.text(p, QRectF(card.x() + 12, card.y() + 6, card.width() - 24, 22), ["text"],
                      (tr("Автозапуск"), tr("Звуки"))[i] if title == tr("Настройки") else (tr("Идеи"), tr("Планы"))[i], "text", 12, True)
            self.text(p, QRectF(card.x() + 12, card.y() + 28, card.width() - 90, 20), ["text_dim"], tr("Карточки остаются сплошными"),
                      "text_dim", 11)
            btn = QRectF(card.right() - 74, card.y() + 16, 62, 24)
            self.box(p, btn, ["button", "button_radius"], self.c("button"), min(self.shape("button_radius"), 12))
            self.text(p, btn, ["button_text"], "OK", "button_text", 12, False, Qt.AlignmentFlag.AlignCenter)

    def draw_windows_scene(self, p):
        """Окна настроек и заметок поверх обоев: со «Стеклом на окнах» их фон матовый, без него сплошной."""
        glass_on = bool(self.glass_cfg.get("windows")) and self.wall_frost is not None
        self.mock_window(p, QRectF(34, 26, 470, 292), tr("Настройки"),
                         (tr("Общие"), tr("Вид"), tr("Звук"), tr("Темы")), 1, glass_on)
        self.mock_window(p, QRectF(330, 116, 456, 268), tr("Заметки"),
                         (tr("Все"), tr("Идеи"), tr("Планы")), 0, glass_on)
        pill = QRectF(BASE_W - 218, 10, 208, 26)
        self.box(p, pill, ["glass_windows"], QColor(20, 22, 26, 215), 13)
        self.text(p, pill, ["glass_windows"], tr("Стекло окон: включено") if glass_on else tr("Стекло окон: выключено"),
                  "text", 12, True, Qt.AlignmentFlag.AlignCenter, color=QColor("#ffffff"))

    def draw_rotate_scene(self, p):
        """Смена обоев: картинки набора в ряд (при «по времени суток» с часами суток под ними), текущая обведена."""
        mode, thumbs, index = self.rotation["mode"], self.rotation["thumbs"], self.rotation["index"]
        if self.rotation["total"] > len(thumbs[:8]):
            index = index if 0 <= index < 8 else -1   # показаны не все картинки: отметка только если текущая среди показанных
        card = QRectF(40, 60, BASE_W - 80, 262)
        self.box(p, card, ["wp_rotate", "frame_radius"], QColor(20, 22, 26, 215), min(self.shape("frame_radius"), 14))
        titles = {"off": tr("Смена выключена: обои не меняются"),
                  "random": {"hide": tr("Случайная картинка при каждом закрытии окна"),
                             "show": tr("Случайная картинка при каждом открытии окна"),
                             "launch": tr("Случайная картинка на каждый запуск")}.get(self.rotation.get("when"), ""),
                  "daytime": tr("Картинка плавно меняется по времени суток")}
        self.text(p, QRectF(card.x() + 20, card.y() + 12, card.width() - 40, 28), ["wp_rotate"], titles.get(mode, ""), "text", 15, True,
                  color=QColor("#ffffff"))
        if not thumbs:
            self.text(p, QRectF(card.x() + 20, card.y() + 90, card.width() - 40, 80), ["wp_rotate"],
                      tr("Положи картинки в подпапку wallpapers папки темы"), "text", 14, False,
                      Qt.AlignmentFlag.AlignCenter, color=QColor("#aab1c0"))
            return
        n = min(len(thumbs), 8)
        gap = 10.0
        tw = (card.width() - 40 - gap * (n - 1)) / n
        th = min(116.0, tw * 0.68)
        for i in range(n):
            rect = QRectF(card.x() + 20 + i * (tw + gap), card.y() + 56, tw, th)
            clip = QPainterPath()
            clip.addRoundedRect(rect, 8, 8)
            p.save()
            p.setClipPath(clip)
            pm = thumbs[i]
            p.setOpacity(1.0 if mode != "off" and (i == index or mode == "daytime") else (0.45 if mode == "off" else 0.55))
            sw, sh, aim = float(pm.width()), float(pm.height()), rect.width() / rect.height()
            cw, ch = (sh * aim, sh) if sw / sh > aim else (sw, sw / aim)   # по центру с обрезкой, без искажения
            p.drawPixmap(rect, pm, QRectF((sw - cw) / 2, (sh - ch) / 2, cw, ch))
            p.restore()
            self.hits.append((rect, ["wp_rotate"]))
            if i == index and mode != "off":
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(self.c("accent"), 3))
                p.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), 8, 8)
            if mode == "daytime" and self.rotation["total"] == n:   # часы подписываем, только если показаны все картинки набора
                a, b = round(i * 24 / n), round((i + 1) * 24 / n)
                self.text(p, QRectF(rect.x(), rect.bottom() + 6, rect.width(), 20), ["wp_rotate"], f"{a:02d}–{b:02d} ч", "text", 12, False,
                          Qt.AlignmentFlag.AlignCenter, color=QColor("#cfd5e2"))
        if mode == "daytime" and self.rotation["total"] == n:    # шкала суток и отметка «сейчас»
            y = card.y() + 56 + th + 36
            x0, x1 = card.x() + 20, card.right() - 20
            p.setPen(QPen(QColor("#6b7384"), 2))
            p.drawLine(QPointF(x0, y), QPointF(x1, y))
            for hour in (0, 6, 12, 18, 24):
                x = x0 + (x1 - x0) * hour / 24
                p.drawLine(QPointF(x, y - 5), QPointF(x, y + 5))
            import datetime
            now = datetime.datetime.now()
            x = x0 + (x1 - x0) * (now.hour + now.minute / 60) / 24
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(self.c("accent"))
            p.drawEllipse(QPointF(x, y), 6, 6)
        elif mode == "random":
            note = {"hide": tr("Новая картинка выбирается, когда окно закрывают: к следующему открытию она уже готова"),
                    "show": tr("Новая картинка выбирается каждый раз, когда окно открывают"),
                    "launch": tr("Выбор делается при запуске лаунчера и не меняется до следующего")}
            self.text(p, QRectF(card.x() + 20, card.bottom() - 40, card.width() - 40, 26), ["wp_rotate"],
                      note.get(self.rotation.get("when"), ""), "text", 12, False,
                      Qt.AlignmentFlag.AlignCenter, color=QColor("#aab1c0"))

    def draw_notes_scene(self, p):
        """Окно заметок: вкладки, панель инструментов и большое поле с текстом."""
        br, er, fr = self.shape("button_radius"), self.shape("entry_radius"), self.shape("frame_radius")
        notes_family = self.fonts.get("notes_family")
        for i, name in enumerate(("Заметка 1", "Идеи", "Планы")):
            rect = QRectF(40 + i * 130, 24, 122, 30)
            self.box(p, rect, ["nav_selected", "frame_radius"] if i == 1 else ["card_bg", "frame_radius"],
                     self.c("nav_selected") if i == 1 else self.c("card_bg"), min(fr, 12))
            self.text(p, rect, ["text"], name, "text", 13, i == 1, Qt.AlignmentFlag.AlignCenter)
        for i, glyph in enumerate(("B", "I", "U", "🔗", "•")):
            rect = QRectF(40 + i * 42, 68, 36, 30)
            hover = i == 2
            self.box(p, rect, ["button_hover" if hover else "button", "button_radius"],
                     self.c("button_hover" if hover else "button"), br)
            self.text(p, rect, ["button_text"], glyph, "button_text", 14, i == 0, Qt.AlignmentFlag.AlignCenter)
        area = QRectF(40, 112, BASE_W - 80, BASE_H - 160)
        self.box(p, area, ["textbox_bg", "textbox_border", "entry_radius"], self.c("textbox_bg"), er, self.c("textbox_border"), 1)
        x = area.x() + 18
        self.text(p, QRectF(x, area.y() + 14, 500, 28), ["accent", "notes_family"], "Список дел на неделю", "accent", 20, True,
                  family=notes_family)
        lines = ("Купить продукты и позвонить в сервис.", "Подготовить заметки к встрече в четверг.", "Идея: добавить тёмную тему для заметок.")
        for i, line in enumerate(lines):
            self.text(p, QRectF(x, area.y() + 54 + i * 30, area.width() - 40, 26), ["textbox_text", "notes_family"], line,
                      "textbox_text", 16, family=notes_family)
        sel = QRectF(x, area.y() + 54 + 3 * 30 + 2, 250, 24)
        self.box(p, sel, ["select_bg"], self.c("select_bg"), 4)
        self.text(p, sel.adjusted(6, 0, 0, 0), ["textbox_text", "notes_family"], "Выделенный текст в заметке", "textbox_text", 15,
                  family=notes_family)
        self.text(p, QRectF(x, area.y() + 54 + 4 * 30 + 8, 400, 26), ["link", "notes_family"], "https://example.com/ссылка", "link", 15,
                  family=notes_family)

    def draw_anim_scene(self, p):
        """Показывает выбранную анимацию по кругу с текущими значениями (скорость делит все длительности)."""
        values = {key: spec[1] for key, spec in anim.THEME_PARAMS.items()}
        values.update(self.anims)
        speed = max(0.1, float(values["speed"]))
        t = self.clock.elapsed() % CYCLE_MS
        key = self.demo_key if self.demo_key in anim.THEME_PARAMS else "speed"

        def dur(ms):
            return ms / speed

        def prog(start, ms):
            return min(1.0, max(0.0, (t - start) / dur(ms)))

        def out(x):
            return 1 - (1 - x) ** 3

        def bounce(x):          # как QEasingCurve.OutBounce
            n, d = 7.5625, 2.75
            if x < 1 / d:
                return n * x * x
            if x < 2 / d:
                x -= 1.5 / d
                return n * x * x + 0.75
            if x < 2.5 / d:
                x -= 2.25 / d
                return n * x * x + 0.9375
            x -= 2.625 / d
            return n * x * x + 0.984375

        tiles = self.tiles
        radius = self.shape("tile_radius")

        def tile(cx, cy, size, k=1.0, alpha=1.0, index=0, shadow=0.0, name=""):
            rect = QRectF(cx - size * k / 2, cy - size * k / 2, size * k, size * k)
            p.setOpacity(max(0.0, min(1.0, alpha)))
            if shadow > 0:
                p.setPen(Qt.PenStyle.NoPen)
                for i in range(1, 7):
                    c = QColor(0, 0, 0)
                    c.setAlphaF(0.10 * shadow * (1 - i / 7))
                    p.setBrush(c)
                    p.drawRoundedRect(rect.translated(0, 6).adjusted(-i, -i, i, i), radius + i, radius + i)
            fill = QColor(tiles[index % len(tiles)])
            self.box(p, rect, ["tile_radius"], fill, radius)
            if name:
                self.text(p, rect, ["tile_text_light", "tile_text_dark"], name, "tile_text_light", 14,
                          align=Qt.AlignmentFlag.AlignCenter, color=self.tile_text_color(fill))
            p.setOpacity(1.0)

        cx, cy = BASE_W / 2, 175.0
        label = ""
        if key == "press_scale":
            label = "Нажатие: плитка уменьшается и пружинит обратно"
            ps = float(values["press_scale"])
            if t < 300:
                k = 1.0
            elif t < 300 + dur(anim.PRESS_MS):
                k = 1 - (1 - ps) * out(prog(300, anim.PRESS_MS))
            elif t < 800:
                k = ps
            else:
                k = ps + (1 - ps) * bounce(prog(800, anim.RELEASE_MS))
            tile(cx, cy, 130, k, 1.0, 0, 0.0, "Браузер")
        elif key == "lift_scale":
            label = "Перетаскивание: плитка приподнимается и садится обратно"
            ls = float(values["lift_scale"])
            up = out(prog(300, anim.LIFT_MS))
            down = out(prog(1300, anim.DROP_MS))
            k = 1 + (ls - 1) * (up - down)
            tile(cx, cy, 130, k, 1.0, 1, (up - down), "Заметки")
        elif key in ("add_from", "cascade_step_ms", "speed"):
            label = {"add_from": "Новая плитка вырастает", "cascade_step_ms": "Плитки появляются каскадом",
                     "speed": "Каскад плиток и нажатие: общая скорость"}[key]
            count = 5 if key != "add_from" else 1
            step = min(float(values["cascade_step_ms"]), anim.CASCADE_MAX_MS / max(1, count)) if count > 1 else 0
            size, gap = 96, 22
            x0 = cx - (count * size + (count - 1) * gap) / 2 + size / 2
            for i in range(count):
                start = 250 + i * dur(step)
                g = out(prog(start, anim.APPEAR_MS))
                af = float(values["add_from"])
                k = af + (1 - af) * g
                if key == "speed" and i == 2 and t > 1500:          # одна плитка ещё и «нажимается»
                    ps = float(values["press_scale"])
                    if t < 1500 + dur(anim.PRESS_MS):
                        k *= 1 - (1 - ps) * out(prog(1500, anim.PRESS_MS))
                    elif t < 1800:
                        k *= ps
                    else:
                        k *= ps + (1 - ps) * bounce(prog(1800, anim.RELEASE_MS))
                tile(x0 + i * (size + gap), cy, size, k, g, i, 0.0, TILE_NAMES[i])
        elif key == "window_from":
            label = "Окно вырастает при открытии"
            wf = float(values["window_from"])
            g = out(prog(250, anim.WINDOW_SCALE_MS))
            a = out(prog(250, anim.FADE_MS))
            k = wf + (1 - wf) * g
            rect = QRectF(cx - 190 * k, cy - 110 * k, 380 * k, 220 * k)
            p.setOpacity(a)
            self.box(p, rect, ["window_bg", "frame_radius"], self.c("panel_bg"), self.shape("frame_radius"))
            self.text(p, QRectF(rect.x() + 14 * k, rect.y() + 10 * k, rect.width() - 28 * k, 24 * k), ["text"], "Настройки", "text", 15, True)
            for i in range(3):
                self.box(p, QRectF(rect.x() + 14 * k, rect.y() + (46 + i * 52) * k, rect.width() - 28 * k, 40 * k), ["card_bg"],
                         self.c("card_bg"), 8 * k)
            p.setOpacity(1.0)
        elif key == "shake_px":
            label = "Ошибка: командная строка трясётся"
            tt = prog(500, anim.SHAKE_MS)
            dx = math.sin(tt * math.pi * 5) * float(values["shake_px"]) * (1 - tt) if 0 < tt < 1 else 0.0
            rect = QRectF(cx - 230 + dx, cy - 22, 460, 44)
            self.box(p, rect, ["cmd_box_bg"], self.c("cmd_box_bg"), 14, self.c("error") if tt > 0 else self.c("cmd_line"), 1.5)
            self.text(p, rect.adjusted(16, 0, -16, 0), ["error"], "Нет такой команды", "error", 15)
        elif key == "bar_rise_px":
            label = "Командная строка выезжает снизу"
            g = out(prog(400, anim.BAR_RISE_MS))
            rect = QRectF(cx - 230, cy - 22 + float(values["bar_rise_px"]) * (1 - g), 460, 44)
            p.setOpacity(g)
            self.box(p, rect, ["cmd_box_bg"], self.c("cmd_box_bg"), 14, self.c("cmd_line"), 1)
            self.text(p, rect.adjusted(16, 0, -16, 0), ["text"], "weather Варшава", "text", 15)
            p.setOpacity(1.0)
        else:  # page_slide_px
            label = "Новая страница настроек поднимается и проявляется"
            g = out(prog(400, anim.PAGE_MS))
            rect = QRectF(cx - 190, cy - 100 + float(values["page_slide_px"]) * (1 - g), 380, 200)
            p.setOpacity(g)
            self.box(p, rect, ["card_bg"], self.c("card_bg"), self.shape("frame_radius"))
            self.text(p, QRectF(rect.x() + 18, rect.y() + 14, 340, 26), ["text"], "Новая страница", "text", 16, True)
            self.text(p, QRectF(rect.x() + 18, rect.y() + 48, 340, 22), ["text_dim"], "Пояснение к параметру", "text_dim", 13)
            for i in range(2):
                self.box(p, QRectF(rect.x() + 18, rect.y() + 84 + i * 48, 344, 36), ["entry_bg"], self.c("entry_bg"), 8)
            p.setOpacity(1.0)
        self.text(p, QRectF(0, 318, BASE_W, 26), ["text_dim"], label, "text_dim", 14, False, Qt.AlignmentFlag.AlignCenter)
        self.text(p, QRectF(0, 344, BASE_W, 22), ["text_dim"], "Показ идёт по кругу с текущими значениями", "text_dim", 11, False,
                  Qt.AlignmentFlag.AlignCenter)

    def draw_states_scene(self, p):
        """Пары «обычная → под курсором» для кнопок и карточек."""
        br, fr = self.shape("button_radius"), self.shape("frame_radius")
        pairs = (
            ("Кнопка", ("button", "button_hover"), "button_text", br, False),
            ("Прозрачная кнопка", (None, "ghost_hover"), "ghost_text", br, True),
            ("Опасная кнопка", ("danger", "danger_hover"), "danger_text", br, False),
            ("Включённая кнопка", ("active", "active_hover"), "active_text", br, False),
            ("Карточка", ("card_bg", "card_hover"), "text", fr, False),
        )
        for i, (title, (normal, hover), text_key, radius, ghost) in enumerate(pairs):
            col, row = i % 2, i // 2
            x, y = 40 + col * 390, 30 + row * 125
            self.text(p, QRectF(x, y, 340, 20), ["text_dim"], title, "text_dim", 13, True)
            left, right = QRectF(x, y + 28, 150, 56), QRectF(x + 190, y + 28, 150, 56)
            fancy = text_key != "text"          # у карточки стиль поверхностей не меняется
            self.box(p, left, [normal or "button_border", "button_radius"], self.c(normal) if normal else None, radius,
                     self.c("button_border") if ghost else None, 1, surf=fancy)
            self.box(p, right, [hover, "button_radius"], self.c(hover), radius, self.c("button_border") if ghost else None, 1,
                     surf=fancy and not ghost)
            self.text(p, left, [text_key], "Обычная", text_key, 13, align=Qt.AlignmentFlag.AlignCenter)
            self.text(p, right, [text_key], "Под курсором", text_key, 13, align=Qt.AlignmentFlag.AlignCenter)
            self.text(p, QRectF(x + 152, y + 28, 36, 56), ["text_dim"], "→", "text_dim", 20, align=Qt.AlignmentFlag.AlignCenter)

    def draw_window(self, p):
        self.box(p, QRectF(0, 0, BASE_W, BASE_H), ["window_bg", "frame_radius"], self.c("window_bg"),
                 self.shape("frame_radius"))
        if self.wall_main is not None:   # обои (или размытый стол под стеклом) поверх цвета окна, под плитками
            whole = QRectF(0, 0, BASE_W, BASE_H)
            clip = QPainterPath()
            clip.addRoundedRect(whole, self.shape("frame_radius"), self.shape("frame_radius"))
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(whole, self.wall_main, QRectF(self.wall_main.rect()))
            p.restore()
            self.hits.append((whole, ["glass_on", "glass_tiles", "glass_buttons", "glass_blur", "glass_opacity"]
                              if self.sample_back else ["wallpaper", "wp_fit", "wp_zoom", "wp_off_x", "wp_off_y", "wp_blur", "wp_dim"]))

    def tile_text_color(self, fill):
        r, g, b = fill.red(), fill.green(), fill.blue()
        return self.c("tile_text_dark") if 0.299 * r + 0.587 * g + 0.114 * b > 160 else self.c("tile_text_light")

    def draw_tiles(self, p):
        gap = self.shape("tile_gap", 8)
        size = max(48.0, min(96.0, (480 - 6 * gap) / 3))
        radius = self.shape("tile_radius")
        x0, y0 = 12 + gap, 12 + gap
        row_h = size + 22
        tile_family = self.fonts.get("tile_family")
        self.tiles_bottom = y0 + 2 * row_h + 2 * gap
        for index in range(6):
            r, col = divmod(index, 3)
            x = x0 + col * (size + 2 * gap)
            y = y0 + r * (row_h + 2 * gap)
            rect = QRectF(x, y, size, size)
            if index == 0:   # служебная плитка «+»
                self.box(p, rect, ["tile_border", "tile_radius"], None, radius, self.c("tile_border"), 2)
                p.setPen(QPen(self.c("tile_border"), 3))
                m = size / 2
                p.drawLine(QPointF(x + m - 12, y + m), QPointF(x + m + 12, y + m))
                p.drawLine(QPointF(x + m, y + m - 12), QPointF(x + m, y + m + 12))
                continue
            fill = QColor(self.tiles[(index - 1) % len(self.tiles)])
            if index == 5:   # место, куда встанет перетаскиваемая плитка
                faint = self.c("drag_target")
                faint.setAlpha(28)
                self.box(p, rect, ["drag_target", "tile_radius"], faint, radius, self.c("drag_target"), 2, dashed=True)
                continue
            lifted = index == 4  # приподнятая плитка: чуть больше, с тенью и каёмкой
            if lifted:
                p.setPen(Qt.PenStyle.NoPen)
                for i in range(1, 6):
                    shade = QColor(0, 0, 0)
                    shade.setAlphaF(0.07 * (1 - i / 6))
                    p.setBrush(shade)
                    p.drawRoundedRect(rect.translated(0, 4).adjusted(-i, -i, i, i), radius + i, radius + i)
                rect = rect.adjusted(-3, -3, 3, 3)
            if self.glass_item(p, rect, radius, fill, ["tile_radius", "tile_gap", "glass_tiles", "glass_item_opacity"], "tiles"):
                if lifted:   # каёмка приподнятой плитки поверх стекла
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.setPen(QPen(self.c("drag_source"), 2))
                    p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
            else:
                self.box(p, rect, ["tile_radius", "tile_gap"], fill, radius,
                         self.c("drag_source") if lifted else None, 2, surf=True)
            name = TILE_NAMES[index - 1]
            self.text(p, rect.adjusted(4, 4, -4, -4), ["tile_text_light", "tile_text_dark"], name, "tile_text_light",
                      13, align=Qt.AlignmentFlag.AlignCenter, family=tile_family, color=self.tile_text_color(fill))
            if index == 2:   # выбранная плитка
                width = self.shape("select_width", 3)
                self.hits.append((rect.adjusted(-width, -width, width, width), ["tile_select", "select_width"]))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(self.c("tile_select"), width))
                half = width / 2
                p.drawRoundedRect(rect.adjusted(half, half, -half, -half), radius, radius)
            if r == 1 and index in (3,):
                self.text(p, QRectF(x, y + size + 3, size, 18), ["caption"], CAPTIONS[index - 3], "caption", 11,
                          align=Qt.AlignmentFlag.AlignCenter)

    def draw_command_bar(self, p):
        y = self.tiles_bottom + 2
        info = QRectF(12, y, 496, 58)
        self.box(p, info, ["cmd_panel_bg"], self.c("cmd_panel_bg"), 10)
        self.text(p, QRectF(24, y + 4, 140, 24), ["accent"], "calc", "accent", 14, True)
        self.text(p, QRectF(84, y + 4, 400, 24), ["text_dim"], "2 + 2 — калькулятор", "text_dim", 13)
        self.hits.append((QRectF(20, y + 29, 480, 1), ["cmd_line"]))
        p.fillRect(QRectF(20, y + 29, 480, 1), self.c("cmd_line"))
        self.text(p, QRectF(24, y + 32, 220, 22), ["error"], "Нет такой команды", "error", 13)
        self.text(p, QRectF(250, y + 32, 240, 22), ["success"], "✓ Готово", "success", 13)
        entry = QRectF(12, y + 64, 496, 40)
        self.box(p, entry, ["cmd_box_bg", "cmd_line"], self.c("cmd_box_bg"), 14, self.c("cmd_line"), 1)
        self.text(p, entry.adjusted(14, 0, -14, 0), ["text"], "weather Варшава", "text", 14)

    def draw_card(self, p):
        x, y, w = 524.0, 12.0, 224.0
        radius = self.shape("frame_radius")
        self.box(p, QRectF(x, y, w, 396), ["card_bg", "frame_radius"], self.c("card_bg"), radius)
        pad = 12
        iw = w - 2 * pad - 14   # справа место под полосу прокрутки
        ix = x + pad
        er = self.shape("entry_radius")
        br = self.shape("button_radius")
        self.text(p, QRectF(ix, y + 10, iw, 20), ["text"], "Настройки", "text", 14, True)
        self.text(p, QRectF(ix, y + 32, iw, 18), ["text_dim"], "Пояснение к параметру", "text_dim", 12)
        self.text(p, QRectF(ix, y + 52, 100, 18), ["accent"], "Выделенное", "accent", 12, True)
        self.text(p, QRectF(ix + 90, y + 52, 100, 18), ["link"], "ссылка", "link", 12)
        self.box(p, QRectF(ix, y + 78, iw, 22), ["nav_selected"], self.c("nav_selected"), 4)
        self.text(p, QRectF(ix + 8, y + 78, iw - 16, 22), ["text"], "Выбранный раздел", "text", 12)
        self.box(p, QRectF(ix, y + 102, iw, 22), ["select_bg"], self.c("select_bg"), 4)
        self.text(p, QRectF(ix + 8, y + 102, iw - 16, 22), ["text"], "Выделенная строка", "text", 12)
        # поля ввода
        self.box(p, QRectF(ix, y + 132, iw, 26), ["entry_bg", "entry_border", "entry_radius"], self.c("entry_bg"), er,
                 self.c("entry_border"), 1)
        self.text(p, QRectF(ix + 8, y + 132, iw - 16, 26), ["entry_text"], "Текст в поле", "entry_text", 12)
        self.box(p, QRectF(ix, y + 162, iw, 26), ["entry_bg", "entry_border", "entry_radius"], self.c("entry_bg"), er,
                 self.c("entry_border"), 1)
        self.text(p, QRectF(ix + 8, y + 162, iw - 16, 26), ["entry_placeholder"], "Подсказка в поле", "entry_placeholder", 12)
        # список
        self.box(p, QRectF(ix, y + 194, iw, 26), ["dropdown_bg", "entry_radius"], self.c("dropdown_bg"), er)
        self.text(p, QRectF(ix + 8, y + 194, iw - 16, 26), ["dropdown_text"], "Список  ▾", "dropdown_text", 12)
        self.box(p, QRectF(ix, y + 222, iw, 22), ["dropdown_hover"], self.c("dropdown_hover"), 4)
        self.text(p, QRectF(ix + 8, y + 222, iw - 16, 22), ["dropdown_text"], "Строка под курсором", "dropdown_text", 12)
        # переключатели и ползунок
        for i, (key, on) in enumerate((("switch_off", False), ("button", True))):
            sx = ix + i * 46
            self.box(p, QRectF(sx, y + 254, 36, 18), [key], self.c(key), 9)
            p.setBrush(QColor("#ffffff"))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawEllipse(QRectF(sx + (19 if on else 2), y + 256, 14, 14))
        self.box(p, QRectF(ix + 96, y + 261, iw - 96, 4), ["slider_track"], self.c("slider_track"), 2)
        self.box(p, QRectF(ix + 96, y + 261, (iw - 96) * 0.55, 4), ["button"], self.c("button"), 2)
        # сегменты
        seg = QRectF(ix, y + 282, iw, 26)
        self.box(p, seg, ["segmented_bg", "entry_radius"], self.c("segmented_bg"), er)
        self.box(p, QRectF(ix + 2, y + 284, iw / 2 - 2, 22), ["button", "button_radius"], self.c("button"), br)
        self.text(p, QRectF(ix + 2, y + 284, iw / 2 - 2, 22), ["button_text"], "Светлая", "button_text", 12,
                  align=Qt.AlignmentFlag.AlignCenter)
        self.box(p, QRectF(ix + iw / 2, y + 284, iw / 2 - 2, 22), ["segmented_hover", "button_radius"],
                 self.c("segmented_hover"), br)
        self.text(p, QRectF(ix + iw / 2, y + 284, iw / 2 - 2, 22), ["text"], "Тёмная", "text", 12,
                  align=Qt.AlignmentFlag.AlignCenter)
        # кнопки
        bw = (iw - 12) / 3
        bx = ix
        self.box(p, QRectF(bx, y + 316, bw, 28), ["button", "button_radius"], self.c("button"), br, surf=True)
        self.text(p, QRectF(bx, y + 316, bw, 28), ["button_text"], "Кнопка", "button_text", 12, align=Qt.AlignmentFlag.AlignCenter)
        bx += bw + 6
        self.box(p, QRectF(bx, y + 316, bw, 28), ["button_border", "button_radius"], None, br, self.c("button_border"), 1)
        self.text(p, QRectF(bx, y + 316, bw, 28), ["ghost_text"], "Пустая", "ghost_text", 12, align=Qt.AlignmentFlag.AlignCenter)
        bx += bw + 6
        self.box(p, QRectF(bx, y + 316, bw, 28), ["danger", "button_radius"], self.c("danger"), br, surf=True)
        self.text(p, QRectF(bx, y + 316, bw, 28), ["danger_text"], "Удалить", "danger_text", 12, align=Qt.AlignmentFlag.AlignCenter)
        # под кнопками: наведение, значок «?» и всплывающая подсказка
        self.box(p, QRectF(ix, y + 350, 60, 24), ["button_hover", "button_radius"], self.c("button_hover"), br, surf=True)
        self.text(p, QRectF(ix, y + 350, 60, 24), ["button_text"], "Курсор", "button_text", 11, align=Qt.AlignmentFlag.AlignCenter)
        self.box(p, QRectF(ix + 68, y + 350, 24, 24), ["help_badge"], self.c("help_badge"), 12)
        self.text(p, QRectF(ix + 68, y + 350, 24, 24), ["help_text"], "?", "help_text", 13, True, Qt.AlignmentFlag.AlignCenter)
        self.box(p, QRectF(ix + 98, y + 350, iw - 98, 24), ["tooltip_bg"], self.c("tooltip_bg"), 4)
        self.text(p, QRectF(ix + 98, y + 350, iw - 98, 24), ["tooltip_text"], "Подсказка", "tooltip_text", 11,
                  align=Qt.AlignmentFlag.AlignCenter)
        # полоса прокрутки справа
        sw = max(4.0, min(14.0, float(self.shape("scrollbar_width", 14))) - 4)
        sx = x + w - sw - 6
        self.box(p, QRectF(sx, y + 12, sw, 150), ["scrollbar", "scrollbar_width"], self.c("scrollbar"), sw / 2)
        self.box(p, QRectF(sx, y + 170, sw, 60), ["scrollbar_hover", "scrollbar_width"], self.c("scrollbar_hover"), sw / 2)

    def draw_sidebar(self, p):
        w = 56.0
        gap = float(self.shape("sidebar_gap", 8))   # отступ панели от краёв окна
        x, y = BASE_W - w - gap, gap
        radius = self.shape("sidebar_radius")
        pr = self.shape("sidebar_panel_radius", self.shape("frame_radius"))   # скругление самой панели
        panel = QRectF(x, y, w, BASE_H - 2 * gap)
        ph = panel.height()
        if self.wall_frost is not None and self.glass_cfg.get("enabled"):   # стеклянная панель: размытые обои под ней и тонкая кромка
            clip = QPainterPath()
            clip.addRoundedRect(panel, pr, pr)
            k = self.wall_frost.width() / BASE_W
            p.save()
            p.setClipPath(clip)
            p.drawPixmap(panel, self.wall_frost, QRectF(x * k, y * k, w * k, ph * k))
            p.restore()
            self.hits.append((panel, ["glass_on", "glass_opacity", "glass_blur", "glass_tint", "glass_edge", "glass_grain", "sidebar_panel_radius", "sidebar_gap"]))
            self.glass_edge(p, panel, pr)
        else:
            self.box(p, panel, ["panel_bg", "sidebar_panel_radius", "sidebar_gap"], self.c("panel_bg"), pr)
        self.box(p, QRectF(x, y, w, 12), ["panel_top_bg"], self.c("panel_top_bg"), 4)
        glyphs = ("⚙", "✎", "⚡", ">_")
        icon_family = self.fonts.get("icon_family") or "Segoe UI Symbol"
        for i, glyph in enumerate(glyphs):
            by = y + 22 + i * 52
            rect = QRectF(x + 6, by, 44, 44)
            fill = ("button", "button_hover", "active", "button")[i]
            text_key = "active_text" if i == 2 else "button_text"
            keys = {0: ["button", "sidebar_radius"], 1: ["button_hover", "sidebar_radius"],
                    2: ["active", "sidebar_radius"], 3: ["button", "sidebar_radius"]}[i]
            kind = ("normal", "hover", "active", "normal")[i]
            if not self.textured(p, rect, kind, radius) and not self.glass_item(
                    p, rect, radius, self.c(fill), keys + ["glass_buttons", "glass_item_opacity"], "buttons"):
                self.box(p, rect, keys, self.c(fill), radius, surf=True)
            self.text(p, rect, [text_key], glyph, text_key, 20 if i < 3 else 16, i == 3,
                      Qt.AlignmentFlag.AlignCenter, family=icon_family if i < 3 else None)
            if i == 3:  # выбрана с клавиатуры
                self.hits.append((rect, ["select_border"]))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(self.c("select_border"), 3))
                p.drawRoundedRect(rect.adjusted(1.5, 1.5, -1.5, -1.5), radius, radius)
        # включённая кнопка под курсором: отдельным маленьким образцом
        by = y + 22 + 4 * 52
        rect = QRectF(x + 6, by, 44, 30)
        if not self.textured(p, rect, "active", radius) and not self.glass_item(
                p, rect, radius, self.c("active_hover"), ["active_hover", "sidebar_radius", "glass_buttons"], "buttons"):
            self.box(p, rect, ["active_hover", "sidebar_radius"], self.c("active_hover"), radius, surf=True)
        self.text(p, rect, ["active_text"], "⚡", "active_text", 16, False, Qt.AlignmentFlag.AlignCenter, family=icon_family)
        # кольцо у кнопки при включении режима
        ring = QRectF(x + 6, by + 40, 44, 44)
        self.hits.append((ring, ["pulse_ring"]))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(self.c("pulse_ring"), 2))
        p.drawRoundedRect(ring.adjusted(5, 5, -5, -5), radius, radius)
