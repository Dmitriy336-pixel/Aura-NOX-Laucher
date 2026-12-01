"""Раздел «Темы» в настройках (PySide6): карточки тем (картинка и название), добавление и создание темы,
перезапуск для применения."""
from PySide6.QtCore import QSize, Qt, QTimer
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (QFileDialog, QGridLayout, QHBoxLayout, QInputDialog, QToolButton, QVBoxLayout, QWidget)

import dialogs
import sounds
import theme
import theme_tools
from i18n import tr
from ui_kit import button, clear_layout, label, open_folder

COLUMNS = 3
CARD_W, CARD_H = 140, 160
PREVIEW = 96


def short(title, limit=17):
    return title if len(title) <= limit else title[:limit - 1] + "…"


class ThemePage(QWidget):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        known = {folder for folder, _ in theme.list_themes()}
        self.selected = app.settings.get("theme_name", theme.DEFAULT_NAME)
        if self.selected not in known:
            self.selected = theme.DEFAULT_NAME  # выбранную тему удалили
        self.cards = {}

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.addWidget(label(
            tr("Нажми на карточку, чтобы включить тему. «✓» отмечает ту, что включена сейчас. "
               "Карандаш ✎ на карточке сразу открывает редактор этой темы."),
            dim=True))
        self.grid = QGridLayout()
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        root.addLayout(self.grid)

        actions = QGridLayout()
        actions.setContentsMargins(0, 12, 0, 0)
        actions.setHorizontalSpacing(16)
        actions.setVerticalSpacing(10)
        actions.setColumnStretch(0, 1)
        items = [
            (tr("Менеджер тем"), tr("Все темы списком: включить, редактировать, копировать, переименовать, удалить"), tr("Открыть"), self.open_manager),
            (tr("Редактор выбранной темы"), tr("Цвета, формы, шрифты и текстуры с живым предпросмотром"), tr("Редактировать"), lambda: self.edit(self.selected)),
            (tr("Создать свою тему"), tr("Копия стандартной со всеми цветами, дальше правишь в редакторе"), tr("Создать"), self.create),
            (tr("Импорт темы"), tr("Подключить тему из zip-архива"), tr("Импорт…"), self.import_zip),
            (tr("Экспорт темы"), tr("Сохранить выбранную тему в zip, чтобы поделиться"), tr("Экспорт…"), self.export_zip),
            (tr("Папка тем"), tr("Открыть папку themes в проводнике"), tr("Открыть"), self.open_folder),
            (tr("Перечитать с диска"), tr("Обновить список и заново прочитать включённую тему"), tr("Обновить"), self.refresh),
        ]
        for i, (title, desc, caption, callback) in enumerate(items):
            text = QVBoxLayout()
            text.setSpacing(0)
            text.addWidget(label(title, bold=True))
            text.addWidget(label(desc, dim=True, size=12))
            actions.addLayout(text, i, 0)
            actions.addWidget(button(caption, callback, width=150), i, 1)
        root.addLayout(actions)
        self.status = label(getattr(app, "theme_notice", ""), dim=True)  # итог прошлого действия: страница после смены темы строится заново
        app.theme_notice = ""
        root.addWidget(self.status)
        self.render()

    # --- карточки ---
    def card(self, text, pixmap=None):
        btn = QToolButton()
        btn.setFixedSize(CARD_W, CARD_H)
        btn.setText(text)
        if pixmap is not None:
            btn.setIcon(QIcon(pixmap))
            btn.setIconSize(QSize(PREVIEW, PREVIEW))
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextUnderIcon)
        else:
            btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        return btn

    def render(self):
        clear_layout(self.grid)
        self.cards = {}
        active = theme.current_name()
        themes = theme.list_themes()
        for i, (folder, title) in enumerate(themes):
            btn = self.card(("✓ " if folder == active else "") + short(title), theme_tools.preview(folder, PREVIEW))
            btn.clicked.connect(lambda _=False, f=folder: self.select(f))
            pencil = QToolButton(btn)           # ✎ в углу карточки: открыть редактор этой темы
            pencil.setText("✎")
            pencil.setFixedSize(26, 26)
            pencil.move(CARD_W - 30, 4)
            pencil.setCursor(Qt.CursorShape.PointingHandCursor)
            pencil.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            pencil.setToolTip(tr("Редактор темы"))
            pencil.clicked.connect(lambda _=False, f=folder: self.edit(f))
            self.grid.addWidget(btn, i // COLUMNS, i % COLUMNS)
            self.cards[folder] = btn
        plus = self.card(tr("＋\nДобавить тему"))
        plus.setStyleSheet(f"QToolButton {{ border: 2px solid {theme.color('tile_border')}; "
                           f"background: transparent; font-size: 14px; }}")
        plus.clicked.connect(self.add)
        self.grid.addWidget(plus, len(themes) // COLUMNS, len(themes) % COLUMNS)
        self.paint_selection()

    def paint_selection(self):
        base = (f"QToolButton {{ background-color: {theme.color('card_bg')}; color: {theme.color('ghost_text')}; "
                f"border-radius: 6px; border: {{w}}px solid {{c}}; }}"
                f"QToolButton:hover {{ background-color: {theme.color('card_hover')}; }}")
        for folder, btn in self.cards.items():
            if folder == self.selected:
                btn.setStyleSheet(base.replace("{w}", "3").replace("{c}", theme.color("select_border")))
            else:
                btn.setStyleSheet(base.replace("{w}", "0").replace("{c}", "transparent"))

    def problems_text(self, folder):
        """Замечания к теме (плохо читаемый текст, неверные значения): первые несколько строк для строки состояния."""
        found = theme.problems(folder)
        if not found:
            return ""
        shown = "\n".join("• " + line for line in found[:4])
        more = tr("\n…и ещё {n}", n=len(found) - 4) if len(found) > 4 else ""
        return tr("\nЗамечания к теме ({n}):\n", n=len(found)) + shown + more

    def title_of(self, folder):
        return next((t for f, t in theme.list_themes() if f == folder), folder)

    # --- действия ---
    def select(self, folder, notice=None):
        """Включает тему сразу. Страницу настроек при этом перестраивают заново, поэтому включаем чуть позже,
        когда текущий клик уже обработан, а итог оставляем для новой страницы в app.theme_notice."""
        sounds.play("theme_select")
        if folder == theme.current_name():
            self.status.setText(tr("Эта тема уже включена."))
            return
        self.selected = folder
        self.paint_selection()
        self.app.theme_notice = (notice or tr("Тема «{v}» включена.", v=self.title_of(folder))) + self.problems_text(folder)
        QTimer.singleShot(0, lambda: self.app.apply_theme(folder))

    def add(self):
        src = QFileDialog.getExistingDirectory(self.window(), tr("Папка темы (в ней лежит theme.json)"))
        if not src:
            return
        name, error = theme_tools.add_theme(src)
        if error:
            dialogs.error(self.window(), tr("Тема"), error)
            return
        theme_tools.clear_previews()
        self.render()
        self.select(name)

    def create(self):
        title, ok = QInputDialog.getText(self.window(), tr("Создать тему"), tr("Название новой темы:"))
        if not ok:
            return
        name, error = theme_tools.create_theme(title)
        if error:
            dialogs.error(self.window(), tr("Тема"), error)
            return
        theme_tools.clear_previews()
        self.render()
        self.select(name, tr(
            'Тема создана и включена: themes\\{name}. Открой в ней theme.json, поменяй нужное и нажми «Обновить»: '
            'изменения появятся сразу.', name=name))

    def import_zip(self):
        path, _ = QFileDialog.getOpenFileName(self.window(), tr("Тема из архива"), "", tr("Архив темы (*.zip)"))
        if not path:
            return
        name, error = theme_tools.import_theme(path)
        if error:
            dialogs.error(self.window(), tr("Тема"), error)
            return
        theme_tools.clear_previews()
        self.render()
        self.select(name, tr("Тема «{v}» импортирована и включена.", v=self.title_of(name)))

    def export_zip(self):
        folder = self.selected
        path, _ = QFileDialog.getSaveFileName(self.window(), tr("Сохранить тему в архив"), folder + ".zip", tr("Архив темы (*.zip)"))
        if not path:
            return
        error = theme_tools.export_theme(folder, path)
        if error:
            dialogs.error(self.window(), tr("Тема"), error)
        else:
            self.status.setText(tr("Тема «{v}» сохранена в архив.", v=self.title_of(folder)))

    def edit(self, folder):
        """Открывает редактор темы (для стандартной сначала предложит сделать копию)."""
        from theme_editor import edit_theme
        edit_theme(self.app, folder, self.window())

    def open_manager(self):
        from theme_manager import open_manager
        open_manager(self.app)

    def refresh(self):
        """Обновить список тем и заново прочитать включённую тему с диска (правки theme.json видны сразу)."""
        theme_tools.clear_previews()
        self.app.theme_notice = tr("Список обновлён, тема перечитана с диска.") + self.problems_text(theme.current_name())
        QTimer.singleShot(0, lambda: self.app.apply_theme(theme.current_name(), ask_recolor=False))

    def open_folder(self):
        try:
            open_folder(theme.THEMES_DIR)
        except (OSError, AttributeError) as e:
            dialogs.error(self.window(), tr("Тема"),
                          tr('Не удалось открыть папку:\n{THEMES_DIR}\n\n{e}', THEMES_DIR=theme.THEMES_DIR, e=e))
