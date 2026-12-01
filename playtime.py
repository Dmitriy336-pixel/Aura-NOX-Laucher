"""Время в играх: сколько и когда играли. Окон и Qt здесь нет.

Лаунчер и так видит, когда процесс игры запущен (perf_mode.running_names). App раз в несколько секунд зовёт tick():
каждой запущенной игре из библиотеки добавляются прошедшие секунды. Данные лежат в settings["perf_playtime"]:
    {ключ игры: {"days": {"2026-11-29": секунды}, "last": время последнего замера, "total": секунды всего}}
Ключ игры — имя её .exe в нижнем регистре (exe_key). Дни старше KEEP_DAYS стираются, общий итог остаётся.
Всё считается по времени компьютера; перевод часов назад или сон ноутбука одним замером не засчитываются
(один шаг не длиннее MAX_STEP секунд)."""
import datetime
import time

import perf_mode
from i18n import tr

KEY = "perf_playtime"
KEEP_DAYS = 60       # столько дней истории хранится
MAX_STEP = 60.0      # дольше этого между замерами не засчитываем: компьютер спал или часы переводили


def exe_key(exe):
    """Ключ игры: game и game.exe — одна и та же."""
    low = perf_mode.normalize(exe).lower()
    return low if low.endswith(".exe") else low + ".exe"


def game_key(game):
    """Ключ карточки библиотеки: по её собственному .exe (дополнительные процессы время не раздваивают)."""
    return exe_key(game.get("exe") or game.get("path") or "")


def today(now=None):
    return datetime.date.fromtimestamp(now if now is not None else time.time())


def _store(settings):
    data = settings.get(KEY)
    if not isinstance(data, dict):
        data = {}
        settings[KEY] = data
    return data


def _entry(settings, key):
    data = _store(settings)
    entry = data.get(key)
    if not isinstance(entry, dict):
        entry = {"days": {}, "last": 0.0, "total": 0.0}
        data[key] = entry
    entry.setdefault("days", {})
    entry.setdefault("last", 0.0)
    entry.setdefault("total", 0.0)
    return entry


def add_time(settings, key, seconds, now=None):
    """Добавить игре секунды (в сегодняшний день) и отметить, что она запущена сейчас."""
    if seconds <= 0:
        return
    now = now if now is not None else time.time()
    entry = _entry(settings, key)
    day = today(now).isoformat()
    entry["days"][day] = round(float(entry["days"].get(day, 0)) + seconds, 1)
    entry["total"] = round(float(entry["total"]) + seconds, 1)
    entry["last"] = now


def touch(settings, key, now=None):
    """Игра запущена прямо сейчас (даже если секунд ещё не набралось): помечаем «играл»."""
    _entry(settings, key)["last"] = now if now is not None else time.time()


def prune(settings, now=None):
    """Выбросить дни старше KEEP_DAYS. Возвращает True, если что-то стёрли."""
    limit = (today(now) - datetime.timedelta(days=KEEP_DAYS)).isoformat()
    changed = False
    for entry in _store(settings).values():
        if not isinstance(entry, dict):
            continue
        old = [d for d in entry.get("days", {}) if d < limit]
        for d in old:
            del entry["days"][d]
            changed = True
    return changed


class Tracker:
    """Считает время между замерами. tick(running_keys) вызывается по таймеру приложения."""

    def __init__(self, settings):
        self.settings = settings
        self._last_tick = None   # time.monotonic() прошлого замера
        self.dirty = False       # есть несохранённые изменения
        self._pruned = 0.0

    def tick(self, running_keys, now=None, mono=None):
        """running_keys: ключи игр, запущенных сейчас. Возвращает True, если что-то добавилось."""
        now = now if now is not None else time.time()
        mono = mono if mono is not None else time.monotonic()
        step = 0.0 if self._last_tick is None else min(MAX_STEP, max(0.0, mono - self._last_tick))
        self._last_tick = mono
        if not running_keys:
            return False
        for key in running_keys:
            if step > 0:
                add_time(self.settings, key, step, now)
            else:
                touch(self.settings, key, now)
        self.dirty = True
        if now - self._pruned > 86400:
            self._pruned = now
            prune(self.settings, now)
        return True

    def reset_clock(self):
        """После долгой паузы (сон, закрытое окно): следующий замер не засчитывает прошедшее время."""
        self._last_tick = None


# ── чтение ───────────────────────────────────────────────────────────────────
def total(settings, key):
    entry = _store(settings).get(key)
    return float(entry.get("total", 0)) if isinstance(entry, dict) else 0.0


def last_played(settings, key):
    """Когда играли в последний раз (время в секундах) или 0, если ни разу."""
    entry = _store(settings).get(key)
    return float(entry.get("last", 0)) if isinstance(entry, dict) else 0.0


def week_seconds(settings, key, now=None):
    """Секунд за последние 7 дней (сегодня и шесть предыдущих)."""
    entry = _store(settings).get(key)
    if not isinstance(entry, dict):
        return 0.0
    first = (today(now) - datetime.timedelta(days=6)).isoformat()
    return sum(float(v) for d, v in entry.get("days", {}).items() if d >= first)


def days_since(settings, key, now=None):
    """Сколько календарных дней назад играли (0 — сегодня) или None, если ни разу."""
    last = last_played(settings, key)
    if last <= 0:
        return None
    return max(0, (today(now) - today(last)).days)


def totals_snapshot(settings, keys):
    """Общие итоги по играм: нужны, чтобы при выключении режима узнать, сколько сыграно за сессию."""
    return {k: total(settings, k) for k in keys}


# ── подписи ──────────────────────────────────────────────────────────────────
def format_duration(seconds):
    """«1 ч 05 мин», «23 мин», «меньше минуты»."""
    minutes = int(round(seconds / 60.0))
    if minutes < 1:
        return tr("меньше минуты")
    hours, minutes = divmod(minutes, 60)
    if hours and minutes:
        return tr("{h} ч {m} мин", h=hours, m=minutes)
    if hours:
        return tr("{h} ч", h=hours)
    return tr("{m} мин", m=minutes)


def card_caption(settings, key, now=None):
    """Подпись под названием игры: «12 ч за неделю», «играл вчера» или пустая строка, если ни разу не играли."""
    week = week_seconds(settings, key, now)
    ago = days_since(settings, key, now)
    if ago is None:
        return ""
    if ago == 0:
        when = tr("играл сегодня")
    elif ago == 1:
        when = tr("играл вчера")
    else:
        when = tr("играл {n} дн. назад", n=ago)
    if week >= 60:
        return tr("{t} за неделю", t=format_duration(week)) + "  ·  " + when
    return when
