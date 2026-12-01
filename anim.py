"""Анимации интерфейса. Все короткие, одинаковые по характеру и выключаются одной настройкой («Анимации»).

Режимы: "normal" (как задумано), "fast" (вдвое короче), "off" (без анимаций, всё происходит мгновенно).
Что есть:
  • плавное появление окон: окно, у которого стоит признак FADE_IN = True, проявляется само при каждом показе
    (фильтр событий ставит install(); в самих окнах кода для этого больше не нужно);
  • плавная подсветка плиток при наведении и движение переключателей (используют duration() и blend());
  • плитки: «нажатие» (плитка чуть уменьшается и пружинит обратно), рамка выбора плавно едет от плитки к плитке,
    плитки появляются каскадом (cascade_delays());
  • добавление и удаление плиток: новая «вырастает», удалённая гаснет, соседи плавно сдвигаются;
  • кнопки боковой панели (и кнопки справа от командной строки): подсветка и включённое состояние меняются
    плавно, при нажатии кнопка уменьшается и пружинит обратно, у ⚡ в момент включения режима бежит кольцо;
  • настройки: новый раздел проявляется и чуть поднимается, блоки раскрываются плавно по высоте;
    заметки: при переходе к другой заметке название и текст проявляются;
  • смена светлой и тёмной темы: старый вид растворяется в новом (veil_windows / fade_veils);
  • колесо мыши прокручивает плавно, с торможением (smooth_scroll);
  • окна настроек, заметок и режима производительности вырастают с 97% до 100% (признак SCALE_IN);
  • командная строка: подъём снизу при открытии, плавная высота панели, покачивание при ошибке, спиннер у
    фонового действия, который превращается в галочку или крестик;
  • перетаскивание: плитка приподнимается и едет за мышью, остальные плавно расступаются, при отпускании она
    плавно садится на место;
Окна при закрытии мгновенно пропадают: плавное исчезновение задержало бы фокус и вставку из буфера.
Длительности собраны здесь, чтобы весь интерфейс двигался одинаково."""
from PySide6.QtCore import QTimer, QAbstractAnimation, QEasingCurve, QEvent, QObject, QPropertyAnimation, QRect, Qt, QVariantAnimation
from PySide6.QtGui import QColor
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QAbstractItemView, QApplication, QGraphicsOpacityEffect, QWidget
from shiboken6 import isValid

SCALE = {"normal": 1.0, "fast": 0.5, "off": 0.0}
FADE_MS = 130    # появление окна
PAGE_MS = 170           # новая страница настроек и новая заметка проявляются
PAGE_SLIDE_PX = 14      # страница настроек ещё и чуть поднимается
EXPAND_MS = 200         # блок настроек раскрывается и сворачивается
THEME_MS = 280          # смена светлой и тёмной темы: старый вид растворяется в новом
WALLPAPER_MS = 700      # смена обоев по времени суток: старая картинка медленно растворяется в новой
SCROLL_NOTCH_PX = 70    # на сколько px прокручивает один щелчок колеса
SCROLL_MS = 260         # и за сколько он доезжает (с торможением в конце)
WINDOW_FROM = 0.97      # окно с признаком SCALE_IN появляется с этого размера и вырастает до 100%
WINDOW_SCALE_MS = 170
HOVER_MS = 110   # подсветка плитки
SWITCH_MS = 130  # движение переключателя
PRESS_SCALE = 0.93      # до какого размера уменьшается нажатая плитка
PRESS_MS = 70           # нажатие: плитка уменьшается
RELEASE_MS = 320        # отпускание: плитка пружинит обратно (OutBounce не выходит за 100%, поэтому не обрезается)
SLIDE_MS = 150          # рамка выбора едет к соседней плитке
APPEAR_MS = 240         # появление одной плитки
CASCADE_STEP_MS = 28    # пауза между появлением соседних плиток
CASCADE_MAX_MS = 420    # весь каскад не длиннее: у большой сетки шаг сокращается
MOVE_MS = 240           # соседи плавно сдвигаются после добавления, удаления или переноса плитки
ADD_FROM = 0.6          # новая плитка вырастает с этого размера
ADD_DELAY_MS = 60       # и начинает расти чуть позже, когда сетка уже перестроилась
REMOVE_MS = 190         # удалённая плитка гаснет и уменьшается
REMOVE_TO = 0.8         # до какого размера
LIFT_SCALE = 1.07       # во сколько раз приподнятая (перетаскиваемая) плитка больше обычной
LIFT_MS = 130           # плитка поднимается
SHIFT_MS = 170          # остальные плитки расступаются при перетаскивании
DROP_MS = 190           # плитка садится на место после отпускания
BTN_ACTIVE_MS = 170     # кнопка панели становится «включённой»
PULSE_MS = 540          # кольцо-пульс у кнопки, когда режим включили
BAR_RISE_PX = 14        # командная строка при открытии поднимается снизу на столько px
BAR_RISE_MS = 210
BAR_HEIGHT_MS = 170     # высота панели плавно меняется, когда число подсказок другое
SHAKE_PX = 9            # размах покачивания строки при ошибке
SHAKE_MS = 360
STATUS_MS = 320         # итог фонового действия: цвет текста и значок меняются плавно

