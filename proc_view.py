"""Встроенный диспетчер задач игрового хаба: что грузит процессор и съедает память. Включается в настройках хаба
(«Встроенный диспетчер»), по умолчанию нажатие на «Процессор» и «Память» открывает системный Диспетчер задач.

Список процессов собирается в отдельном потоке (опрос сотен процессов заметно дольше кадра), окно только показывает.
По умолчанию процессы сгруппированы по программе (десятки процессов браузера = одна строка), как в Диспетчере задач.
Завершить можно выбранную программу или процесс; системные процессы (perf_mode.PROTECTED) и сам лаунчер не трогаем."""
import os
import threading
import time

from PySide6.QtCore import QEvent, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (QAbstractItemView, QFrame, QHBoxLayout, QHeaderView, QLineEdit, QMenu, QTableWidget,
                               QTableWidgetItem, QVBoxLayout, QWidget)

import anim
import dialogs
import firstrun
import perf_mode
import proc_tools
import sounds
import theme
from i18n import tr
from ui_kit import Switch, button, label

REFRESH_MS = 2000
COL_NAME, COL_COUNT, COL_CPU, COL_MEM = range(4)
VALUE = int(Qt.ItemDataRole.UserRole)     # число для сортировки
KEY = VALUE + 1                           # ключ строки (имя программы или PID): по нему возвращаем выбор после обновления


def collect(prime=False):
    """[(pid, имя, cpu% или None, память в байтах)] по всем процессам. cpu считается долей от всех ядер, как в Диспетчере
    задач. prime=True: первый опрос, он только запоминает точку отсчёта процессорного времени, поэтому ждём и опрашиваем
    ещё раз. Работает в рабочем потоке."""
    ps = proc_tools._psutil()
    if ps is None:
        return [(pid, name, None, mem * 1024 * 1024) for pid, name, mem in proc_tools._tasklist() if pid != 0]
    cores = ps.cpu_count() or 1
    if prime:
        for p in ps.process_iter(["pid"]):
            try:
                p.cpu_percent(None)
            except (ps.NoSuchProcess, ps.AccessDenied):
                pass
        time.sleep(0.5)
    rows = []
    for p in ps.process_iter(["pid", "name"]):   # psutil хранит объекты процессов между вызовами: cpu_percent считает от прошлого
        try:
            pid = p.info["pid"]
            if pid == 0:   # «System Idle Process» — свободное время, а не нагрузка
                continue
            cpu = p.cpu_percent(None) / cores
            mem = p.memory_info().rss
            rows.append((pid, p.info["name"] or "?", cpu, mem))
        except (ps.NoSuchProcess, ps.AccessDenied):
            continue
    return rows


class Sampler(QObject):
    """Опрашивает процессы в рабочем потоке и присылает готовый список сигналом."""
    done = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._busy = False
        self._primed = False
        self._stopped = False

    def request(self):
        if self._busy or self._stopped:
            return
        self._busy = True
        prime = not self._primed
        self._primed = True
        threading.Thread(target=self._work, args=(prime,), daemon=True).start()

    def stop(self):
        self._stopped = True

    def _work(self, prime):
        try:
            rows = collect(prime)
        except Exception:  # noqa: BLE001  не вышло опросить: покажем пустой список, следующий опрос попробует снова
            rows = []
        self._busy = False
        if not self._stopped:
            try:
                self.done.emit(rows)
            except RuntimeError:   # окно уже закрыто
                pass


class NumItem(QTableWidgetItem):
    """Ячейка, которая сортируется по числу, а не по тексту («9 МБ» меньше «10 МБ»)."""

    def __lt__(self, other):
        a, b = self.data(VALUE), other.data(VALUE)
        if isinstance(a, (int, float)) and isinstance(b, (int, float)):
            return a < b
        return str(self.text()).lower() < str(other.text()).lower()


def fmt_mem(nbytes):
    mb = nbytes / (1024 * 1024)
    if mb >= 1024:
        return f"{mb / 1024:.1f} {tr('ГБ')}"
    return f"{mb:.0f} {tr('МБ')}"


