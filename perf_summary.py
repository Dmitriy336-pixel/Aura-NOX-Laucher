"""Окно итога после выключения режима производительности и плашка для горячей клавиши. Логики режима здесь нет.

SummaryWindow: что режим сделал (схема питания и уведомления вернулись, сколько проработал, во что играли) и список
программ, которые он закрыл. У каждой программы кнопка «Вернуть» (запустить её одну) и крестик (не возвращать:
остаётся в списке остальным). Внизу «Вернуть все» и «Не возвращать». Если закрытых программ не было, окно только
показывает итог. Esc закрывает окно, то есть отказывается возвращать оставшееся.

Toast: короткая плашка внизу экрана («Режим производительности включён»), когда режим переключили горячей клавишей
и окна на экране нет."""
from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation
from PySide6.QtGui import QColor, QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import (QDialog, QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget)

import anim
import firstrun
import perf_mode
import playtime
import sounds
import theme
from i18n import tr
from ui_kit import button, label

WIDTH = 560
MAX_LIST_HEIGHT = 260        # выше список программ прокручивается
LAUNCH_GAP_MS = 350          # пауза между запусками при «Вернуть все»: чтобы не запускать всё одновременно


def rgba(color, alpha):
    c = QColor(color)
    c.setAlpha(max(0, min(255, int(alpha))))
    return c


class ElidedText(QLabel):
    """Строка в одну строку: не влезает, посередине «…» (длинные пути)."""

    def __init__(self, text="", bold=False, dim=False):
        super().__init__("")
        if dim:
            self.setProperty("dim", True)
        if bold:
            self.setStyleSheet("font-weight: bold;")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self._full = ""
        self.set_full(text)

    def set_full(self, text):
        self._full = text
        self.setToolTip(text)
        self._elide()

    def _elide(self):
        self.setText(self.fontMetrics().elidedText(self._full, Qt.TextElideMode.ElideMiddle, max(10, self.width())))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._elide()


class CrossButton(QWidget):
    """Крестик «не возвращать эту программу»: круглая кнопка, при наведении краснеет."""
    SIZE = 28

    def __init__(self, on_click):
        super().__init__()
        self._click, self._hover = on_click, False
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def event(self, event):
        kind = event.type()
        if kind == QEvent.Type.HoverEnter:
            self._hover = True
            self.update()
        elif kind == QEvent.Type.HoverLeave:
            self._hover = False
            self.update()
        return super().event(event)

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self._click()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        error = QColor(theme.color("error"))
        if self._hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(rgba(error, 60))
            p.drawEllipse(QRectF(self.rect()).adjusted(2, 2, -2, -2))
        p.setPen(QPen(error if self._hover else QColor(theme.color("text_dim")), 1.8,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c, d = QPointF(self.width() / 2, self.height() / 2), 4.5
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))


class FactRow(QWidget):
    """Одна строка итога: значок и текст («⚡  Схема питания возвращена»)."""

    def __init__(self, glyph, text):
        super().__init__()
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 0, 2, 0)
        lay.setSpacing(12)
        mark = QLabel(glyph)
        mark.setFixedWidth(24)
        mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        mark.setStyleSheet(f"color: {theme.color('accent')}; font-size: 16px;")
        lay.addWidget(mark)
        body = label(text)
        lay.addWidget(body, 1)