# Параметры анимаций, которые тема может поменять (блок "animations" в theme.json):
# ключ: (константа в этом модуле или None для общей скорости, по умолчанию, минимум, максимум)
THEME_PARAMS = {
    "speed":           (None, 1.0, 0.4, 2.5),            # во сколько раз быстрее двигается всё (2 = вдвое быстрее)
    "press_scale":     ("PRESS_SCALE", 0.93, 0.80, 1.0),    # до какого размера уменьшается нажатая плитка и кнопка
    "lift_scale":      ("LIFT_SCALE", 1.07, 1.0, 1.2),      # размер приподнятой плитки
    "add_from":        ("ADD_FROM", 0.6, 0.2, 1.0),         # с какого размера вырастает новая плитка
    "window_from":     ("WINDOW_FROM", 0.97, 0.85, 1.0),    # с какого размера вырастает окно
    "shake_px":        ("SHAKE_PX", 9, 0, 24),              # размах покачивания строки при ошибке
    "bar_rise_px":     ("BAR_RISE_PX", 14, 0, 40),          # на сколько поднимается командная строка
    "page_slide_px":   ("PAGE_SLIDE_PX", 14, 0, 40),        # на сколько поднимается новая страница настроек
    "cascade_step_ms": ("CASCADE_STEP_MS", 28, 0, 80),      # пауза между плитками каскада
}
_speed = 1.0
_theme_params = {}

_mode = "normal"
_off = set()  # отдельные эффекты, которые человек выключил в настройках (ключи вида fx_pulse)


def set_effect(key, on):
    """Включить или выключить отдельный эффект. Ключи собраны в settings_data («Анимации»)."""
    (_off.discard if on else _off.add)(key)
    if key == "fx_theme_anims":
        _apply_theme_params()


def valid_theme_params(raw):
    """Из блока "animations" темы берёт только известные числа в допустимых пределах."""
    out = {}
    if not isinstance(raw, dict):
        return out
    for key, (_const, default, lo, hi) in THEME_PARAMS.items():
        value = raw.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and lo <= value <= hi:
            out[key] = round(float(value), 3) if isinstance(default, float) else int(round(value))
    return out


def set_theme(params):
    """Анимации включённой темы (пустой словарь: стандартные)."""
    global _theme_params
    _theme_params = valid_theme_params(params)
    _apply_theme_params()


def _apply_theme_params():
    """Записывает значения темы в константы модуля (остальные модули читают их как anim.PRESS_SCALE и т.д.).
    Если человек выключил «Анимации из темы», действуют стандартные значения."""
    global _speed
    use = _theme_params if enabled("fx_theme_anims") else {}
    scope = globals()
    for key, (const, default, _lo, _hi) in THEME_PARAMS.items():
        value = use.get(key, default)
        if const is None:
            _speed = value
        else:
            scope[const] = value


def enabled(key):
    """True, если эффект key не выключен в настройках (общий режим анимаций проверяется отдельно, в duration())."""
    return key not in _off


def set_mode(mode):
    global _mode
    _mode = mode if mode in SCALE else "normal"


def mode():
    return _mode


def duration(ms):
    """Длительность с учётом режима, мс (0 — анимации выключены)."""
    return int(ms * SCALE[_mode] / _speed)


