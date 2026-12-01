"""Редактор тем (PySide6): отдельное окно со своим оформлением (не зависит от редактируемой темы, поэтому его
всегда видно). Слева живой предпросмотр светлой и тёмной темы (по элементу можно щёлкнуть, и справа найдётся
нужный параметр), справа вкладки «Цвета», «Формы и шрифты», «Плитки и текстуры», параметры сгруппированы в
сворачиваемые блоки, есть поиск. Отмена и возврат правок, сохранение в theme.json, сохранение копией и сброс.

Правки лежат в self.data (то же, что в theme.json) и сразу рисуются в предпросмотре. В самом лаунчере тема
меняется после «Сохранить»."""
import copy
import json
import os
import re
import shutil

from PySide6.QtCore import QEasingCurve, QTimer, QVariantAnimation, Qt
from PySide6.QtGui import QColor, QFontDatabase, QIcon, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QComboBox, QFileDialog, QFrame, QGridLayout, QHBoxLayout,
                               QInputDialog, QLabel, QLineEdit, QPushButton, QScrollArea, QSizePolicy, QSlider,
                               QSpinBox, QSplitter, QVBoxLayout, QWidget)

import anim
import backdrop
import dialogs
import surface
import theme
import theme_meta
import textures
import theme_tools
from i18n import tr
from theme_preview import ThemePreview, scene_of
from ui_kit import open_folder

FLASH_MS = 2500        # столько времени подсвечивается параметр, найденный щелчком по предпросмотру
MAX_UNDO = 100
TEX_KINDS = (("normal", "Обычная кнопка", "Картинка вместо заливки кнопок справа"),
             ("hover", "Под курсором", "Если не задана, берётся обычная, чуть светлее"),
             ("active", "Включённая", "Если не задана, берётся обычная, подкрашенная цветом «Включённая кнопка»"))
TEX_MODES = (("light", "Светлая"), ("dark", "Тёмная"))
TABS = (("colors", "Цвета"), ("shape", "Формы и шрифты"), ("tiles", "Плитки и текстуры"),
        ("backdrop", "Обои и стекло"), ("anim", "Анимации"))
ROTATE_NAMES = (("off", "Одни обои"), ("random", "Случайные"), ("daytime", "По времени суток"))
# Готовые наборы стекла: плотность, размытие, зерно и кромка одним нажатием (остальное в стекле не трогается)
GLASS_PRESETS = (("frosted", "Матовое", "Плотное размытие и заметное зерно, как матовое стекло",
                  {"opacity": 65, "blur": 70, "grain": 40, "edge": 40}),
                 ("clear", "Прозрачное", "Лёгкая дымка: обои хорошо видны сквозь стекло, зерна нет",
                  {"opacity": 25, "blur": 40, "grain": 0, "edge": 60}),
                 ("solid", "Плотное", "Почти сплошная панель с чуть заметным стеклом",
                  {"opacity": 88, "blur": 55, "grain": 15, "edge": 25}))
ROTATE_WHEN_NAMES = (("hide", "При закрытии окна"), ("show", "При открытии окна"), ("launch", "При запуске"))
FIT_NAMES = (("cover", "Заполнить"), ("contain", "Вписать"), ("stretch", "Растянуть"), ("tile", "Плиткой"), ("center", "По центру"))
WALL_THUMB = (96, 60)   # образец обоев в строке
PREVIEW_MS = 70         # не чаще раза в столько мс обновляется предпросмотр, пока тянут ползунок
PREVIEW_SIDE = 1700     # обои для предпросмотра уменьшаются до этого: так быстрее, а предпросмотр небольшой
_pixmaps = {}

# Оформление самого редактора: фиксированное, тёмное, не зависит от редактируемой темы.
EDITOR_QSS = """
ThemeEditor, QDialog { background: #14161a; }
QWidget { color: #e8eaf0; font-size: 13px; }
QLabel { background: transparent; }
QToolTip { background: #2f333c; color: #e8eaf0; border: 1px solid #4a5060; padding: 4px; }
#card { background: #1d2026; border: 1px solid #262a32; border-radius: 12px; }
#zone { background: #262a33; border: none; border-radius: 10px; }
#host { background: transparent; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: #4a5060; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: #636b7e; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QPushButton { background: #2f3441; border: 1px solid #434958; border-radius: 6px; padding: 6px 12px; color: #e8eaf0; }
QPushButton:hover { background: #3c4352; border-color: #5a6275; }
QPushButton:pressed { background: #2a2e39; }
QPushButton:disabled { background: #25282f; border-color: #30343e; color: #666d7c; }
QPushButton[kind="primary"] { background: #3d7bff; border-color: #3d7bff; color: #ffffff; font-weight: bold; }
QPushButton[kind="primary"]:hover { background: #5a8fff; border-color: #5a8fff; }
QPushButton[kind="primary"]:disabled { background: #2b3550; border-color: #2b3550; color: #7f8aa6; }
QPushButton[kind="ghost"] { background: transparent; }
QPushButton[kind="ghost"]:hover { background: #2c303b; }
QPushButton[kind="small"] { padding: 3px 10px; font-size: 12px; }
QPushButton[kind="tab"] { background: transparent; border: none; border-radius: 6px; padding: 7px 14px; color: #aab1c0; }
QPushButton[kind="tab"]:hover { background: #2c303b; color: #ffffff; }
QPushButton[kind="tab"]:checked { background: #3d7bff; color: #ffffff; font-weight: bold; }
QPushButton[kind="swatch"] { border: 2px solid #555b6b; border-radius: 6px; padding: 0; font-size: 12px; font-weight: bold; }
QPushButton[kind="swatch"]:hover { border-color: #ffffff; }
QPushButton#zhead { text-align: left; background: transparent; border: none; padding: 10px 12px; font-size: 14px; font-weight: bold; }
QPushButton#zhead { border-radius: 10px; }
QPushButton#zhead:hover { background: #2d323d; }
QLineEdit, QSpinBox, QComboBox { background: #14161a; border: 1px solid #3a4050; border-radius: 6px; padding: 5px 8px; selection-background-color: #3d7bff; }
QLineEdit:focus, QSpinBox:focus, QComboBox:focus { border-color: #5a8fff; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: #1d2026; border: 1px solid #434958; selection-background-color: #3d7bff; outline: 0; }
QCheckBox { spacing: 8px; background: transparent; }
QCheckBox::indicator { width: 18px; height: 18px; border-radius: 4px; border: 1px solid #5a6275; background: #14161a; }
QCheckBox::indicator:checked { background: #3d7bff; border-color: #3d7bff; }
QSlider::groove:horizontal { height: 4px; background: #3a4050; border-radius: 2px; }
QSlider::sub-page:horizontal { background: #3d7bff; border-radius: 2px; }
QSlider::handle:horizontal { background: #ffffff; width: 14px; margin: -6px 0; border-radius: 7px; }
QSplitter::handle { background: transparent; }
#trow { background: transparent; border: none; border-left: 3px solid transparent; border-bottom: 1px solid #2f343f; border-radius: 0; }
#trow[modified="true"] { border-left: 3px solid #3d7bff; }
#trow[flash="true"] { background: #3a2140; border: 2px solid #ff2d95; border-radius: 6px; }
QPushButton[kind="reset"] { padding: 3px 10px; font-size: 12px; background: #2b3a5c; border: 1px solid #3d7bff; color: #cfe0ff; }
QPushButton[kind="reset"]:hover { background: #35497a; }
QPushButton[kind="reset"]:disabled { background: transparent; border: 1px solid transparent; color: #4a505e; }
QPushButton[kind="calm"] { background: transparent; border: 1px solid #343a46; color: #9aa1b0; }
QPushButton[kind="calm"]:hover { background: #262a33; color: #e8eaf0; }
#readbar { background: #262a33; border-radius: 10px; }
#readbar QLabel { font-size: 12px; }
#readbar QLabel[state="ok"] { color: #3ecf8e; }
#readbar QLabel[state="warn"] { color: #f5a524; }
#readbar QLabel[state="bad"] { color: #ff6b6b; }
#rtitle { font-weight: bold; font-size: 13px; }
#rhint { color: #8e96a6; font-size: 11px; }
#rextra { font-size: 11px; color: #8e96a6; }
#rextra[state="ok"] { color: #3ecf8e; }
#rextra[state="warn"] { color: #f5a524; }
#status { font-size: 12px; color: #8e96a6; }
#status[state="ok"] { color: #3ecf8e; }
#status[state="warn"] { color: #f5a524; }
#dim { color: #8e96a6; font-size: 11px; }
#mode { color: #aab1c0; font-size: 11px; font-weight: bold; }
#heading { font-size: 14px; font-weight: bold; }
QMenu { background: #1d2026; border: 1px solid #343944; padding: 6px; }
QMenu::item { padding: 8px 22px; border-radius: 6px; }
QMenu::item:selected { background: #3d7bff; color: #ffffff; }
#dirty { color: #f5a524; font-size: 12px; }
"""


def pixmap_of(path):
    """Картинка с диска (с запоминанием, пока файл не изменился)."""
    try:
        key = (path, os.path.getmtime(path))
    except OSError:
        return None
    if key not in _pixmaps:
        _pixmaps[key] = QPixmap(path)
    pix = _pixmaps[key]
    return None if pix.isNull() else pix


def same_file(a, b):
    return bool(a) and bool(b) and os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))


def load_textures(folder):
    """Текстуры кнопок темы: {"normal_light": путь или "", ...}. Один файл texture_button.png служит для обеих тем."""
    base_dir = os.path.join(theme.THEMES_DIR, folder)
    out = {}
    for kind, base in textures.BASES.items():
        for mode, _name in TEX_MODES:
            out[f"{kind}_{mode}"] = theme._find(base_dir, f"{base}_{mode}") or theme._find(base_dir, base) or ""
    return out


def load_wallpapers(folder):
    """Обои темы: {"light": путь или "", "dark": путь или ""}. Один файл wallpaper.* служит для обеих тем."""
    base_dir = os.path.join(theme.THEMES_DIR, folder)
    return {mode: backdrop.find_wallpaper(base_dir, mode) for mode, _name in TEX_MODES}


def clean_folder(title):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title or "").strip(" .")[:40]


