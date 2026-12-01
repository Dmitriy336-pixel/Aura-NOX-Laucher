"""История буфера обмена для PySide6/PyQt.

Мониторинг через QTimer (polling), безопасно для GUI-потока.
API:
    start_monitoring(app)        — вызвать один раз при старте
    get_history()                — [(номер, краткий_текст, полный_текст), ...]
    remember_target()            — запомнить окно, активное до открытия командной строки
    paste(app, index)            — положить запись в буфер и вставить её в то окно (Ctrl+V)
"""
import ctypes
from ctypes import wintypes

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication

HISTORY_SIZE = 20
POLL_MS = 800
PASTE_DELAY_MS = 180   # пока командная строка закроется и система вернёт фокус
KEYS_DELAY_MS = 120    # пауза после возврата фокуса, перед нажатием Ctrl+V
VK_RETURN = 0x0D
ENTER_WAIT_MS = 40     # как часто проверять, отпущен ли Enter
ENTER_WAIT_TRIES = 25  # ≈ 1 секунда: дольше Enter не держат

_history: list[str] = []
_last_text: str = ""
_timer: object = None
_target = 0   # окно, куда вставляем: то, что было активным до командной строки


def _short(text, limit=80):
    text = text.replace("\n", " ").replace("\r", "")
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _poll():
    global _last_text, _history
    try:
        text = QApplication.clipboard().text()
    except Exception:
        text = ""
    if text and text != _last_text:
        _last_text = text
        if text in _history:
            _history.remove(text)
        _history.insert(0, text)
        if len(_history) > HISTORY_SIZE:
            _history.pop()


def start_monitoring(app):
    global _timer
    if _timer is not None:
        return
    _timer = QTimer()
    _timer.timeout.connect(_poll)
    _timer.start(POLL_MS)


def get_history():
    return [(i + 1, _short(t), t) for i, t in enumerate(_history)]


def remember_target():
    """Вызывается при открытии командной строки, пока активно ещё чужое окно: туда потом и вставим."""
    global _target
    try:
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = wintypes.HWND
        _target = user32.GetForegroundWindow() or 0
    except Exception:
        _target = 0


def _send_paste(tries=0):
    """Вернуть фокус окну, где человек работал, и нажать Ctrl+V."""
    try:
        import winapi
        if winapi.key_is_down(VK_RETURN) and tries < ENTER_WAIT_TRIES:
            # Enter, которым выполнили команду, ещё зажат: его повторы попали бы уже в окно, куда вставляем
            QTimer.singleShot(ENTER_WAIT_MS, lambda: _send_paste(tries + 1))
            return
        user32 = ctypes.windll.user32
        user32.IsWindow.argtypes = [wintypes.HWND]
        if _target and user32.IsWindow(_target):
            winapi.focus_window(_target)
        QTimer.singleShot(KEYS_DELAY_MS, lambda: winapi.send_combo("ctrl", "v"))
    except Exception:
        pass


def paste(app, index):
    """Положить запись в буфер и вставить её в прежнее окно.
    Ctrl+V нельзя слать сразу: командная строка ещё активна и поймала бы нажатие сама (вставка «только внутри
    приложения»), а пока выполняется команда, Qt не отвечает другим программам на запрос данных буфера."""
    if not 1 <= index <= len(_history):
        return False
    QApplication.clipboard().setText(_history[index - 1])
    QTimer.singleShot(PASTE_DELAY_MS, _send_paste)
    return True