def cascade_delays(count):
    """Задержки появления плиток каскадом, мс: по очереди, но весь каскад укладывается в CASCADE_MAX_MS."""
    if count <= 0:
        return []
    step = min(duration(CASCADE_STEP_MS), duration(CASCADE_MAX_MS) / count)
    return [int(i * step) for i in range(count)]


def blend(a, b, t):
    """Цвет между a (t = 0) и b (t = 1)."""
    t = max(0.0, min(1.0, float(t)))
    return QColor.fromRgbF(a.redF() + (b.redF() - a.redF()) * t,
                           a.greenF() + (b.greenF() - a.greenF()) * t,
                           a.blueF() + (b.blueF() - a.blueF()) * t,
                           a.alphaF() + (b.alphaF() - a.alphaF()) * t)


def fade_in(window, ms=FADE_MS):
    """Окно проявляется из прозрачного. Зовётся при показе окна."""
    d = duration(ms)
    anim = getattr(window, "_fade_anim", None)
    if anim is not None:
        anim.stop()
    if d <= 0:
        window.setWindowOpacity(1.0)
        return
    if anim is None:
        anim = QPropertyAnimation(window, b"windowOpacity", window)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        window._fade_anim = anim
    anim.setDuration(d)
    anim.setStartValue(0.0)
    anim.setEndValue(1.0)
    window.setWindowOpacity(0.0)
    anim.start()


def fade_widget(widget, ms=PAGE_MS, start=0.0):
    """Виджет проявляется от прозрачности start до полной. Эффект прозрачности живёт только во время проявления:
    потом его снимаем, чтобы текст рисовался как обычно."""
    d = duration(ms)
    if d <= 0:
        return
    effect = QGraphicsOpacityEffect(widget)
    effect.setOpacity(start)
    widget.setGraphicsEffect(effect)  # прежний эффект, если был, удаляется вместе со своей анимацией
    a = QPropertyAnimation(effect, b"opacity", effect)
    a.setDuration(d)
    a.setStartValue(start)
    a.setEndValue(1.0)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)

    def remove():
        if isValid(widget) and isValid(effect) and widget.graphicsEffect() is effect:
            widget.setGraphicsEffect(None)

    a.finished.connect(lambda: QTimer.singleShot(0, remove))  # не удаляем эффект из его же сигнала
    a.start()


def scale_in(window, ms=WINDOW_SCALE_MS):
    """Окно растёт с 97% до 100% вокруг своего центра, пока проявляется (как в Windows 11).
    Только для окон с признаком SCALE_IN: у них лёгкая раскладка. Развёрнутые на весь экран окна не трогаем."""
    d = duration(ms)
    old = getattr(window, "_scale_anim", None)
    running = old is not None and old.state() == QAbstractAnimation.State.Running
    final = QRect(window._scale_final) if running else QRect(window.geometry())
    if running:
        old.stop()
    if d <= 0 or not enabled("fx_window_scale"):
        return
    if window.windowState() & (Qt.WindowState.WindowMaximized | Qt.WindowState.WindowFullScreen
                               | Qt.WindowState.WindowMinimized):
        return
    w, h = round(final.width() * WINDOW_FROM), round(final.height() * WINDOW_FROM)
    start = QRect(final.x() + (final.width() - w) // 2, final.y() + (final.height() - h) // 2, w, h)
    if old is None:
        old = QVariantAnimation(window)
        old.setEasingCurve(QEasingCurve.Type.OutCubic)
        old.valueChanged.connect(lambda rect: window.setGeometry(rect))
        window._scale_anim = old
    window._scale_final = final
    old.setDuration(d)
    old.setStartValue(start)
    old.setEndValue(final)
    window.setGeometry(start)
    old.start()


def _finish_scale(window):
    """Окно прячут посреди роста: возвращаем ему настоящий размер, чтобы в следующий раз оно не стало меньше."""
    a = getattr(window, "_scale_anim", None)
    if a is not None and a.state() == QAbstractAnimation.State.Running:
        a.stop()
        window.setGeometry(window._scale_final)


class _Veil(QWidget):
    """Снимок окна со старой темой поверх окна; растворяется, открывая новую."""

    def __init__(self, window, pixmap):
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.pixmap = pixmap
        self.opacity = 1.0
        self.setGeometry(window.rect())

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setOpacity(self.opacity)
        p.drawPixmap(self.rect(), self.pixmap)


def veil_windows():
    """Перед сменой темы: делаем снимок каждого открытого окна и накрываем его им.
    Вернёт список снимков, который потом передаётся в fade_veils()."""
    veils = []
    if duration(THEME_MS) <= 0 or not enabled("fx_theme_fade"):
        return veils
    for window in QApplication.topLevelWidgets():
        try:
            if (not window.isVisible() or not window.isWindow() or window.size().isEmpty()
                    or window.testAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)):
                continue  # полупрозрачные окна (командная строка) снимком не накроешь
            veil = _Veil(window, window.grab())
            veil.show()
            veil.raise_()
            veils.append(veil)
        except RuntimeError:
            pass
    return veils