def set_prop(widget, name, value):
    """Свойство для оформления (QSS видит его после повторного применения стиля)."""
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def make_button(text, callback=None, kind=None, width=None, tip=None):
    btn = QPushButton(text)
    btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    if kind:
        btn.setProperty("kind", kind)
    if width:
        btn.setFixedWidth(width)
    if tip:
        btn.setToolTip(tip)
    if callback is not None:
        btn.clicked.connect(lambda _=False: callback())
    return btn


def text_label(text, name, wrap=True):
    lab = QLabel(text)
    lab.setObjectName(name)
    lab.setWordWrap(wrap)
    lab.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
    return lab


def paint_swatch(btn, color):
    """Кнопка-образец цвета: сам цвет и его HEX-код (подпись чёрная или белая, смотря что читается на этом цвете)."""
    dark_text = theme.contrast(color, "#111111") >= theme.contrast(color, "#ffffff")
    btn.setStyleSheet(f"QPushButton {{ background-color: {color}; color: {'#111111' if dark_text else '#ffffff'}; }}")
    btn.setText(color.upper())
    btn.setToolTip(tr("Нажми, чтобы выбрать цвет"))


# ---------------------------------------------------------------------------
# Строки параметров
# ---------------------------------------------------------------------------

class Row(QFrame):
    """Общая основа: слева название и пояснение, справа управление (его добавляют наследники в self.lay)."""

    def __init__(self, editor, key, title, hint):
        super().__init__()
        self.editor, self.key, self.title, self.hint = editor, key, title, hint
        self.setObjectName("trow")
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(10, 16, 6, 16)
        self.lay.setSpacing(18)
        text = QVBoxLayout()
        text.setSpacing(4)
        text.addWidget(text_label(title, "rtitle"))
        if hint:
            text.addWidget(text_label(hint, "rhint"))
        self.extra = text_label("", "rextra")
        self.extra.hide()
        text.addWidget(self.extra)
        text.addStretch(1)
        self.lay.addLayout(text, 1)

    def update_mark(self):
        """Тонкая цветная полоска слева у изменённого параметра (стиль меняем только когда состояние сменилось)."""
        mod = bool(self.is_modified())
        if mod != getattr(self, "_mod", None):
            self._mod = mod
            set_prop(self, "modified", "true" if mod else "false")

    def set_extra(self, text, state=""):
        self.extra.setText(text)
        self.extra.setVisible(bool(text))
        set_prop(self.extra, "state", state)

    def matches(self, query):
        return query in f"{self.key} {self.title} {self.hint}".lower()

    def is_modified(self):
        return False

    def refresh(self):
        pass

    def enterEvent(self, event):
        self.editor.show_keys([self.key], self.title)      # наведённый параметр обводится в предпросмотре: видно, что именно он меняет
        super().enterEvent(event)

    def leaveEvent(self, event):
        self.editor.show_keys([])
        super().leaveEvent(event)

    def flash(self, on):
        set_prop(self, "flash", "true" if on else "false")


class ColorRow(Row):
    def __init__(self, editor, key, title, hint):
        super().__init__(editor, key, title, hint)
        col = QVBoxLayout()
        col.setSpacing(6)
        self.swatches = []
        for index, (icon, name) in enumerate((("☀", tr("Светлая тема")), ("☾", tr("Тёмная тема")))):
            line = QHBoxLayout()
            line.setSpacing(6)
            mark = QLabel(icon)
            mark.setToolTip(name)
            mark.setFixedWidth(18)
            btn = make_button("", lambda i=index: editor.pick_color(self.key, i), "swatch")
            btn.setFixedSize(92, 28)
            line.addWidget(mark)
            line.addWidget(btn)
            col.addLayout(line)
            self.swatches.append(btn)
        self.lay.addLayout(col)
        self.reset_btn = make_button(tr("Сброс"), lambda: editor.reset_color(self.key), "reset",
                                     tip=tr("Вернуть стандартный цвет"))
        self.lay.addWidget(self.reset_btn)
        self.refresh()

    def values(self):
        return self.editor.data["colors"][self.key]

    def is_modified(self):
        return [v.lower() for v in self.values()] != [v.lower() for v in theme.COLORS[self.key]]

    def refresh(self):
        for btn, value in zip(self.swatches, self.values()):
            paint_swatch(btn, value)
        self.reset_btn.setEnabled(self.is_modified())
        if self.key in theme.TEXT_ON:
            parts, ok = [], True
            for mode, icon in (("light", "☀"), ("dark", "☾")):
                ratio = self.editor.contrast_of(self.key, mode)
                good = ratio >= theme.WARN_OVERRIDE.get(self.key, theme.WARN_BELOW)
                ok = ok and good
                parts.append(f"{icon} {ratio:.1f} {'✓' if good else '⚠'}")
            self.set_extra(tr("Читаемость: ") + "    ".join(parts), "ok" if ok else "warn")
            self.extra.setToolTip(tr("Контраст текста с фоном, на котором он стоит (от 1 до 21). Читаемо от 4.5."))
        else:
            self.set_extra("")


class ShapeRow(Row):
    def __init__(self, editor, key, title, hint):
        super().__init__(editor, key, title, hint)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 40)
        self.slider.setFixedWidth(150)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.value_label = QLabel("")
        self.value_label.setFixedWidth(30)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.reset_btn = make_button(tr("Сброс"), lambda: editor.set_shape(key, theme.SHAPES[key], push=True), "reset",
                                     tip=tr("Вернуть стандартное значение"))
        self.lay.addWidget(self.slider)
        self.lay.addWidget(self.value_label)
        self.lay.addWidget(self.reset_btn)
        self.slider.sliderPressed.connect(editor.push_undo)           # одна отмена на всё движение ползунка
        self.slider.valueChanged.connect(lambda v: self.on_slider(v))
        self.refresh()

    def on_slider(self, value):
        if value != self.editor.data["shapes"].get(self.key):
            if not self.slider.isSliderDown():   # щелчок по дорожке или стрелки: это отдельная правка
                self.editor.push_undo()
            self.editor.set_shape(self.key, value, push=False)

    def is_modified(self):
        return self.editor.data["shapes"].get(self.key) != theme.SHAPES[self.key]

    def refresh(self):
        value = self.editor.data["shapes"].get(self.key, theme.SHAPES[self.key])
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.value_label.setText(str(value))
        self.reset_btn.setEnabled(self.is_modified())


class FontRow(Row):
    def __init__(self, editor, key, title, hint):
        super().__init__(editor, key, title, hint)
        self.combo = QComboBox()
        self.combo.setFixedWidth(230)
        self.combo.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.combo.addItem(tr("(по умолчанию)"), None)
        for family in QFontDatabase.families():
            self.combo.addItem(family, family)
        self.combo.currentIndexChanged.connect(self.on_change)
        self.lay.addWidget(self.combo)
        self.refresh()

    def on_change(self, index):
        value = self.combo.itemData(index)
        if value != self.editor.data["fonts"].get(self.key):
            self.editor.set_font(self.key, value)

    def is_modified(self):
        return self.key in self.editor.data["fonts"]

    def refresh(self):
        value = self.editor.data["fonts"].get(self.key)
        self.combo.blockSignals(True)
        index = self.combo.findData(value) if value else 0
        self.combo.setCurrentIndex(max(0, index))
        self.combo.blockSignals(False)


class SizeRow(Row):
    def __init__(self, editor, key, title, hint):
        super().__init__(editor, key, title, hint)
        self.spin = QSpinBox()
        self.spin.setRange(7, 24)
        self.spin.setSpecialValueText(tr("по умолчанию"))
        self.spin.setSuffix(" px")
        self.spin.setFixedWidth(140)
        self.spin.valueChanged.connect(self.on_change)
        self.lay.addWidget(self.spin)
        self.refresh()

    def on_change(self, value):
        new = None if value == 7 else value
        if new != self.editor.data["fonts"].get("size"):
            self.editor.set_font("size", new)

    def is_modified(self):
        return "size" in self.editor.data["fonts"]

    def refresh(self):
        self.spin.blockSignals(True)
        self.spin.setValue(self.editor.data["fonts"].get("size", 7))
        self.spin.blockSignals(False)