class TaskManagerWindow(QWidget):
    """focus: "cpu" или "mem": по какому столбцу окно отсортировано при открытии."""

    def __init__(self, master, focus="cpu"):
        super().__init__(master, Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setProperty("window_root", True)
        self.setWindowTitle(tr("Диспетчер процессов"))
        self.resize(760, 580)
        self.setMinimumSize(520, 360)
        firstrun.apply_icon(self)
        self.rows = []          # последний полученный список процессов
        self.me = os.getpid()

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 16)
        lay.setSpacing(10)
        lay.addWidget(label(tr("ДИСПЕТЧЕР ПРОЦЕССОВ"), accent=True, bold=True, size=11))
        self.summary = label("", dim=True)
        lay.addWidget(self.summary)

        bar = QHBoxLayout()
        bar.setSpacing(12)
        self.filter = QLineEdit()
        self.filter.setPlaceholderText(tr("Найти программу"))
        self.filter.setClearButtonEnabled(True)
        self.filter.textChanged.connect(lambda _text: self.fill())
        bar.addWidget(self.filter, 1)
        self.group = Switch(tr("Группировать по программе"))
        self.group.setChecked(True)
        self.group.toggled.connect(lambda _v: self.fill())
        bar.addWidget(self.group, 0, Qt.AlignmentFlag.AlignVCenter)
        lay.addLayout(bar)

        self.table = QTableWidget(0, 4)
        self.table.setFrameShape(QFrame.Shape.NoFrame)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.verticalHeader().setVisible(False)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(False)
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.table.customContextMenuRequested.connect(self.on_menu)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_NAME, QHeaderView.ResizeMode.Stretch)
        for col, width in ((COL_COUNT, 96), (COL_CPU, 90), (COL_MEM, 120)):
            header.setSectionResizeMode(col, QHeaderView.ResizeMode.Fixed)
            self.table.setColumnWidth(col, width)
        header.setSortIndicatorShown(True)
        header.setHighlightSections(False)
        self.table.setSortingEnabled(True)
        anim.smooth_scroll(self.table)
        self.style_table()
        lay.addWidget(self.table, 1)
        self.set_headers()

        foot = QHBoxLayout()
        foot.addWidget(label(tr("Нагрузка процессора считается долей от всех ядер, как в Диспетчере задач."), dim=True), 1)
        self.kill_btn = button(tr("Завершить"), self.kill_selected, danger=True)
        self.kill_btn.setMinimumHeight(34)
        self.kill_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        foot.addWidget(self.kill_btn)
        lay.addLayout(foot)

        self.sort_by(COL_MEM if focus == "mem" else COL_CPU)

        self.sampler = Sampler(self)
        self.sampler.done.connect(self.on_rows)
        self.timer = QTimer(self)
        self.timer.setInterval(REFRESH_MS)
        self.timer.timeout.connect(self.sampler.request)
        self.sampler.request()
        self.timer.start()

    # --- вид ---
    def style_table(self):
        c = theme.color
        accent = QColor(c("accent"))
        # выбранная строка: заметная заливка акцентом и рамка сверху и снизу; цвет select_bg почти сливался с фоном
        fill = f"rgba({accent.red()}, {accent.green()}, {accent.blue()}, 70)"
        hover = f"rgba({accent.red()}, {accent.green()}, {accent.blue()}, 28)"
        selected = (f"background-color: {fill}; color: {c('text')}; "
                    f"border-top: 1px solid {c('accent')}; border-bottom: 1px solid {c('accent')};")
        self.table.setStyleSheet(
            f"QTableWidget {{ background-color: {c('card_bg')}; color: {c('text')}; border-radius: 10px; outline: 0; }}"
            f"QTableWidget::item {{ padding: 0 8px; border: none; }}"
            f"QTableWidget::item:hover {{ background-color: {hover}; }}"
            f"QTableWidget::item:selected, QTableWidget::item:selected:!active, "
            f"QTableWidget::item:selected:hover {{ {selected} }}"
            f"QHeaderView::section {{ background-color: {c('card_bg')}; color: {c('text_dim')}; border: none; "
            f"border-bottom: 1px solid {c('text_dim')}; padding: 6px 8px; font-weight: bold; }}")

    def set_headers(self):
        grouped = self.group.isChecked()
        self.table.setHorizontalHeaderLabels([tr("Программа"), tr("Процессов") if grouped else tr("PID"),
                                              tr("Процессор"), tr("Память")])

    def sort_by(self, column):
        self.table.horizontalHeader().setSortIndicator(column, Qt.SortOrder.DescendingOrder)

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() in (QEvent.Type.StyleChange, QEvent.Type.PaletteChange):
            self.style_table()

    # --- данные ---
    def on_rows(self, rows):
        self.rows = rows
        self.fill()

    def visible_rows(self):
        """Что показываем: по программам или по процессам, с фильтром. [(ключ, имя, число процессов или PID, cpu, память)]."""
        query = self.filter.text().strip().lower()
        out = []
        if self.group.isChecked():
            groups = {}
            for pid, name, cpu, mem in self.rows:
                g = groups.setdefault(name.lower(), [name, 0, None, 0])
                g[1] += 1
                if cpu is not None:
                    g[2] = (g[2] or 0.0) + cpu
                g[3] += mem
            for low, (name, count, cpu, mem) in groups.items():
                if not query or query in low:
                    out.append((low, name, count, cpu, mem))
        else:
            for pid, name, cpu, mem in self.rows:
                if not query or query in name.lower() or query == str(pid):
                    out.append((pid, name, pid, cpu, mem))
        return out

    def fill(self):
        """Заполнить таблицу, сохранив выбранную строку и положение прокрутки."""
        table = self.table
        grouped = self.group.isChecked()
        self.set_headers()
        selected = self.selected_key()
        scroll = table.verticalScrollBar().value()
        rows = self.visible_rows()
        table.setUpdatesEnabled(False)
        table.setSortingEnabled(False)
        table.setRowCount(len(rows))
        hot, warm = QColor(theme.color("error")), QColor(theme.color("accent"))
        for r, (key, name, count, cpu, mem) in enumerate(rows):
            cells = (
                (name, name.lower(), Qt.AlignmentFlag.AlignLeft),
                (str(count), count, Qt.AlignmentFlag.AlignRight),
                ("—" if cpu is None else f"{cpu:.1f}%", -1.0 if cpu is None else cpu, Qt.AlignmentFlag.AlignRight),
                (fmt_mem(mem), mem, Qt.AlignmentFlag.AlignRight),
            )
            for col, (text, value, align) in enumerate(cells):
                item = NumItem(text)
                item.setData(VALUE, value)
                item.setData(KEY, key)
                item.setTextAlignment(align | Qt.AlignmentFlag.AlignVCenter)
                if col == COL_CPU and cpu is not None and cpu >= 50:
                    item.setForeground(hot)
                elif col == COL_CPU and cpu is not None and cpu >= 15:
                    item.setForeground(warm)
                elif col == COL_MEM and mem >= 2 * 1024 ** 3:
                    item.setForeground(hot)
                elif col == COL_MEM and mem >= 800 * 1024 ** 2:
                    item.setForeground(warm)
                table.setItem(r, col, item)
        table.setSortingEnabled(True)   # заново сортирует по выбранному столбцу
        table.setUpdatesEnabled(True)
        if selected is not None:
            for r in range(table.rowCount()):
                if table.item(r, 0).data(KEY) == selected:
                    table.selectRow(r)
                    break
        table.verticalScrollBar().setValue(scroll)
        total = sum(mem for _p, _n, _c, mem in self.rows)
        cpu_all = sum(c for _p, _n, c, _m in self.rows if c is not None)
        self.summary.setText(tr("Процессов: {n}. Нагрузка процессора: {c:.0f}%. Занято памяти процессами: {m}.",
                                n=len(self.rows), c=min(100.0, cpu_all), m=fmt_mem(total)))

    def selected_item(self):
        """Первая ячейка выбранной строки или None."""
        rows = self.table.selectionModel().selectedRows()
        row = rows[0].row() if rows else self.table.currentRow()
        return self.table.item(row, 0) if row >= 0 else None

    def selected_key(self):
        item = self.selected_item()
        return item.data(KEY) if item is not None else None

    def selected_name(self):
        item = self.selected_item()
        return item.text() if item is not None else None

    # --- действия ---
    def on_menu(self, pos):
        item = self.table.itemAt(pos)
        if item is None:
            return
        self.table.selectRow(item.row())
        menu = QMenu(self)
        stop = menu.addAction(tr("Завершить"))
        if menu.exec(self.table.viewport().mapToGlobal(pos)) is stop:
            self.kill_selected()

    def kill_selected(self):
        name, key = self.selected_name(), self.selected_key()
        if name is None:
            dialogs.info(self, tr("Диспетчер процессов"), tr("Выбери программу в списке."))
            return
        if perf_mode.is_protected(name) or (not self.group.isChecked() and key == self.me):
            dialogs.warning(self, tr("Диспетчер процессов"),
                            tr("«{v}» закрывать нельзя: без неё Windows или сам лаунчер перестанут работать как надо",
                               v=name))
            return
        grouped = self.group.isChecked()
        what = tr("Завершить все процессы «{v}»?", v=name) if grouped else tr("Завершить процесс «{v}» (PID {p})?", v=name, p=key)
        if not dialogs.ask(self, tr("Диспетчер процессов"),
                           what + "\n\n" + tr("Закрытие принудительное: несохранённые данные пропадут.")):
            return
        if grouped:
            count, error = proc_tools.kill_by_name(name)
            ok = bool(count)
        else:
            ok, error = proc_tools.kill_by_pid(key)
        if ok:
            sounds.play("tile_delete")
        elif error:
            dialogs.error(self, tr("Диспетчер процессов"), tr("Не удалось завершить «{v}»: {e}", v=name, e=error))
        QTimer.singleShot(400, self.sampler.request)

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        if event.key() == Qt.Key.Key_Delete:
            self.kill_selected()
            return
        super().keyPressEvent(event)

    def closeEvent(self, event):
        self.timer.stop()
        self.sampler.stop()
        super().closeEvent(event)