class AppRow(QFrame):
    """Закрытая программа: имя, путь, «Вернуть» и крестик."""

    def __init__(self, entry, on_restore, on_drop):
        super().__init__()
        self.entry = entry
        self.setProperty("card", True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(14, 8, 8, 8)
        lay.setSpacing(10)
        texts = QVBoxLayout()
        texts.setSpacing(1)
        self.title = ElidedText(entry["name"], bold=True)
        self.sub = ElidedText(entry.get("path") or tr("Путь к программе неизвестен: вернуть её отсюда нельзя"), dim=True)
        texts.addWidget(self.title)
        texts.addWidget(self.sub)
        lay.addLayout(texts, 1)
        self.restore_btn = button(tr("Вернуть"), lambda: on_restore(self), compact=True)
        self.restore_btn.setEnabled(bool(entry.get("path")))
        self.restore_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        lay.addWidget(self.restore_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        self.cross = CrossButton(lambda: on_drop(self))
        self.cross.setToolTip(tr("Не возвращать эту программу"))
        lay.addWidget(self.cross, 0, Qt.AlignmentFlag.AlignVCenter)

    def show_error(self, text):
        self.sub.set_full(text)
        self.sub.setStyleSheet(f"color: {theme.color('error')};")


class SummaryWindow(QDialog):
    """Итог выключения режима. summary: словарь из App.make_perf_summary. show_summary: показывать ли блок итога."""

    def __init__(self, app, summary, show_summary=True):
        super().__init__(None, Qt.WindowType.Dialog | Qt.WindowType.WindowStaysOnTopHint)
        self.app = app
        self.setWindowTitle(tr("Режим производительности выключен"))
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumWidth(WIDTH)
        firstrun.apply_icon(self)
        self.rows = []
        self.queue = []          # строки, которые «Вернуть все» запускает по очереди
        self.restored = 0

        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 20, 24, 18)
        lay.setSpacing(12)
        lay.addWidget(label(tr("РЕЖИМ ВЫКЛЮЧЕН"), accent=True, bold=True, size=11))

        facts = self.facts(summary) if show_summary else []
        if facts:
            box = QFrame()
            box.setProperty("card", True)
            inner = QVBoxLayout(box)
            inner.setContentsMargins(16, 14, 16, 14)
            inner.setSpacing(8)
            for glyph, text in facts:
                inner.addWidget(FactRow(glyph, text))
            lay.addWidget(box)

        self.apps_box = QWidget()
        apps_lay = QVBoxLayout(self.apps_box)
        apps_lay.setContentsMargins(0, 0, 0, 0)
        apps_lay.setSpacing(8)
        self.apps_title = label("", bold=True)
        apps_lay.addWidget(self.apps_title)
        self.apps_hint = label(tr("Крестик убирает программу из списка: она не вернётся. Остальные можно вернуть "
                                  "по одной или все сразу."), dim=True)
        apps_lay.addWidget(self.apps_hint)
        holder = QWidget()
        self.list_lay = QVBoxLayout(holder)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.setSpacing(6)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setFrameShape(QFrame.Shape.NoFrame)
        self.scroll.setWidget(holder)
        anim.smooth_scroll(self.scroll)
        apps_lay.addWidget(self.scroll)
        lay.addWidget(self.apps_box)

        self.note = label("", dim=True)
        self.note.hide()
        lay.addWidget(self.note)

        self.footer = QHBoxLayout()
        self.footer.setSpacing(10)
        self.footer.addStretch(1)
        self.decline_btn = button(tr("Не возвращать"), self.decline, ghost=True)
        self.all_btn = button(tr("Вернуть все"), self.restore_all)
        self.close_btn = button(tr("Закрыть"), self.close)
        for btn in (self.decline_btn, self.all_btn, self.close_btn):
            btn.setMinimumHeight(34)
            self.footer.addWidget(btn)
        lay.addLayout(self.footer)

        running = perf_mode.running_names([e["name"] for e in summary["closed"]]) if summary["closed"] else set()
        self.skipped = []
        for entry in summary["closed"]:
            if entry["name"].lower() in running:   # её уже успели запустить сами: возвращать нечего
                self.skipped.append(entry["name"])
                continue
            self.add_row(entry)
        self.update_state()

    # --- содержимое ---
    def facts(self, summary):
        rows = []
        if summary.get("power"):
            rows.append(("⚡", tr("Схема питания возвращена")))
        if summary.get("dnd"):
            rows.append(("☾", tr("Уведомления Windows возвращены")))
        closed = len(summary.get("closed") or [])
        if closed:
            rows.append(("■", tr("Закрыто программ: {n}", n=closed)))
        if summary.get("failed"):
            rows.append(("!", tr("Не удалось закрыть: {v}", v=", ".join(summary["failed"]))))
        if summary.get("boosted"):
            rows.append(("▲", tr("Приоритет поднят у процессов: {n}", n=summary["boosted"])))
        for name, seconds in summary.get("games") or []:
            rows.append(("▶", tr("{v}: играл {t}", v=name, t=playtime.format_duration(seconds))))
        if summary.get("duration"):
            rows.append(("⏱", tr("Режим проработал {t}", t=playtime.format_duration(summary["duration"]))))
        return rows

    def add_row(self, entry):
        row = AppRow(entry, self.restore_one, self.drop_row)
        self.rows.append(row)
        self.list_lay.addWidget(row)

    def update_state(self):
        """Подписи и кнопки по тому, сколько программ осталось в списке."""
        left = len(self.rows)
        self.apps_box.setVisible(left > 0)
        self.decline_btn.setVisible(left > 0)
        self.all_btn.setVisible(left > 0)
        self.close_btn.setVisible(left == 0)
        self.all_btn.setEnabled(any(r.entry.get("path") for r in self.rows) and not self.queue)
        if left:
            self.apps_title.setText(tr("Режим закрывал эти программы. Вернуть их?"))
            self.list_lay.invalidate()
            height = min(MAX_LIST_HEIGHT, 6 + sum(r.sizeHint().height() + 6 for r in self.rows))
            self.scroll.setFixedHeight(height)
        if self.skipped and left == 0 and not self.restored:
            self.say(tr("Уже запущено снова: {v}", v=", ".join(self.skipped)))
        self.adjustSize()

    def say(self, text):
        self.note.setText(text)
        self.note.setVisible(bool(text))

    # --- действия ---
    def drop_row(self, row):
        """Крестик: не возвращать эту программу."""
        if row in self.rows:
            self.rows.remove(row)
        if row in self.queue:
            self.queue.remove(row)
        row.hide()
        row.setParent(None)
        row.deleteLater()
        sounds.play("tile_delete")
        self.update_state()

    def launch(self, row):
        """Запустить одну программу. Возвращает True, если получилось (иначе у строки появится причина)."""
        name = row.entry["name"]
        if name.lower() in perf_mode.running_names([name]):
            return True   # уже запущена: считаем возвращённой
        try:
            perf_mode.launch_program(row.entry.get("path") or "")
            return True
        except FileNotFoundError:
            row.show_error(tr("Файл не найден: программу, возможно, удалили или обновили"))
        except OSError as error:
            row.show_error(tr("Не удалось запустить: {e}", e=error))
        return False

    def restore_one(self, row):
        if row not in self.rows:
            return
        if self.launch(row):
            self.restored += 1
            sounds.play("launch")
            self.say(tr("Возвращена: {v}", v=row.entry["name"]))
            if row in self.rows:
                self.rows.remove(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()
            self.update_state()
            self.finish_if_done()

    def restore_all(self):
        """Запускает по одной с короткой паузой: десяток программ разом заметно тормозят компьютер."""
        self.queue = [r for r in self.rows if r.entry.get("path")]
        if not self.queue:
            return
        self.all_btn.setEnabled(False)
        self.decline_btn.setEnabled(False)
        for row in self.rows:
            row.restore_btn.setEnabled(False)
            row.cross.setEnabled(False)
        sounds.play("launch")
        self.next_in_queue()

    def next_in_queue(self):
        if not self.queue:
            self.after_queue()
            return
        row = self.queue.pop(0)
        if row in self.rows and self.launch(row):
            self.restored += 1
            self.rows.remove(row)
            row.hide()
            row.setParent(None)
            row.deleteLater()
        QTimer.singleShot(LAUNCH_GAP_MS, self.next_in_queue)

    def after_queue(self):
        self.decline_btn.setEnabled(True)
        for row in self.rows:
            row.cross.setEnabled(True)
            row.restore_btn.setEnabled(bool(row.entry.get("path")))
        if self.rows:   # часть не запустилась: остаются в списке с причиной
            self.say(tr("Возвращено: {n}. Остальные не запустились.", n=self.restored))
        else:
            self.say(tr("Возвращено: {n}", n=self.restored))
        self.update_state()
        self.finish_if_done()

    def finish_if_done(self):
        """Всё вернули: окну больше нечего показывать. Итог остаётся на виду пару секунд, потом окно закрывается само."""
        if not self.rows and not self.queue:
            QTimer.singleShot(1800, self.close)

    def decline(self):
        """«Не возвращать»: оставшиеся программы остаются закрытыми."""
        sounds.play("nav")
        self.close()

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self.close()
            return
        super().keyPressEvent(event)

    def show_centered(self):
        """Встаёт по центру окна режима, если оно открыто, иначе главного окна, иначе экрана."""
        self.adjustSize()
        target = None
        for owner in (getattr(self.app, "perf_window", None), self.app):
            try:
                if owner is not None and owner.isVisible():
                    target = owner.frameGeometry().center()
                    break
            except RuntimeError:
                continue
        if target is None:
            screen = QGuiApplication.primaryScreen().availableGeometry()
            target = screen.center()
        self.show()
        self.move(target.x() - self.width() // 2, target.y() - self.height() // 2)
        self.raise_()
        self.activateWindow()


class Toast(QWidget):
    """Плашка внизу экрана на пару секунд: не берёт фокус и не ловит мышь (клики проходят сквозь неё)."""
    SHOW_MS = 2400

    def __init__(self):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint
                         | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.title, self.sub, self.ok = "", "", True
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._fade_out)
        self._fade = QVariantAnimation(self)
        self._fade.valueChanged.connect(lambda v: self.setWindowOpacity(float(v)))
        self._fade.finished.connect(self._after_fade)
        self._hiding = False

    def _fonts(self):
        big, small = self.font(), self.font()
        big.setPixelSize(16)
        big.setBold(True)
        small.setPixelSize(12)
        return big, small

    def sizeHint(self):
        big, small = self._fonts()
        w = QFontMetrics(big).horizontalAdvance(self.title)
        if self.sub:
            w = max(w, QFontMetrics(small).horizontalAdvance(self.sub))
        return QSize(min(720, w + 96), 76 if self.sub else 60)

    def show_text(self, title, sub="", ok=True):
        self.title, self.sub, self.ok = title, sub, ok
        self.setFixedSize(self.sizeHint())
        screen = QGuiApplication.primaryScreen().availableGeometry()
        self.move(screen.x() + (screen.width() - self.width()) // 2, screen.bottom() - self.height() - 48)
        self._fade.stop()
        self._hiding = False
        self.setWindowOpacity(1.0)
        self.show()
        self.raise_()
        self.update()
        self._timer.start(self.SHOW_MS)

    def _fade_out(self):
        ms = anim.duration(260)
        if ms <= 0:
            self.hide()
            return
        self._hiding = True
        self._fade.setDuration(ms)
        self._fade.setStartValue(1.0)
        self._fade.setEndValue(0.0)
        self._fade.start()

    def _after_fade(self):
        if self._hiding:
            self.hide()
            self.setWindowOpacity(1.0)
            self._hiding = False

    def paintEvent(self, _event):
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
        accent = QColor(theme.color("active" if self.ok else "error"))
        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        p.setPen(QPen(rgba(accent, 200), 1.5))
        p.setBrush(rgba(QColor(theme.color("card_bg")), 245))
        p.drawRoundedRect(rect, 16, 16)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(accent)
        p.drawEllipse(QPointF(30, self.height() / 2), 6, 6)
        big, small = self._fonts()
        p.setPen(QColor(theme.color("text")))
        p.setFont(big)
        top = 10 if self.sub else 0
        p.drawText(QRectF(52, top, self.width() - 64, 40 if self.sub else self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.title)
        if self.sub:
            p.setPen(QColor(theme.color("text_dim")))
            p.setFont(small)
            p.drawText(QRectF(52, 40, self.width() - 64, 26), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                       p.fontMetrics().elidedText(self.sub, Qt.TextElideMode.ElideRight, int(self.width() - 64)))