class TilesRow(Row):
    """Палитра цветов плиток: образцы сеткой по 6 в ряд, под ними «Добавить цвет» и «Убрать последний»."""
    COLUMNS = 6

    def __init__(self, editor):
        super().__init__(editor, "tiles_palette", tr("Цвета плиток"),
                         tr("Новые плитки красятся по очереди этими цветами (до 24)"))
        right = QVBoxLayout()
        right.setSpacing(8)
        self.grid = QGridLayout()
        self.grid.setSpacing(6)
        right.addLayout(self.grid)
        buttons = QHBoxLayout()
        self.plus = make_button(tr("＋ Цвет"), editor.palette_add, "small", tip=tr("Добавить цвет в конец палитры"))
        self.minus = make_button(tr("− Убрать"), editor.palette_remove, "small", tip=tr("Убрать последний цвет"))
        buttons.addWidget(self.plus)
        buttons.addWidget(self.minus)
        buttons.addStretch(1)
        right.addLayout(buttons)
        self.lay.addLayout(right)
        self.refresh()

    def is_modified(self):
        return [c.lower() for c in self.editor.data["tiles"]] != [c.lower() for c in theme.TILE_COLORS]

    def refresh(self):
        while self.grid.count():
            item = self.grid.takeAt(0)
            if item.widget() is not None:
                item.widget().deleteLater()
        palette = self.editor.data["tiles"]
        for i, color in enumerate(palette):
            btn = QPushButton()
            btn.setProperty("kind", "swatch")
            btn.setFixedSize(30, 30)
            btn.setStyleSheet(f"QPushButton {{ background-color: {color}; }}")
            btn.setToolTip(tr("Цвет {n}: {color}. Нажми, чтобы изменить", n=i + 1, color=color.upper()))
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.clicked.connect(lambda _=False, index=i: self.editor.pick_tile_color(index))
            self.grid.addWidget(btn, i // self.COLUMNS, i % self.COLUMNS)
        self.minus.setEnabled(len(palette) > 1)
        self.plus.setEnabled(len(palette) < 24)


class TextureRow(Row):
    """Одно состояние кнопки: два образца (светлая и тёмная тема) с «Убрать» и кнопка «для обеих тем»."""

    def __init__(self, editor, kind, title, hint):
        super().__init__(editor, "texture_" + kind, title, tr(hint))
        self.kind = kind
        self.thumbs, self.clears = {}, {}
        right = QVBoxLayout()
        right.setSpacing(6)
        thumbs = QHBoxLayout()
        thumbs.setSpacing(10)
        for mode, caption in TEX_MODES:
            col = QVBoxLayout()
            col.setSpacing(3)
            thumb = QPushButton()
            thumb.setFixedSize(64, 64)
            thumb.setIconSize(thumb.size() - thumb.size() / 4)
            thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            thumb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            thumb.clicked.connect(lambda _=False, m=mode: editor.pick_texture(kind, m))
            small = QLabel(tr(caption))
            small.setObjectName("dim")
            small.setAlignment(Qt.AlignmentFlag.AlignCenter)
            clear = make_button(tr("Убрать"), lambda m=mode: editor.set_texture(kind, m, ""), "small", tip=tr("Убрать текстуру"))
            clear.setFixedWidth(64)
            col.addWidget(thumb)
            col.addWidget(small)
            col.addWidget(clear)
            thumbs.addLayout(col)
            self.thumbs[mode], self.clears[mode] = thumb, clear
        right.addLayout(thumbs)
        right.addWidget(make_button(tr("Одна картинка для обеих тем"), lambda: editor.copy_texture(kind), "small",
                                    tip=tr("Взять одну картинку для обеих тем")))
        self.lay.addLayout(right)
        self.refresh()

    def path(self, mode):
        return self.editor.data["textures"].get(f"{self.kind}_{mode}", "")

    def is_modified(self):
        return any(not same_file(self.path(m), self.editor.saved["textures"].get(f"{self.kind}_{m}", ""))
                   and (self.path(m) or self.editor.saved["textures"].get(f"{self.kind}_{m}", ""))
                   for m, _n in TEX_MODES)

    def refresh(self):
        for mode, _n in TEX_MODES:
            path = self.path(mode)
            pix = pixmap_of(path) if path else None
            self.thumbs[mode].setIcon(QIcon(pix) if pix is not None else QIcon())
            self.thumbs[mode].setText("" if pix is not None else tr("нет"))
            self.thumbs[mode].setToolTip(path or tr("Нажми, чтобы выбрать картинку (png или webp)"))
            self.clears[mode].setEnabled(bool(path))


class AnimRow(Row):
    """Один параметр анимации темы: ползунок от минимума до максимума и текущее значение."""

    def __init__(self, editor, key, title, hint, fmt):
        super().__init__(editor, key, title, hint)
        _const, self.default, self.lo, self.hi = anim.THEME_PARAMS[key]
        self.is_float = isinstance(self.default, float)
        self.fmt = fmt
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setFixedWidth(160)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.value_label = QLabel("")
        self.value_label.setFixedWidth(64)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.reset_btn = make_button(tr("Сброс"), lambda: editor.set_anim(key, None, push=True), "reset",
                                     tip=tr("Вернуть стандартное значение"))
        self.lay.addWidget(self.slider)
        self.lay.addWidget(self.value_label)
        self.lay.addWidget(self.reset_btn)
        self.slider.sliderPressed.connect(editor.push_undo)
        self.slider.valueChanged.connect(self.on_slider)
        self.refresh()

    def to_value(self, pos):
        value = self.lo + (self.hi - self.lo) * pos / 100
        return round(value, 2) if self.is_float else int(round(value))

    def to_pos(self, value):
        return int(round((value - self.lo) / (self.hi - self.lo) * 100))

    def current(self):
        return self.editor.data["animations"].get(self.key, self.default)

    def on_slider(self, pos):
        value = self.to_value(pos)
        if value != self.current():
            if not self.slider.isSliderDown():
                self.editor.push_undo()
            self.editor.set_anim(self.key, value)

    def is_modified(self):
        return self.key in self.editor.data["animations"]

    def refresh(self):
        value = self.current()
        self.slider.blockSignals(True)
        self.slider.setValue(self.to_pos(value))
        self.slider.blockSignals(False)
        self.value_label.setText(self.fmt.format(value))
        self.reset_btn.setEnabled(self.is_modified())


SURFACE_NAMES = (("flat", "Плоский"), ("raised", "Выпуклый"), ("inset", "Вдавленный"), ("bevel", "Объёмный (3D)"))


class SurfaceRow(Row):
    """Стиль кнопок и плиток: четыре кнопки-образца (плоский, выпуклый, вдавленный, объёмный)."""

    def __init__(self, editor):
        super().__init__(editor, "surface_style", tr("Вид кнопок и плиток"),
                         tr("Плоский, выпуклый, вдавленный или объёмный: так выглядят кнопки, плитки и кнопки справа"))
        grid = QGridLayout()
        grid.setSpacing(6)
        self.buttons = {}
        for i, (kind, name) in enumerate(SURFACE_NAMES):
            btn = make_button(tr(name), lambda k=kind: editor.set_surface(k), "tab")
            btn.setCheckable(True)
            btn.setFixedWidth(130)
            grid.addWidget(btn, i // 2, i % 2)
            self.buttons[kind] = btn
        self.lay.addLayout(grid)
        self.refresh()

    def is_modified(self):
        return self.editor.data["style"]["surface"] != surface.DEFAULT_STYLE

    def refresh(self):
        for kind, btn in self.buttons.items():
            btn.setChecked(kind == self.editor.data["style"]["surface"])


class DepthRow(Row):
    """Сила эффекта стиля (для плоского не нужна)."""

    def __init__(self, editor):
        super().__init__(editor, "surface_depth", tr("Сила эффекта"), tr("Насколько заметны блик, тень и кромки (для плоского не нужна)"))
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 100)
        self.slider.setFixedWidth(160)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.value_label = QLabel("")
        self.value_label.setFixedWidth(48)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.reset_btn = make_button(tr("Сброс"), lambda: editor.set_depth(surface.DEFAULT_DEPTH, push=True), "reset",
                                     tip=tr("Вернуть стандартное значение"))
        self.lay.addWidget(self.slider)
        self.lay.addWidget(self.value_label)
        self.lay.addWidget(self.reset_btn)
        self.slider.sliderPressed.connect(editor.push_undo)
        self.slider.valueChanged.connect(self.on_slider)
        self.refresh()

    def on_slider(self, value):
        if value != self.editor.data["style"]["depth"]:
            if not self.slider.isSliderDown():
                self.editor.push_undo()
            self.editor.set_depth(value)

    def is_modified(self):
        return self.editor.data["style"]["depth"] != surface.DEFAULT_DEPTH

    def refresh(self):
        value = self.editor.data["style"]["depth"]
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.slider.setEnabled(self.editor.data["style"]["surface"] != "flat")
        self.value_label.setText(f"{value}%")
        self.reset_btn.setEnabled(self.is_modified())


class WallpaperRow(Row):
    """Обои темы: два образца (светлая и тёмная тема) с «Убрать» и кнопка «одна картинка для обеих тем»."""

    def __init__(self, editor):
        super().__init__(editor, "wallpaper", tr("Обои"),
                         tr("Своя картинка вместо цвета окна: ложится под плитки и под стеклянную панель. "
                            "png, webp или jpg; для светлой и тёмной темы можно разные"))
        self.thumbs, self.clears = {}, {}
        right = QVBoxLayout()
        right.setSpacing(6)
        thumbs = QHBoxLayout()
        thumbs.setSpacing(10)
        for mode, caption in TEX_MODES:
            col = QVBoxLayout()
            col.setSpacing(3)
            thumb = QPushButton()
            thumb.setFixedSize(*WALL_THUMB)
            thumb.setIconSize(thumb.size() - thumb.size() / 8)
            thumb.setCursor(Qt.CursorShape.PointingHandCursor)
            thumb.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            thumb.clicked.connect(lambda _=False, m=mode: editor.pick_wallpaper(m))
            small = QLabel(tr(caption))
            small.setObjectName("dim")
            small.setAlignment(Qt.AlignmentFlag.AlignCenter)
            clear = make_button(tr("Убрать"), lambda m=mode: editor.set_wallpaper(m, ""), "small", tip=tr("Убрать обои"))
            clear.setFixedWidth(WALL_THUMB[0])
            col.addWidget(thumb)
            col.addWidget(small)
            col.addWidget(clear)
            thumbs.addLayout(col)
            self.thumbs[mode], self.clears[mode] = thumb, clear
        right.addLayout(thumbs)
        right.addWidget(make_button(tr("Одна картинка для обеих тем"), editor.copy_wallpaper, "small",
                                    tip=tr("Взять одну картинку для обеих тем")))
        self.lay.addLayout(right)
        self.refresh()

    def is_modified(self):
        saved = self.editor.saved["wallpapers"]
        return any(not same_file(self.editor.data["wallpapers"][m], saved[m]) and (self.editor.data["wallpapers"][m] or saved[m])
                   for m, _n in TEX_MODES)

    def refresh(self):
        for mode, _n in TEX_MODES:
            path = self.editor.data["wallpapers"].get(mode, "")
            pix = pixmap_of(path) if path else None
            self.thumbs[mode].setIcon(QIcon(pix) if pix is not None else QIcon())
            self.thumbs[mode].setText("" if pix is not None else tr("нет"))
            self.thumbs[mode].setToolTip(path or tr("Нажми, чтобы выбрать картинку (png, webp или jpg)"))
            self.clears[mode].setEnabled(bool(path))


class FitRow(Row):
    """Как обои ложатся на окно: пять кнопок-образцов."""

    def __init__(self, editor):
        super().__init__(editor, "wp_fit", tr("Как лягут обои"),
                         tr("Заполнить окно с обрезкой, вписать целиком, растянуть, плиткой или по центру"))
        grid = QGridLayout()
        grid.setSpacing(6)
        self.buttons = {}
        for i, (kind, name) in enumerate(FIT_NAMES):
            btn = make_button(tr(name), lambda k=kind: editor.set_block("background", "fit", k, push=True), "tab")
            btn.setCheckable(True)
            btn.setFixedWidth(110)
            grid.addWidget(btn, i // 2, i % 2)
            self.buttons[kind] = btn
        self.lay.addLayout(grid)
        self.refresh()

    def is_modified(self):
        return self.editor.data["background"]["fit"] != backdrop.BG_DEFAULTS["fit"]

    def refresh(self):
        for kind, btn in self.buttons.items():
            btn.setChecked(kind == self.editor.data["background"]["fit"])


class RotateRow(Row):
    """Смена обоев из подпапки wallpapers темы: нет, случайная или по времени суток. Для случайной выбирается ещё момент
    смены: при закрытии окна, при открытии или только при запуске лаунчера."""

    def __init__(self, editor):
        super().__init__(editor, "wp_rotate", tr("Смена обоев"),
                         tr("Положи несколько картинок в подпапку wallpapers папки темы (она создаётся сама). Случайные: другая картинка "
                            "каждый раз, когда окно закрыли или открыли, либо одна на запуск. По времени суток: сутки поровну делятся "
                            "между картинками по алфавиту, и смена идёт плавно. Если картинок нет, остаются обычные обои"))
        col = QVBoxLayout()
        col.setSpacing(6)
        self.buttons, self.when_buttons = {}, {}
        row = QHBoxLayout()
        row.setSpacing(6)
        for kind, name in ROTATE_NAMES:
            btn = make_button(tr(name), lambda k=kind: self.set_rotate(k), "tab")
            btn.setCheckable(True)
            row.addWidget(btn)
            self.buttons[kind] = btn
        col.addLayout(row)
        self.when_label = text_label(tr("Когда менять случайную картинку"), "dim")
        col.addWidget(self.when_label)
        when_row = QHBoxLayout()
        when_row.setSpacing(6)
        for kind, name in ROTATE_WHEN_NAMES:
            btn = make_button(tr(name), lambda k=kind: editor.set_block("background", "rotate_when", k, push=True), "tab")
            btn.setCheckable(True)
            when_row.addWidget(btn)
            self.when_buttons[kind] = btn
        col.addLayout(when_row)
        col.addWidget(make_button(tr("Открыть папку wallpapers"), self.open_pool, "small",
                                  tip=tr("Папка с картинками для смены; создаётся, если её ещё нет")), 0, Qt.AlignmentFlag.AlignLeft)
        self.lay.addLayout(col)
        self.refresh()

    def set_rotate(self, kind):
        if kind != "off":
            backdrop.ensure_pool_dir(os.path.join(theme.THEMES_DIR, self.editor.folder))   # папка для картинок появляется сама
        self.editor.set_block("background", "rotate", kind, push=True)

    def open_pool(self):
        path = backdrop.ensure_pool_dir(os.path.join(theme.THEMES_DIR, self.editor.folder))
        try:
            if not path:
                raise OSError(tr("папка темы недоступна"))
            open_folder(path)
        except OSError as e:
            dialogs.error(self.editor, tr("Тема"), tr("Не удалось открыть папку:\n{path}\n\n{e}", path=path or self.editor.folder, e=e))

    def is_modified(self):
        bg = self.editor.data["background"]
        return bg["rotate"] != backdrop.BG_DEFAULTS["rotate"] or bg["rotate_when"] != backdrop.BG_DEFAULTS["rotate_when"]

    def refresh(self):
        bg = self.editor.data["background"]
        for kind, btn in self.buttons.items():
            btn.setChecked(kind == bg["rotate"])
        random_on = bg["rotate"] == "random"
        self.when_label.setEnabled(random_on)
        for kind, btn in self.when_buttons.items():
            btn.setChecked(kind == bg["rotate_when"])
            btn.setEnabled(random_on)


class BlockSliderRow(Row):
    """Ползунок для одного числа из блока темы (background или glass), по умолчанию 0..100%. needs: условие, при котором
    он доступен."""

    def __init__(self, editor, key, title, hint, block, field, defaults, needs=None, lo=0, hi=100):
        super().__init__(editor, key, title, hint)
        self.block, self.field, self.defaults, self.needs = block, field, defaults, needs
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(lo, hi)
        self.slider.setFixedWidth(160)
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.value_label = QLabel("")
        self.value_label.setFixedWidth(48)
        self.value_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.reset_btn = make_button(tr("Сброс"), lambda: editor.set_block(block, field, defaults[field], push=True), "reset",
                                     tip=tr("Вернуть стандартное значение"))
        self.lay.addWidget(self.slider)
        self.lay.addWidget(self.value_label)
        self.lay.addWidget(self.reset_btn)
        self.slider.sliderPressed.connect(editor.push_undo)
        self.slider.valueChanged.connect(self.on_slider)
        self.refresh()

    def on_slider(self, value):
        if value != self.editor.data[self.block][self.field]:
            if not self.slider.isSliderDown():
                self.editor.push_undo()
            self.value_label.setText(f"{value}%")   # число сразу, остальное (предпросмотр) подтянется чуть позже
            self.editor.set_block(self.block, self.field, value)

    def is_modified(self):
        return self.editor.data[self.block][self.field] != self.defaults[self.field]

    def refresh(self):
        value = self.editor.data[self.block][self.field]
        self.slider.blockSignals(True)
        self.slider.setValue(value)
        self.slider.blockSignals(False)
        self.slider.setEnabled(self.needs is None or self.needs(self.editor.data))
        self.value_label.setText(f"{value}%")
        self.reset_btn.setEnabled(self.is_modified())


class GlassRow(Row):
    """Выключатель стекла: на боковой панели (по умолчанию) или на плитках и кнопках панели (field "tiles" / "buttons")."""

    def __init__(self, editor, key="glass_on", title=None, hint=None, field="enabled", label=None, needs=None):
        super().__init__(editor, key, title or tr("Стекло"),
                         hint or tr("Боковая панель становится матовым стеклом: сквозь неё видны размытые обои. "
                                    "Если обоев нет, сквозь окно виден размытый рабочий стол"))
        self.field, self.needs = field, needs
        self.check = QCheckBox(label or tr("Включить стекло"))
        self.check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.check.toggled.connect(lambda on: editor.set_block("glass", field, bool(on), push=True))
        self.lay.addWidget(self.check)
        self.refresh()

    def is_modified(self):
        return self.editor.data["glass"][self.field] != backdrop.GLASS_DEFAULTS[self.field]

    def refresh(self):
        self.check.blockSignals(True)
        self.check.setChecked(self.editor.data["glass"][self.field])
        self.check.blockSignals(False)
        self.check.setEnabled(self.needs is None or self.needs(self.editor.data))


class GlassBaseRow(Row):
    """Что видно сквозь стекло, когда обоев нет: размытый рабочий стол или просто цвет окна."""

    def __init__(self, editor):
        super().__init__(editor, "glass_base", tr("Стекло без обоев"),
                         tr("Что лежит под стеклом, если обоев нет. «Цвет окна»: окно остаётся сплошным, а плитки, панель и окна "
                            "получают прозрачность и кромку на одноцветном фоне. «Рабочий стол»: сквозь окно виден размытый стол"))
        self.buttons = {}
        for kind, name in (("color", "Цвет окна"), ("desktop", "Рабочий стол")):
            btn = make_button(tr(name), lambda k=kind: editor.set_block("glass", "base", k, push=True), "tab")
            btn.setCheckable(True)
            self.lay.addWidget(btn)
            self.buttons[kind] = btn
        self.refresh()

    def is_modified(self):
        return self.editor.data["glass"]["base"] != backdrop.GLASS_DEFAULTS["base"]

    def refresh(self):
        for kind, btn in self.buttons.items():
            btn.setChecked(kind == self.editor.data["glass"]["base"])


class GlassPresetRow(Row):
    """Три кнопки «Матовое», «Прозрачное», «Плотное»: выставляют плотность, размытие, зерно и кромку стекла за один шаг
    (отмена возвращает всё сразу). Подсвечена та, чьи значения сейчас стоят."""

    def __init__(self, editor, needs=None):
        super().__init__(editor, "glass_presets", tr("Готовые наборы"),
                         tr("Одним нажатием выставляют плотность, размытие, зерно и кромку стекла. Дальше каждое значение можно "
                            "подправить ползунками"))
        self.needs = needs
        self.buttons = {}
        for kind, name, tip, values in GLASS_PRESETS:
            btn = make_button(tr(name), lambda v=values: editor.set_block_values("glass", v), "tab", tip=tr(tip))
            btn.setCheckable(True)
            self.lay.addWidget(btn)
            self.buttons[kind] = (btn, values)
        self.refresh()

    def refresh(self):
        glass = self.editor.data["glass"]
        usable = self.needs is None or self.needs(self.editor.data)
        for btn, values in self.buttons.values():
            btn.setChecked(all(glass[k] == v for k, v in values.items()))
            btn.setEnabled(usable)


class Zone(QFrame):
    """Сворачиваемый блок параметров: заголовок со стрелкой и числом изменённых, внутри строки."""

    def __init__(self, title, rows, tab, opened=False):
        super().__init__()
        self.setObjectName("zone")
        self.title, self.rows, self.tab, self.opened = title, rows, tab, opened
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.head = QPushButton()
        self.head.setObjectName("zhead")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.head.clicked.connect(lambda: self.set_open(not self.opened, animate=True))
        lay.addWidget(self.head)
        self.body = QWidget()
        body = QVBoxLayout(self.body)
        body.setContentsMargins(12, 0, 14, 10)
        body.setSpacing(0)
        for row in rows:
            body.addWidget(row)
        lay.addWidget(self.body)
        self.set_open(opened)

    def set_open(self, on, animate=False):
        self.opened = on
        self.update_head()
        old = getattr(self, "_anim", None)
        if old is not None:
            old.stop()
            self._anim = None
        if not (animate and anim.enabled("fx_expand") and anim.duration(200) > 0 and self.isVisible()):
            self.body.setMaximumHeight(16777215)
            self.body.setVisible(on)
            return
        layout = self.body.layout()
        full = layout.totalHeightForWidth(max(240, self.body.width())) if layout.hasHeightForWidth() else layout.sizeHint().height()
        full = max(full, layout.sizeHint().height())
        start, end = (0, full) if on else (self.body.height(), 0)
        self.body.setMaximumHeight(start)
        self.body.setVisible(True)
        a = QVariantAnimation(self)
        a.setStartValue(start)
        a.setEndValue(end)
        a.setDuration(anim.duration(200))
        a.setEasingCurve(QEasingCurve.Type.OutCubic)
        a.valueChanged.connect(lambda v: self.body.setMaximumHeight(int(v)))

        def done():
            self._anim = None
            self.body.setMaximumHeight(16777215)
            self.body.setVisible(self.opened)

        a.finished.connect(done)
        self._anim = a
        a.start()

    def update_head(self):
        changed = sum(1 for row in self.rows if row.is_modified())
        note = tr("   ·   изменено: {n}", n=changed) if changed else ""
        self.head.setText(("▾  " if self.opened else "▸  ") + self.title + note)


# ---------------------------------------------------------------------------
# Окно редактора
# ---------------------------------------------------------------------------

class ThemeEditor(QWidget):
    def __init__(self, app, folder):
        super().__init__(None)
        self.app = app
        self.folder = folder
        self.titles = {}               # ключ параметра -> понятное название (для сообщений)
        self.undo_stack, self.redo_stack = [], []
        self.rows, self.zones, self.row_zone = {}, [], {}
        self.flash_rows = []
        self.preview_timer = QTimer(self)   # отложенное обновление при перетаскивании (см. changed)
        self.preview_timer.setSingleShot(True)
        self.preview_timer.timeout.connect(self.changed_now)
        self.wall_cache = {}           # обои для предпросмотра: (путь, время изменения) -> картинка PIL
        self.pinned = []               # параметр, который правится в открытом окне цвета: его обводка не гаснет
        self.preview_mode = "both"
        self.tab = "colors"
        self.data = self.load_data(folder)
        self.saved = copy.deepcopy(self.data)

        self.FADE_IN = True                    # окно появляется плавно (anim.py)
        self.setStyleSheet(EDITOR_QSS)
        self.setMinimumSize(1020, 640)
        host = app.geometry()                  # размер и место как у главного окна лаунчера
        self.resize(max(host.width(), 1020), max(host.height(), 640))
        self.move(host.x(), host.y())
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)
        root.addWidget(self.build_top())
        split = QSplitter(Qt.Orientation.Horizontal)
        split.setHandleWidth(12)
        split.addWidget(self.build_preview_side())
        split.addWidget(self.build_inspector())
        split.setStretchFactor(0, 1)
        split.setStretchFactor(1, 1)
        split.setSizes([680, 600])
        split.setChildrenCollapsible(False)
        root.addWidget(split, 1)

        QShortcut(QKeySequence("Ctrl+Z"), self, activated=self.undo)
        QShortcut(QKeySequence("Ctrl+Y"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+Shift+Z"), self, activated=self.redo)
        QShortcut(QKeySequence("Ctrl+S"), self, activated=self.save)
        self.scene_timer = QTimer(self)
        self.scene_timer.setSingleShot(True)
        self.scene_timer.timeout.connect(self.back_to_main_scene)
        self.flash_timer = QTimer(self)
        self.flash_timer.setSingleShot(True)
        self.flash_timer.timeout.connect(self.clear_flash)
        self.apply_filter()
        self.changed()

    # --- данные ---
    def load_data(self, folder):
        colors_spec, shapes_spec, tiles = theme.load(folder)
        raw = theme._theme_json(folder) or {}
        self.raw = raw
        name = raw.get("name") if isinstance(raw.get("name"), str) and raw.get("name").strip() else folder
        return {
            "name": name,
            "auto_contrast": theme.load_options(folder)["auto_contrast"],
            "colors": {k: list(theme._pair(v) or theme.COLORS[k]) for k, v in colors_spec.items()},
            "shapes": dict(shapes_spec),
            "fonts": theme.load_fonts(folder),
            "tiles": list(tiles),
            "textures": load_textures(folder),
            "animations": theme.load_animations(folder),
            "style": dict(zip(("surface", "depth"), theme.load_style(folder))),
            "background": theme.load_background(folder),
            "glass": theme.load_glass(folder),
            "wallpapers": load_wallpapers(folder),
        }

    def mode_colors(self, mode, fixed=True):
        colors = {k: theme._pick(tuple(v), mode) for k, v in self.data["colors"].items()}
        if fixed and self.data["auto_contrast"]:
            theme._fix_contrast(colors)
        return colors

    def contrast_of(self, key, mode):
        """Контраст текста key на самом неудобном из его фонов (по значениям темы, без автоисправления)."""
        colors = self.mode_colors(mode, fixed=False)
        return theme.worst_contrast(colors[key], theme.TEXT_ON[key], colors)[0]

    def is_dirty(self):
        return self.data != self.saved

    # --- сборка окна ---
    def build_top(self):
        bar = QFrame()
        bar.setObjectName("card")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(18, 12, 18, 12)
        lay.setSpacing(12)
        lay.addWidget(QLabel(tr("Название темы")))
        self.name_edit = QLineEdit(self.data["name"])
        self.name_edit.setFixedWidth(240)
        self.name_edit.textEdited.connect(self.on_name)
        lay.addWidget(self.name_edit)
        self.undo_btn = make_button(tr("↶ Отменить"), self.undo, "ghost", tip=tr("Отменить (Ctrl+Z)"))
        self.redo_btn = make_button(tr("↷ Вернуть"), self.redo, "ghost", tip=tr("Вернуть (Ctrl+Y)"))
        lay.addWidget(self.undo_btn)
        lay.addWidget(self.redo_btn)
        lay.addStretch(1)
        self.dirty_label = QLabel(tr("● Есть несохранённые изменения"))
        self.dirty_label.setObjectName("dirty")
        lay.addWidget(self.dirty_label)
        self.reset_all_btn = make_button(tr("Сбросить все правки"), self.reset_all, "calm")
        lay.addWidget(self.reset_all_btn)
        lay.addWidget(make_button(tr("Сохранить копией…"), self.save_copy))
        self.save_btn = make_button(tr("Сохранить"), self.save, "primary", width=150)
        self.save_btn.setMinimumHeight(36)
        lay.addWidget(self.save_btn)
        return bar

    def build_preview_side(self):
        side = QFrame()
        side.setObjectName("card")
        lay = QVBoxLayout(side)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel(tr("Предпросмотр"))
        title.setObjectName("heading")
        head.addWidget(title)
        head.addStretch(1)
        self.mode_buttons = {}
        for mode, text in (("light", tr("Светлая")), ("dark", tr("Тёмная")), ("both", tr("Обе"))):
            btn = make_button(text, lambda m=mode: self.set_preview_mode(m), "tab")
            btn.setCheckable(True)
            head.addWidget(btn)
            self.mode_buttons[mode] = btn
        lay.addLayout(head)
        self.previews, self.mode_captions = {}, {}
        for mode, caption in (("light", tr("СВЕТЛАЯ ТЕМА")), ("dark", tr("ТЁМНАЯ ТЕМА"))):
            cap = QLabel(caption)
            cap.setObjectName("mode")
            view = ThemePreview()
            view.picked.connect(self.on_picked)
            self.previews[mode], self.mode_captions[mode] = view, cap
            lay.addWidget(cap)
            lay.addWidget(view, 1)
        self.problems = text_label("", "status")
        lay.addWidget(self.problems)
        lay.addWidget(text_label(tr("Нажми на любой элемент в предпросмотре, и справа найдётся его параметр. "
                                    "Если навести мышь на параметр справа, в предпросмотре он обведётся."), "dim"))
        self.set_preview_mode(self.preview_mode)
        return side

    def build_inspector(self):
        side = QFrame()
        side.setObjectName("card")
        lay = QVBoxLayout(side)
        lay.setContentsMargins(18, 16, 18, 16)
        lay.setSpacing(14)
        tools = QHBoxLayout()
        tools.setSpacing(12)
        self.search = QLineEdit()
        self.search.setPlaceholderText(tr("Поиск параметра…"))
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self.apply_filter)
        tools.addWidget(self.search, 1)
        self.only_changed = QCheckBox(tr("Только изменённые"))
        self.only_changed.setCursor(Qt.CursorShape.PointingHandCursor)
        self.only_changed.toggled.connect(self.apply_filter)
        tools.addWidget(self.only_changed)
        lay.addLayout(tools)

        self.read_bar = QFrame()          # сводка читаемости: сколько текста плохо читается и включено ли автоисправление
        self.read_bar.setObjectName("readbar")
        bar = QHBoxLayout(self.read_bar)
        bar.setContentsMargins(14, 10, 14, 10)
        bar.setSpacing(12)
        self.read_label = QLabel("")
        self.read_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(self.read_label, 1)
        self.read_check = QCheckBox(tr("Автоисправление"))
        self.read_check.setCursor(Qt.CursorShape.PointingHandCursor)
        self.read_check.setToolTip(tr("Если текст почти не отличается от фона, лаунчер заменит его на белый или тёмный"))
        self.read_check.toggled.connect(self.set_auto_contrast)
        bar.addWidget(self.read_check)
        lay.addWidget(self.read_bar)

        self.tabs_bar = QWidget()
        tabs = QHBoxLayout(self.tabs_bar)
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(6)
        self.tab_buttons = {}
        for key, text in TABS:
            btn = make_button(tr(text), lambda k=key: self.set_tab(k), "tab")
            btn.setCheckable(True)
            tabs.addWidget(btn)
            self.tab_buttons[key] = btn
        tabs.addStretch(1)
        lay.addWidget(self.tabs_bar)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        host = QWidget()
        host.setObjectName("host")
        self.box = QVBoxLayout(host)
        self.box.setContentsMargins(0, 0, 6, 0)
        self.box.setSpacing(14)

        for index, (zone, rows) in enumerate(theme_meta.color_zones()):
            for key, title, _hint in rows:
                self.titles[key] = title
            self.add_zone(zone, [ColorRow(self, key, title, hint) for key, title, hint in rows], "colors", index == 0)
        self.titles["surface_style"] = tr("Вид кнопок и плиток")
        self.titles["surface_depth"] = tr("Сила эффекта")
        self.add_zone(tr("Стиль поверхностей"), [SurfaceRow(self), DepthRow(self)], "shape", True)
        zone, rows = theme_meta.shape_zone()
        for key, title, _hint in rows:
            self.titles[key] = title
        self.add_zone(zone, [ShapeRow(self, key, title, hint) for key, title, hint in rows], "shape", True)
        font_rows = [FontRow(self, key, tr(title), tr(hint)) for key, title, hint in theme_meta.FONT_ROWS]
        font_rows.insert(1, SizeRow(self, "size", tr("Размер шрифта"), tr("Размер основного шрифта, px")))
        self.add_zone(tr("Шрифты"), font_rows, "shape", True)
        self.add_zone(tr("Плитки"), [TilesRow(self)], "tiles", True)
        tex_rows = [TextureRow(self, kind, tr(title), hint) for kind, title, hint in TEX_KINDS]
        for row in tex_rows:
            self.titles[row.key] = row.title
        self.titles["texture_inset"] = tr("Отступ текстуры")
        self.add_zone(tr("Текстуры кнопок"), tex_rows, "tiles", True)
        glass_on = lambda data: data["glass"]["enabled"]
        items_on = lambda data: data["glass"]["tiles"] or data["glass"]["buttons"]
        any_glass = lambda data: data["glass"]["enabled"] or data["glass"]["windows"] or items_on(data)
        wall_rows = [WallpaperRow(self), RotateRow(self), FitRow(self),
                     BlockSliderRow(self, "wp_zoom", tr("Растяжение обоев"),
                                    tr("Дополнительно растягивает обои поверх выбранного способа: 100% как есть, больше — крупнее, "
                                       "края обрезаются, меньше — мельче, пустое место заливается цветом окна"),
                                    "background", "zoom", backdrop.BG_DEFAULTS, lo=backdrop.ZOOM_MIN, hi=backdrop.ZOOM_MAX),
                     BlockSliderRow(self, "wp_off_x", tr("Сдвиг обоев по горизонтали"),
                                    tr("Двигает обои влево или вправо в пределах запаса картинки; запас появляется, когда обои больше окна "
                                       "(заполнить с обрезкой или растяжение больше 100%)"),
                                    "background", "off_x", backdrop.BG_DEFAULTS, lo=-100, hi=100),
                     BlockSliderRow(self, "wp_off_y", tr("Сдвиг обоев по вертикали"),
                                    tr("Двигает обои вверх или вниз в пределах запаса картинки"),
                                    "background", "off_y", backdrop.BG_DEFAULTS, lo=-100, hi=100),
                     BlockSliderRow(self, "wp_blur", tr("Размытие обоев"), tr("Размывает картинку, чтобы плитки читались лучше"),
                                    "background", "blur", backdrop.BG_DEFAULTS),
                     BlockSliderRow(self, "wp_dim", tr("Затемнение обоев"),
                                    tr("Насколько обои затемняются (на светлой теме осветляются), чтобы плитки и подписи читались"),
                                    "background", "dim", backdrop.BG_DEFAULTS)]
        glass_rows = [GlassRow(self),
                      GlassBaseRow(self),
                      GlassPresetRow(self, any_glass),
                      BlockSliderRow(self, "glass_opacity", tr("Плотность стекла"),
                                     tr("Сколько на стекле цвета панели: меньше — прозрачнее, больше — плотнее"),
                                     "glass", "opacity", backdrop.GLASS_DEFAULTS, glass_on),
                      GlassRow(self, "glass_tiles", tr("Стекло на плитках"),
                               tr("Плитки становятся стеклянными: сквозь них видны размытые обои, а цвет плитки лежит поверх"),
                               "tiles", tr("Стеклянные плитки")),
                      GlassRow(self, "glass_buttons", tr("Стекло на кнопках панели"),
                               tr("Кнопки боковой панели становятся стеклянными. Работает, когда стекло панели включено"),
                               "buttons", tr("Стеклянные кнопки панели"), needs=glass_on),
                      GlassRow(self, "glass_windows", tr("Стекло на окнах"),
                               tr("Окна настроек, заметок и производительности получают стеклянный фон: прозрачными становятся области "
                                  "прокрутки и боковые списки, а карточки и поля остаются сплошными. Плотность и оттенок те же, что у панели"),
                               "windows", tr("Стеклянные окна")),
                      BlockSliderRow(self, "glass_item_opacity", tr("Плотность плиток и кнопок"),
                                     tr("Сколько на стеклянных плитках и кнопках их собственного цвета: меньше — прозрачнее"),
                                     "glass", "item_opacity", backdrop.GLASS_DEFAULTS, items_on),
                      BlockSliderRow(self, "glass_blur", tr("Размытие стекла"), tr("Насколько размыто то, что видно сквозь стекло"),
                                     "glass", "blur", backdrop.GLASS_DEFAULTS, any_glass),
                      BlockSliderRow(self, "glass_edge", tr("Яркость кромки"),
                                     tr("Тонкая светлая (на светлой теме тёмная) линия по краю стеклянных частей; 0: без кромки"),
                                     "glass", "edge", backdrop.GLASS_DEFAULTS, any_glass),
                      BlockSliderRow(self, "glass_grain", tr("Зерно стекла"),
                                     tr("Мелкое зерно на стеклянных частях для настоящей матовости. Стекло поверх рабочего стола (без обоев) остаётся гладким"),
                                     "glass", "grain", backdrop.GLASS_DEFAULTS, any_glass)]
        for row in wall_rows + glass_rows:
            self.titles[row.key] = row.title
        self.add_zone(tr("Обои"), wall_rows, "backdrop", True)
        self.add_zone(tr("Стекло"), glass_rows, "backdrop", True)
        note = Row(self, "anim_note", tr("Как это работает"),
                   tr("Эти значения действуют, пока тема включена. Наведи мышь на параметр: предпросмотр покажет эту анимацию по кругу. "
                      "Выключатель «Анимации из темы» есть в настройках, раздел «Анимации»."))
        anim_rows = [AnimRow(self, key, title, hint, fmt) for key, title, hint, fmt in theme_meta.anim_rows()]
        for row in anim_rows:
            self.titles[row.key] = row.title
        self.add_zone(tr("Анимации темы"), [note] + anim_rows, "anim", True)
        self.empty = text_label(tr("Ничего не найдено"), "dim")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty.hide()
        self.box.addWidget(self.empty)
        self.box.addStretch(1)
        self.scroll.setWidget(host)
        lay.addWidget(self.scroll, 1)
        return side

    def add_zone(self, title, rows, tab, opened=False):
        zone = Zone(title, rows, tab, opened)
        self.box.addWidget(zone)
        self.zones.append(zone)
        for row in rows:
            self.rows[row.key] = row
            self.row_zone[row.key] = zone

    # --- вкладки, поиск и фильтр ---
    def set_tab(self, tab):
        changed = tab != self.tab
        self.tab = tab
        self.apply_filter()
        if changed and anim.enabled("fx_pages"):
            anim.fade_widget(self.scroll, 180, 0.0)

    def apply_filter(self, *_):
        """Без поиска показана одна вкладка; с поиском или «только изменённые» просматриваются все блоки сразу."""
        query = self.search.text().strip().lower()
        only = self.only_changed.isChecked()
        filtering = bool(query) or only
        self.tabs_bar.setVisible(not filtering)
        for key, btn in self.tab_buttons.items():
            btn.setChecked(key == self.tab)
        anything = False
        for zone in self.zones:
            shown = 0
            for row in zone.rows:
                visible = (not query or row.matches(query)) and (not only or row.is_modified())
                row.setVisible(visible)
                shown += visible
            if filtering:
                zone.setVisible(shown > 0)
                zone.body.setVisible(shown > 0)
                anything = anything or shown > 0
            else:
                zone.setVisible(zone.tab == self.tab)
                zone.body.setVisible(zone.opened)
        self.empty.setVisible(filtering and not anything)

    # --- предпросмотр ---
    def set_preview_mode(self, mode):
        self.preview_mode = mode
        for key, btn in self.mode_buttons.items():
            btn.setChecked(key == mode)
        for key in ("light", "dark"):
            shown = mode in (key, "both")
            self.previews[key].setVisible(shown)
            self.mode_captions[key].setVisible(shown and mode == "both")

    def refresh_preview(self):
        for mode, view in self.previews.items():
            view.set_state(self.mode_colors(mode), self.data["shapes"], self.data["tiles"], self.data["fonts"])
            pixmaps = {}
            for kind, _t, _h in TEX_KINDS:
                path = self.data["textures"].get(f"{kind}_{mode}", "")
                pix = pixmap_of(path) if path else None
                if pix is not None:
                    pixmaps[kind] = pix
            view.set_anims(self.data["animations"])
            view.set_style(self.data["style"]["surface"], self.data["style"]["depth"])
            view.set_textures(pixmaps if "normal" in pixmaps else {})   # без обычной текстуры кнопки остаются цветными, как в лаунчере
            shade = (255, 255, 255) if mode == "light" else (0, 0, 0)
            path, pool, index = self.rotation_state(mode)
            view.set_backdrop(self.preview_wallpaper(path or self.data["wallpapers"].get(mode, "")),
                              self.data["background"], self.data["glass"], shade)
            view.set_rotation(self.data["background"]["rotate"], [t for t in (self.pool_thumb(x) for x in pool[:8]) if t is not None],
                              index, len(pool), self.data["background"]["rotate_when"])

    def rotation_state(self, mode):
        """(обои сейчас, набор картинок, номер текущей в наборе) для режима mode по «Смене обоев»; без набора ("", [], -1)."""
        base = os.path.join(theme.THEMES_DIR, self.folder)
        pool = backdrop.wallpaper_pool(base, mode)
        rotate = self.data["background"]["rotate"]
        if not pool:
            return "", [], -1
        path = backdrop.pick_wallpaper(base, mode, rotate) if rotate != "off" else ""
        index = pool.index(path) if path in pool else -1
        return path, pool, index

    def pool_thumb(self, path):
        """Миниатюра картинки набора обоев для предпросмотра (QPixmap) или None; читается с диска один раз."""
        try:
            key = ("thumb", path, os.path.getmtime(path))
        except OSError:
            return None
        if key not in self.wall_cache:
            pm = QPixmap(path)
            self.wall_cache[key] = None if pm.isNull() else pm.scaled(
                320, 200, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
        return self.wall_cache[key]

    def preview_wallpaper(self, path):
        """Обои для предпросмотра (PIL, уменьшенные) или None; одна и та же картинка читается с диска один раз."""
        if not path:
            return None
        try:
            key = (path, os.path.getmtime(path))
        except OSError:
            return None
        if key not in self.wall_cache:
            image = backdrop.open_source(path)
            if image is not None:
                image.thumbnail((PREVIEW_SIDE, PREVIEW_SIDE))
            self.wall_cache[key] = image
        return self.wall_cache[key]

    def refresh_problems(self):
        found = []
        for mode, name in (("light", tr("светлая")), ("dark", tr("тёмная"))):
            colors = self.mode_colors(mode, fixed=False)
            for key, backgrounds in theme.TEXT_ON.items():
                ratio, bg = theme.worst_contrast(colors[key], backgrounds, colors)
                if ratio < theme.WARN_OVERRIDE.get(key, theme.WARN_BELOW):
                    found.append((ratio, f"{self.titles.get(key, key)} на «{self.titles.get(bg, bg)}» ({name}, {ratio:.1f}:1)"))
        self.read_check.blockSignals(True)
        self.read_check.setChecked(self.data["auto_contrast"])
        self.read_check.blockSignals(False)
        bad = sum(1 for ratio, _t in found if ratio < theme.FIX_BELOW)
        weak = len(found) - bad
        if not found:
            self.read_label.setText(tr("✓ Весь текст читается"))
            set_prop(self.read_label, "state", "ok")
        else:
            parts = []
            if bad:
                parts.append(tr("✖ нечитаемо: {n}", n=bad))
            if weak:
                parts.append(tr("⚠ слабо читается: {n}", n=weak))
            self.read_label.setText("   ·   ".join(parts))
            set_prop(self.read_label, "state", "bad" if bad else "warn")
        if not found:
            self.problems.setText(tr("✓ Весь текст читается."))
            set_prop(self.problems, "state", "ok")
            return
        found.sort()
        auto = tr(" Слишком слабые заменяются автоматически.") if self.data["auto_contrast"] else ""
        shown = "; ".join(text for _r, text in found[:3])
        more = tr(" …и ещё {n}", n=len(found) - 3) if len(found) > 3 else ""
        self.problems.setText(tr("⚠ Плохо читается: ") + shown + more + "." + auto)
        set_prop(self.problems, "state", "warn")
        self.read_label.setToolTip(shown + more)

    def on_picked(self, keys):
        """Щелчок по элементу предпросмотра: открываем вкладку и блок с его параметрами и подсвечиваем строку."""
        self.search.setText("")
        self.only_changed.setChecked(False)
        self.clear_flash()
        rows = [self.rows[k] for k in keys if k in self.rows]
        if not rows:
            return
        zone = self.row_zone[rows[0].key]
        self.tab = zone.tab
        zone.set_open(True)
        self.apply_filter()
        for row in rows:
            row.flash(True)
        self.flash_rows = rows
        self.show_keys(keys, rows[0].title)
        QTimer.singleShot(80, lambda: self.scroll.ensureWidgetVisible(rows[0], 0, 80))
        self.flash_timer.start(FLASH_MS)

    def show_keys(self, keys, caption=""):
        """Обводит в предпросмотре элементы, на которые влияют эти параметры, и подписывает, что именно меняется.
        Если параметра нет на главной сцене, предпросмотр плавно переключается на сцену, где он виден.
        Пока идёт подсветка после щелчка или открыто окно цвета, не мешаем ей."""
        if not keys:
            keys = self.pinned or [r.key for r in self.flash_rows]
            caption = self.titles.get(keys[0], "") if keys else ""
        if keys:
            self.scene_timer.stop()
            for view in self.previews.values():
                view.set_scene(scene_of(keys))
        else:
            self.scene_timer.start(300)      # уход с параметра: на главную сцену чуть позже, чтобы не мигать между строками
        label_text = tr("Меняет: {v}", v=caption) if caption else ""
        for view in self.previews.values():
            view.set_highlight(keys, label_text)

    def back_to_main_scene(self):
        for view in self.previews.values():
            view.set_scene("main")

    def clear_flash(self):
        for row in self.flash_rows:
            try:
                row.flash(False)
            except RuntimeError:
                pass
        self.flash_rows = []
        self.show_keys([])

    # --- правки ---
    def push_undo(self):
        self.undo_stack.append(copy.deepcopy(self.data))
        del self.undo_stack[:-MAX_UNDO]
        self.redo_stack.clear()
        self.update_buttons()

    def undo(self):
        if not self.undo_stack:
            return
        self.redo_stack.append(copy.deepcopy(self.data))
        self.data = self.undo_stack.pop()
        self.refresh_all()

    def redo(self):
        if not self.redo_stack:
            return
        self.undo_stack.append(copy.deepcopy(self.data))
        self.data = self.redo_stack.pop()
        self.refresh_all()

    def refresh_all(self):
        self.name_edit.setText(self.data["name"])
        self.changed()

    def changed(self):
        """Что-то поменялось: перерисовать предпросмотр, строки и заголовок. Пока кнопка мыши зажата (тянут ползунок
        или цвет), обновления копятся и выполняются не чаще раза в PREVIEW_MS: один пересчёт стекла и обоев на много шагов."""
        if QApplication.mouseButtons() & Qt.MouseButton.LeftButton:
            if not self.preview_timer.isActive():
                self.preview_timer.start(PREVIEW_MS)
            return
        self.preview_timer.stop()
        self.changed_now()

    def changed_now(self):
        self.refresh_preview()
        for row in self.rows.values():
            row.refresh()
        self.refresh_problems()
        self.update_buttons()
        for row in self.rows.values():
            row.update_mark()
        for zone in self.zones:
            zone.update_head()
        if self.only_changed.isChecked():
            self.apply_filter()
        self.setWindowTitle(("● " if self.is_dirty() else "") + tr("Редактор темы") + f": {self.data['name']}")

    def update_buttons(self):
        self.undo_btn.setEnabled(bool(self.undo_stack))
        self.redo_btn.setEnabled(bool(self.redo_stack))
        self.save_btn.setEnabled(self.is_dirty())
        self.dirty_label.setVisible(self.is_dirty())

    def set_color(self, key, mode_index, value):
        self.data["colors"][key][mode_index] = value
        self.changed()

    def pick_color(self, key, mode_index):
        """Окно выбора цвета; предпросмотр меняется по ходу выбора, отмена возвращает цвет."""
        original = self.data["colors"][key][mode_index]
        self.push_undo()
        self.pinned = [key]
        self.show_keys([key])
        dialog = QColorDialog(QColor(original), self)
        dialog.setWindowTitle(f"{self.titles.get(key, key)}: " + (tr("светлая тема") if mode_index == 0 else tr("тёмная тема")))
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)  # только такое окно сообщает о цвете по ходу выбора
        dialog.currentColorChanged.connect(lambda c: self.set_color(key, mode_index, c.name()))
        accepted = dialog.exec() == QColorDialog.DialogCode.Accepted
        self.pinned = []
        self.show_keys([])
        if not accepted:
            self.data["colors"][key][mode_index] = original
            self.undo_stack.pop()
            self.changed()
        elif self.data["colors"][key][mode_index] == original:
            self.undo_stack.pop()  # цвет остался прежним: отменять нечего
            self.update_buttons()

    def pick_texture(self, kind, mode):
        start = self.data["textures"].get(f"{kind}_{mode}") or os.path.join(theme.THEMES_DIR, self.folder)
        path, _ = QFileDialog.getOpenFileName(self, tr("Картинка для кнопки"), start,
                                              tr("Картинки (*.png *.webp)"))
        if path:
            if pixmap_of(path) is None:
                dialogs.error(self, tr("Редактор темы"), tr("Не удалось прочитать картинку: {path}", path=path))
                return
            self.set_texture(kind, mode, path)

    def set_texture(self, kind, mode, path):
        if self.data["textures"].get(f"{kind}_{mode}", "") == path:
            return
        self.push_undo()
        self.data["textures"][f"{kind}_{mode}"] = path
        self.changed()

    def copy_texture(self, kind):
        """Картинку одной темы берём и для другой (из той, где она есть; если есть обе, светлая идёт в тёмную)."""
        light, dark = (self.data["textures"].get(f"{kind}_{m}", "") for m in ("light", "dark"))
        source = light or dark
        if not source or (light == dark):
            return
        self.push_undo()
        self.data["textures"][f"{kind}_light"] = self.data["textures"][f"{kind}_dark"] = source
        self.changed()

    def reset_color(self, key):
        self.push_undo()
        self.data["colors"][key] = list(theme.COLORS[key])
        self.changed()

    def set_shape(self, key, value, push=False):
        if push:
            self.push_undo()
        self.data["shapes"][key] = value
        self.changed()

    def set_surface(self, kind):
        if kind != self.data["style"]["surface"]:
            self.push_undo()
            self.data["style"]["surface"] = kind
            self.changed()

    def set_depth(self, value, push=False):
        if push:
            self.push_undo()
        self.data["style"]["depth"] = int(value)
        self.changed()

    def pick_wallpaper(self, mode):
        start = self.data["wallpapers"].get(mode) or os.path.join(theme.THEMES_DIR, self.folder)
        path, _ = QFileDialog.getOpenFileName(self, tr("Обои для темы"), start, tr("Картинки (*.png *.webp *.jpg *.jpeg)"))
        if path:
            if backdrop.open_source(path) is None:
                dialogs.error(self, tr("Редактор темы"), tr("Не удалось прочитать картинку: {path}", path=path))
                return
            self.set_wallpaper(mode, path)

    def set_wallpaper(self, mode, path):
        if self.data["wallpapers"].get(mode, "") == path:
            return
        self.push_undo()
        self.data["wallpapers"][mode] = path
        self.changed()

    def copy_wallpaper(self):
        """Обои одной темы берём и для другой (из той, где они есть; если есть обе, светлая идёт в тёмную)."""
        light, dark = (self.data["wallpapers"].get(m, "") for m in ("light", "dark"))
        source = light or dark
        if not source or light == dark:
            return
        self.push_undo()
        self.data["wallpapers"]["light"] = self.data["wallpapers"]["dark"] = source
        self.changed()

    def set_block(self, block, field, value, push=False):
        """Число или значение из блока "background" или "glass" темы."""
        if self.data[block].get(field) == value:
            return
        if push:
            self.push_undo()
        self.data[block][field] = value
        self.changed()

    def set_block_values(self, block, values):
        """Несколько значений блока темы за один шаг отмены (готовые наборы стекла)."""
        if all(self.data[block].get(k) == v for k, v in values.items()):
            return
        self.push_undo()
        self.data[block].update(values)
        self.changed()

    def set_anim(self, key, value, push=False):
        """Значение анимации темы; None или стандартное значение убирает ключ из theme.json."""
        if push:
            self.push_undo()
        if value is None or value == anim.THEME_PARAMS[key][1]:
            self.data["animations"].pop(key, None)
        else:
            self.data["animations"][key] = value
        self.changed()

    def set_font(self, key, value):
        self.push_undo()
        if value is None:
            self.data["fonts"].pop(key, None)
        else:
            self.data["fonts"][key] = value
        self.changed()

    def set_auto_contrast(self, on):
        self.push_undo()
        self.data["auto_contrast"] = bool(on)
        self.changed()

    def on_name(self, text):
        self.data["name"] = text
        self.setWindowTitle(("● " if self.is_dirty() else "") + tr("Редактор темы") + f": {text}")
        self.update_buttons()

    def pick_tile_color(self, index):
        original = self.data["tiles"][index]
        self.push_undo()
        dialog = QColorDialog(QColor(original), self)
        dialog.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)

        def live(color):
            self.data["tiles"][index] = color.name()
            self.changed()

        dialog.currentColorChanged.connect(live)
        if dialog.exec() != QColorDialog.DialogCode.Accepted:
            self.data["tiles"][index] = original
            self.undo_stack.pop()
            self.changed()

    def palette_add(self):
        if len(self.data["tiles"]) < 24:
            self.push_undo()
            self.data["tiles"].append(self.data["tiles"][-1])
            self.changed()

    def palette_remove(self):
        if len(self.data["tiles"]) > 1:
            self.push_undo()
            self.data["tiles"].pop()
            self.changed()

    def reset_all(self):
        if not self.is_dirty() or not dialogs.ask(self, tr("Сбросить правки"), tr("Вернуть тему к последнему сохранённому виду?")):
            return
        self.push_undo()
        self.data = copy.deepcopy(self.saved)
        self.refresh_all()

    # --- сохранение ---
    def payload(self):
        out = dict(self.raw)
        out["name"] = self.data["name"].strip() or self.folder
        out["auto_contrast"] = self.data["auto_contrast"]
        out["colors"] = {k: list(v) for k, v in self.data["colors"].items()}
        out["shapes"] = dict(self.data["shapes"])
        out["fonts"] = dict(self.data["fonts"])
        tiles = out.get("tiles") if isinstance(out.get("tiles"), dict) else {}
        out["tiles"] = {**tiles, "palette": list(self.data["tiles"])}
        out["animations"] = dict(self.data["animations"])
        out["style"] = dict(self.data["style"])
        out["background"] = dict(self.data["background"])
        out["glass"] = dict(self.data["glass"])
        return out

    def sync_textures(self, folder):
        """Приводит файлы текстур в папке темы к выбранным: свои файлы заменяются, убранные удаляются.
        Одинаковая картинка для обеих тем хранится одним файлом texture_*.png, разные: _light и _dark."""
        base_dir = os.path.join(theme.THEMES_DIR, folder)
        current = load_textures(folder)
        want = self.data["textures"]
        for kind, base in textures.BASES.items():
            slots = {m: want.get(f"{kind}_{m}", "") for m, _n in TEX_MODES}
            if all(same_file(slots[m], current[f"{kind}_{m}"]) or slots[m] == current[f"{kind}_{m}"] for m in slots):
                continue
            blobs = {}
            for m, path in slots.items():                       # читаем заранее: источником может быть удаляемый файл
                if path:
                    with open(path, "rb") as f:
                        blobs[m] = (f.read(), os.path.splitext(path)[1].lower() if os.path.splitext(path)[1].lower() in theme.IMAGE_EXTS else ".png")
            for suffix in ("", "_light", "_dark"):
                for ext in theme.IMAGE_EXTS:
                    old = os.path.join(base_dir, base + suffix + ext)
                    if os.path.isfile(old):
                        os.remove(old)
            if len(blobs) == 2 and same_file(slots["light"], slots["dark"]):
                data, ext = blobs["light"]
                with open(os.path.join(base_dir, base + ext), "wb") as f:
                    f.write(data)
            else:
                for m, (data, ext) in blobs.items():
                    with open(os.path.join(base_dir, f"{base}_{m}{ext}"), "wb") as f:
                        f.write(data)
        self.data["textures"] = load_textures(folder)           # дальше слоты указывают на файлы самой темы

    def sync_wallpapers(self, folder):
        """Приводит файлы обоев в папке темы к выбранным: новые копируются, убранные удаляются. Одна картинка для обеих
        тем хранится одним файлом wallpaper.*, разные: wallpaper_light.* и wallpaper_dark.*."""
        base_dir = os.path.join(theme.THEMES_DIR, folder)
        current = load_wallpapers(folder)
        want = self.data["wallpapers"]
        if all(want.get(m, "") == current[m] or same_file(want.get(m, ""), current[m]) for m in current):
            return
        blobs = {}
        for mode, path in want.items():       # читаем заранее: источником может быть удаляемый файл
            if path:
                ext = os.path.splitext(path)[1].lower()
                with open(path, "rb") as f:
                    blobs[mode] = (f.read(), ext if ext in backdrop.WALLPAPER_EXTS else ".png")
        for suffix in ("", "_light", "_dark"):
            for ext in backdrop.WALLPAPER_EXTS:
                old = os.path.join(base_dir, backdrop.WALLPAPER_BASE + suffix + ext)
                if os.path.isfile(old):
                    os.remove(old)
        if len(blobs) == 2 and same_file(want["light"], want["dark"]):
            data, ext = blobs["light"]
            with open(os.path.join(base_dir, backdrop.WALLPAPER_BASE + ext), "wb") as f:
                f.write(data)
        else:
            for mode, (data, ext) in blobs.items():
                with open(os.path.join(base_dir, f"{backdrop.WALLPAPER_BASE}_{mode}{ext}"), "wb") as f:
                    f.write(data)
        self.data["wallpapers"] = load_wallpapers(folder)

    def write(self, folder):
        """Записывает theme.json в themes/<folder>; сначала во временный файл, чтобы сбой не испортил тему."""
        self.sync_textures(folder)
        self.sync_wallpapers(folder)
        if self.data["background"]["rotate"] != "off":
            backdrop.ensure_pool_dir(os.path.join(theme.THEMES_DIR, folder))   # папка для набора обоев
        path = os.path.join(theme.THEMES_DIR, folder, "theme.json")
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.payload(), f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def finish_save(self):
        self.raw = self.payload()
        self.saved = copy.deepcopy(self.data)
        theme_tools.clear_previews()
        if self.folder == theme.current_name():
            self.app.apply_theme(self.folder, ask_recolor=False)   # в лаунчере тема обновляется сразу
        else:
            self.app.refresh_settings_window()
        self.changed()

    def save(self):
        if not self.is_dirty():
            return
        try:
            self.write(self.folder)
        except OSError as e:
            dialogs.error(self, tr("Редактор темы"), tr("Не удалось сохранить тему:\n{e}", e=e))
            return
        self.finish_save()

    def save_copy(self):
        title, ok = QInputDialog.getText(self, tr("Сохранить копией"), tr("Название новой темы:"), text=self.data["name"] + " 2")
        if not ok:
            return
        name = clean_folder(title)
        if not name or name.startswith(("_", ".")) or name == theme.DEFAULT_NAME:
            dialogs.error(self, tr("Редактор темы"), tr("Недопустимое название темы"))
            return
        dest = os.path.join(theme.THEMES_DIR, name)
        if os.path.exists(dest):
            dialogs.error(self, tr("Редактор темы"), tr('Тема «{name}» уже есть в папке themes', name=name))
            return
        try:
            src = os.path.join(theme.THEMES_DIR, self.folder)
            if os.path.isdir(src):
                shutil.copytree(src, dest)    # картинки и текстуры едут вместе с темой
            else:
                os.makedirs(dest)
            self.data["name"] = title.strip() or name
            self.folder = name
            self.write(name)
        except OSError as e:
            dialogs.error(self, tr("Редактор темы"), tr("Не удалось сохранить тему:\n{e}", e=e))
            return
        self.name_edit.setText(self.data["name"])
        self.app.settings["theme_name"] = name
        self.finish_save_new()

    def finish_save_new(self):
        """После копии включаем её: правки идут уже в ней, а исходная тема остаётся как была."""
        self.raw = self.payload()
        self.saved = copy.deepcopy(self.data)
        theme_tools.clear_previews()
        self.app.apply_theme(self.folder, ask_recolor=False)
        self.changed()

    def closeEvent(self, event):
        if self.is_dirty() and not dialogs.ask(self, tr("Редактор темы"), tr("Есть несохранённые изменения. Закрыть без сохранения?")):
            event.ignore()
            return
        super().closeEvent(event)


def edit_theme(app, folder, parent=None):
    """Открывает редактор темы. Стандартную тему менять нельзя: сначала предлагаем сделать из неё свою копию.
    Если редактор уже открыт для другой темы, он закрывается (при несохранённых правках спросит человека)."""
    if folder == theme.DEFAULT_NAME:
        title, ok = QInputDialog.getText(parent, tr("Редактор темы"),
                                         tr("Стандартную тему менять нельзя. Название своей копии:"))
        if not ok:
            return None
        name, error = theme_tools.create_theme(title)
        if error:
            dialogs.error(parent, tr("Тема"), error)
            return None
        theme_tools.clear_previews()
        app.refresh_settings_window()
        folder = name
    old = getattr(app, "theme_editor", None)
    if old is not None:
        try:
            old.show()
            old.raise_()
            old.activateWindow()
            if old.folder == folder:
                return old
            if not old.close():
                return old
        except RuntimeError:
            pass
    editor = ThemeEditor(app, folder)
    editor.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    app.theme_editor = editor
    editor.show()
    return editor