def fade_veils(veils, ms=THEME_MS):
    """После смены темы (или обоев): снимки плавно исчезают и удаляются. ms: сколько длится растворение."""
    if not veils:
        return
    a = QVariantAnimation(QApplication.instance())
    a.setDuration(max(1, duration(ms)))
    a.setStartValue(1.0)
    a.setEndValue(0.0)
    a.setEasingCurve(QEasingCurve.Type.OutCubic)

    def step(value):
        for veil in veils:
            if isValid(veil):
                veil.opacity = float(value)
                veil.update()

    def finish():
        for veil in veils:
            if isValid(veil):
                veil.hide()
                veil.deleteLater()
        a.deleteLater()

    a.valueChanged.connect(step)
    a.finished.connect(finish)
    QTimer.singleShot(0, a.start)  # даём окнам один проход, чтобы перерисоваться в новых цветах


class _SmoothWheel(QObject):
    """Колесо мыши прокручивает плавно: каждый щелчок сдвигает цель, а полоса доезжает к ней с торможением.
    Сенсорная панель и Ctrl+колесо не трогаются."""

    def __init__(self, area):
        super().__init__(area)
        self.bar = area.verticalScrollBar()
        self.target = 0.0
        self.a = QVariantAnimation(self)
        self.a.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.a.valueChanged.connect(lambda v: self.bar.setValue(round(float(v))))
        self.bar.actionTriggered.connect(lambda _action: self.a.stop())  # стрелки, страницы и ползунок: без нашей цели

    def eventFilter(self, obj, event):
        if (event.type() != QEvent.Type.Wheel or not enabled("fx_smooth_scroll") or duration(SCROLL_MS) <= 0
                or event.modifiers() & Qt.KeyboardModifier.ControlModifier or not event.pixelDelta().isNull()):
            return False
        delta = event.angleDelta().y()
        bar = self.bar
        if delta == 0 or bar.maximum() <= bar.minimum():
            return False
        running = self.a.state() == QAbstractAnimation.State.Running
        base = self.target if running else float(bar.value())
        self.target = min(float(bar.maximum()), max(float(bar.minimum()), base - delta / 120 * SCROLL_NOTCH_PX))
        self.a.stop()
        self.a.setDuration(duration(SCROLL_MS))
        self.a.setStartValue(float(bar.value()))
        self.a.setEndValue(self.target)
        self.a.start()
        event.accept()
        return True


def smooth_scroll(area):
    """Включает плавную прокрутку колесом у QScrollArea или списка (включается и выключается в настройках)."""
    if isinstance(area, QAbstractItemView):  # список: прокрутка по пикселям, иначе доезжать было бы не до чего
        area.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        area.verticalScrollBar().setSingleStep(20)
    area.viewport().installEventFilter(_SmoothWheel(area))


class _FadeFilter(QObject):
    """Ловит показ окон с признаком FADE_IN и запускает появление (с признаком SCALE_IN ещё и рост)."""

    def eventFilter(self, obj, event):
        kind = event.type()
        if kind == QEvent.Type.Show and getattr(obj, "FADE_IN", False):
            try:
                if obj.isWindow():
                    fade_in(obj)
                    if getattr(obj, "SCALE_IN", False):
                        scale_in(obj)
            except RuntimeError:
                pass  # окно уже уничтожается
        elif kind == QEvent.Type.Hide and getattr(obj, "SCALE_IN", False):
            try:
                _finish_scale(obj)
            except RuntimeError:
                pass
        return False


_filter = None


def install(app):
    """Включить плавное появление окон для всего приложения (один раз при запуске)."""
    global _filter
    if _filter is None:
        _filter = _FadeFilter(app)
        app.installEventFilter(_filter)
