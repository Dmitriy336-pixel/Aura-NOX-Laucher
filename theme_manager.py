"""Менеджер тем: отдельное окно с карточками всех тем (превью, статус) и действиями над ними (включить, редактировать, копировать,
переименовать, экспортировать, удалить). Открывается кнопкой на странице «Темы» в настройках."""
import os

from PySide6.QtCore import QTimer, Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import (QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QMenu, QPushButton,
                               QScrollArea, QVBoxLayout, QWidget)

import dialogs
import sounds
import theme
import theme_tools
from i18n import tr
from theme_editor import EDITOR_QSS, edit_theme, make_button, text_label
from ui_kit import open_folder

MENU_QSS = """
ThemeManager { background: #14161a; }
QScrollArea > QWidget { background: transparent; }
QMenu { background: #1d2026; border: 1px solid #343944; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 8px 22px; border-radius: 6px; color: #e8eaf0; }
QMenu::item:selected { background: #3d7bff; color: #ffffff; }
QMenu::separator { height: 1px; background: #343944; margin: 6px 8px; }
#badge { border-radius: 8px; padding: 2px 9px; font-size: 11px; font-weight: bold; }
#badge[tone="current"] { background: #1e3a6e; color: #9cc2ff; border: 1px solid #3d7bff; }
#badge[tone="own"] { background: #17382b; color: #6fe0a8; border: 1px solid #2f8f65; }
#badge[tone="builtin"] { background: #2a2e38; color: #aab1c0; border: 1px solid #434958; }
#themename { font-size: 14px; font-weight: bold; }
#tcard { background: #1d2026; border: 1px solid #2c313b; border-radius: 12px; }
#tcard:hover { border: 1px solid #434b5a; }
#tcard[active="true"] { border: 1px solid #3d7bff; }
#tdiv { background: #2c313b; border: none; }
QPushButton[kind="cardact"] { background: transparent; border: none; border-radius: 0; padding: 10px 4px; color: #aab1c0; }
QPushButton[kind="cardact"]:hover { color: #ffffff; background: transparent; }
QPushButton[kind="cardact"]:disabled { color: #6fa4ff; background: transparent; }
QPushButton#addcard { background: transparent; border: 1px dashed #4a5060; border-radius: 12px; color: #8ab4ff; font-size: 14px; }
QPushButton#addcard:hover { border-color: #3d7bff; background: #1b2233; color: #ffffff; }
"""

CARD_W = 232             # ширина карточки темы
CARD_GAP = 16            # промежуток между карточками
PREV_W, PREV_H = CARD_W - 24, 124   # размер превью внутри карточки


class ThemeManager(QWidget):
    def __init__(self, app):
        super().__init__(None)
        self.app = app
        self.FADE_IN = True
        self.cards = []            # карточки тем и в конце «Новая тема»
        self.cols = 0              # сколько карточек в ряду сейчас
        self.setWindowTitle(tr("Менеджер тем"))
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)   # без этого фон окна из стиля не рисуется и видно светлый системный
        self.setStyleSheet(EDITOR_QSS + MENU_QSS)
        self.setMinimumSize(CARD_W + 80, 520)
        host = app.geometry()                      # размер и место как у главного окна
        self.resize(max(host.width(), 720), max(host.height(), 520))
        self.move(host.x(), host.y())

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(12)
        head = QFrame()
        head.setObjectName("card")
        bar = QHBoxLayout(head)
        bar.setContentsMargins(18, 14, 18, 14)
        bar.setSpacing(12)
        title = QLabel(tr("Темы"))
        title.setObjectName("heading")
        bar.addWidget(title)
        self.count = text_label("", "dim", False)
        bar.addWidget(self.count)
        bar.addStretch(1)
        bar.addWidget(make_button(tr("Папка тем"), self.open_folder, "ghost"))
        bar.addWidget(make_button(tr("Импорт…"), self.import_zip))
        bar.addWidget(make_button(tr("＋ Создать тему"), self.create, "primary"))
        root.addWidget(head)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.scroll.viewport().setAutoFillBackground(False)   # под карточками тот же тёмный фон окна, а не светлый цвет палитры
        host_widget = QWidget()
        host_widget.setObjectName("host")
        self.grid = QGridLayout(host_widget)
        self.grid.setContentsMargins(0, 4, 6, 4)
        self.grid.setHorizontalSpacing(CARD_GAP)
        self.grid.setVerticalSpacing(CARD_GAP)
        self.scroll.setWidget(host_widget)
        root.addWidget(self.scroll, 1)
        self.status = text_label("", "dim")
        root.addWidget(self.status)
        self.relayout_timer = QTimer(self)
        self.relayout_timer.setSingleShot(True)
        self.relayout_timer.setInterval(40)
        self.relayout_timer.timeout.connect(self.place_cards)
        self.render()

    # --- сетка карточек ---
    def render(self):
        """Пересоздаёт карточки всех тем и карточку «Новая тема»."""
        for card in self.cards:
            self.grid.removeWidget(card)
            card.deleteLater()
        self.cards = []
        active = theme.current_name()
        themes = theme.list_themes()
        for folder, title in themes:
            self.cards.append(self.card(folder, title, folder == active))
        height = max(card.sizeHint().height() for card in self.cards)
        for card in self.cards:
            card.setFixedHeight(height)
        add = QPushButton(tr("＋  Новая тема"))
        add.setObjectName("addcard")
        add.setCursor(Qt.CursorShape.PointingHandCursor)
        add.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        add.setFixedSize(CARD_W, height)
        add.clicked.connect(lambda _=False: self.create())
        self.cards.append(add)
        self.count.setText(tr("всего: {n}", n=len(themes)))
        self.cols = 0
        self.place_cards()

    def place_cards(self):
        """Раскладывает карточки по сетке: столько в ряд, сколько влезает по ширине окна."""
        width = self.scroll.viewport().width() - 6
        cols = max(1, (width + CARD_GAP) // (CARD_W + CARD_GAP))
        if cols == self.cols and self.grid.count() == len(self.cards):
            return
        self.cols = cols
        for card in self.cards:
            self.grid.removeWidget(card)
        for i, card in enumerate(self.cards):
            self.grid.addWidget(card, i // cols, i % cols, Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
            card.show()
        rows = (len(self.cards) + cols - 1) // cols
        for c in range(max(self.grid.columnCount(), cols + 1)):   # лишнее место уходит в пустые столбец и строку справа и снизу
            self.grid.setColumnStretch(c, 1 if c == cols else 0)
        for r in range(max(self.grid.rowCount(), rows + 1)):
            self.grid.setRowStretch(r, 1 if r == rows else 0)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.relayout_timer.start()

    def card(self, folder, title, active):
        """Карточка темы: название и значок, превью, ряд действий (изменить, включить, ещё)."""
        card = QFrame()
        card.setObjectName("tcard")
        card.setProperty("active", active)
        card.setFixedWidth(CARD_W)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 12, 12, 0)
        lay.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(8)
        name = QLabel(QFontMetrics(card.font()).elidedText(title, Qt.TextElideMode.ElideRight, CARD_W - 24 - 90))
        name.setObjectName("themename")
        name.setToolTip(title if folder == theme.DEFAULT_NAME else f"{title}\nthemes\\{folder}")
        top.addWidget(name, 1)
        if active:
            tone, text = "current", tr("Включена")
        elif folder == theme.DEFAULT_NAME:
            tone, text = "builtin", tr("Встроенная")
        else:
            tone, text = "own", tr("Своя")
        badge = QLabel(text)
        badge.setObjectName("badge")
        badge.setProperty("tone", tone)
        top.addWidget(badge)
        lay.addLayout(top)

        pic = QLabel()
        pic.setFixedSize(PREV_W, PREV_H)
        pic.setPixmap(theme_tools.card_preview(folder, PREV_W, PREV_H))
        pic.setCursor(Qt.CursorShape.PointingHandCursor)
        pic.setToolTip(tr("Двойной щелчок: редактировать"))
        pic.mouseDoubleClickEvent = lambda _e, f=folder: self.edit(f)
        lay.addWidget(pic)

        div = QFrame()
        div.setObjectName("tdiv")
        div.setFixedHeight(1)
        lay.addWidget(div)

        acts = QHBoxLayout()
        acts.setContentsMargins(0, 0, 0, 0)
        acts.setSpacing(0)
        edit = make_button(tr("Изменить"), lambda f=folder: self.edit(f), "cardact")
        use = make_button(tr("Включена") if active else tr("Включить"), lambda f=folder: self.activate(f), "cardact")
        use.setEnabled(not active)
        more = make_button(tr("Ещё ▾"), None, "cardact")
        more.clicked.connect(lambda _=False, f=folder, t=title, a=active, b=more: self.menu(b, f, t, a))
        for i, btn in enumerate((edit, use, more)):
            if i:
                sep = QFrame()
                sep.setObjectName("tdiv")
                sep.setFixedWidth(1)
                sep.setFixedHeight(22)
                acts.addWidget(sep, 0, Qt.AlignmentFlag.AlignVCenter)
            acts.addWidget(btn, 1)
        lay.addLayout(acts)
        return card

    def menu(self, button, folder, title, active):
        menu = QMenu(self)
        menu.addAction(tr("Копировать"), lambda: self.copy(folder, title))
        if folder != theme.DEFAULT_NAME:
            menu.addAction(tr("Переименовать…"), lambda: self.rename(folder, title))
            menu.addAction(tr("Экспорт в zip…"), lambda: self.export(folder))
            menu.addSeparator()
            menu.addAction(tr("Удалить"), lambda: self.delete(folder, title, active))
        menu.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def changed(self, message=""):
        theme_tools.clear_previews()
        self.status.setText(message)
        self.render()
        QTimer.singleShot(0, self.app.refresh_settings_window)   # карточки на странице настроек тоже обновятся

    # --- действия ---
    def activate(self, folder):
        sounds.play("theme_select")
        self.app.theme_notice = tr("Тема «{v}» включена.", v=self.title_of(folder))
        QTimer.singleShot(0, lambda: (self.app.apply_theme(folder), self.render()))

    def title_of(self, folder):
        return next((t for f, t in theme.list_themes() if f == folder), folder)

    def edit(self, folder):
        edit_theme(self.app, folder, self)
        self.render()

    def create(self):
        title, ok = QInputDialog.getText(self, tr("Создать тему"), tr("Название новой темы:"))
        if not ok:
            return
        name, error = theme_tools.create_theme(title)
        if error:
            dialogs.error(self, tr("Тема"), error)
            return
        self.changed(tr("Тема «{v}» создана.", v=title.strip()))
        edit_theme(self.app, name, self)

    def copy(self, folder, title):
        name, error = theme_tools.copy_theme(folder, title)
        if error:
            dialogs.error(self, tr("Тема"), error)
            return
        self.changed(tr("Создана копия: «{v}».", v=self.title_of(name)))

    def rename(self, folder, title):
        new, ok = QInputDialog.getText(self, tr("Переименовать тему"), tr("Новое название:"), text=title)
        if not ok or not new.strip() or new.strip() == title:
            return
        error = theme_tools.rename_theme(folder, new)
        if error:
            dialogs.error(self, tr("Тема"), error)
            return
        self.changed(tr("Тема переименована."))

    def delete(self, folder, title, active):
        editor = getattr(self.app, "theme_editor", None)
        try:
            if editor is not None and editor.folder == folder:
                dialogs.error(self, tr("Тема"), tr("Эта тема сейчас открыта в редакторе. Закрой его и повтори."))
                return
        except RuntimeError:
            pass
        if active:
            dialogs.error(self, tr("Тема"), tr("Эта тема сейчас включена. Включи другую и повтори."))
            return
        if not dialogs.ask(self, tr("Удалить тему"), tr("Удалить тему «{v}» вместе со всеми её файлами? Это нельзя отменить.", v=title)):
            return
        error = theme_tools.delete_theme(folder)
        if error:
            dialogs.error(self, tr("Тема"), error)
            return
        self.changed(tr("Тема «{v}» удалена.", v=title))

    def export(self, folder):
        path, _ = QFileDialog.getSaveFileName(self, tr("Сохранить тему в архив"), folder + ".zip", tr("Архив темы (*.zip)"))
        if not path:
            return
        error = theme_tools.export_theme(folder, path)
        if error:
            dialogs.error(self, tr("Тема"), error)
        else:
            self.status.setText(tr("Тема «{v}» сохранена в архив.", v=self.title_of(folder)))

    def import_zip(self):
        path, _ = QFileDialog.getOpenFileName(self, tr("Тема из архива"), "", tr("Архив темы (*.zip)"))
        if not path:
            return
        name, error = theme_tools.import_theme(path)
        if error:
            dialogs.error(self, tr("Тема"), error)
            return
        self.changed(tr("Тема «{v}» импортирована.", v=self.title_of(name)))

    def open_folder(self):
        try:
            open_folder(theme.THEMES_DIR)
        except (OSError, AttributeError) as e:
            dialogs.error(self, tr("Тема"), tr('Не удалось открыть папку:\n{THEMES_DIR}\n\n{e}', THEMES_DIR=theme.THEMES_DIR, e=e))


def open_manager(app):
    """Показывает менеджер тем (одно окно на программу)."""
    old = getattr(app, "theme_manager", None)
    if old is not None:
        try:
            old.render()
            old.show()
            old.raise_()
            old.activateWindow()
            return old
        except RuntimeError:
            pass
    window = ThemeManager(app)
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    app.theme_manager = window
    window.show()
    return window
