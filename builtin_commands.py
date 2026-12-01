"""Встроенные команды командной строки. Новая команда = одна запись reg.add(...) в build_registry.
У команд, которым нужны аргументы, есть подсказки (complete): они строятся из того, что есть сейчас
(сколько столов, какие окна открыты), поэтому «рб 1», «рб 2»... прописывать не нужно."""
import re
import subprocess
import time
import webbrowser
from urllib.parse import quote_plus

import calc
import firstrun
import user_commands
import winapi
import timers
import proc_tools
import sysinfo
import clipboard_history
import cmd_export
import weather as weather_mod
import converter
import bt_tools
from config import SCREENSHOT_DELAY_MS
from notes_store import NoteStore, default_dir
from commands import CommandRegistry, Paged, Reply
import i18n
import path_nav
from i18n import tr
import sounds

SEARCH_URL = "https://www.google.com/search?q="  # поисковик для команды «поиск»
SHUTDOWN_DELAY = 30                              # секунд до выключения, чтобы успеть передумать
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def short(text, limit=60):
    return text if len(text) <= limit else text[:limit - 1] + "…"


def build_registry(app):
    reg = CommandRegistry()

    # Запускаем мониторинг буфера
    clipboard_history.start_monitoring(app)

    def later(action, delay=50):
        """Обработчик, который запускает действие чуть позже: строка успевает закрыться раньше."""
        def handler(args):
            app.after(delay, action)
        return handler

    # ── помощь и команды самого лаунчера ──────────────────────────────────────
    def help_cmd(args):
        lines = [(c.names, c.description) for c in reg.commands]
        page = int(args) - 1 if args.isdigit() else 0
        return Paged(tr("Команды"), lines, page=page)

    reg.add(["помощь", "help"], tr("список команд (помощь 2 — вторая страница)"), help_cmd)
    reg.add(["настройки", "settings"], tr("открыть настройки"), later(app.open_settings))
    reg.add(["скрыть", "hide"], tr("спрятать лаунчер"), later(app.hide_window))
    reg.add(["выход", "exit", "quit"], tr("закрыть лаунчер полностью"), later(app.quit_app))

    # ── рабочие столы ──────────────────────────────────────────────────────────
    def desk_complete(args):
        count, index = winapi.desktop_state()
        items = [
            (str(i), str(i), tr('Рабочий стол {i}', i=i) + (tr("  (сейчас здесь)") if i == index else ""))
            for i in range(1, count + 1)
        ]
        items.append(("+", "+", tr("создать новый стол")))
        if count > 1:
            items.append(("-", "-", tr("закрыть текущий стол")))
        a = args.strip()
        return [item for item in items if item[0].startswith(a)] if a else items

    def desk_cmd(args):
        count, index = winapi.desktop_state()
        a = args.strip().lower()
        if not a:
            where = tr('сейчас стол {index} из {count}', index=index, count=count) if index else tr('всего столов: {count}', count=count)
            return Reply(tr('Рабочие столы: {where}. Введи рб 1–{count}, рб + (новый) или рб - (закрыть)', where=where, count=count))
        if a in ("+", "new", "нов"):
            app.after(50, winapi.desktop_new)
            return None
        if a in ("-", "close", "закр"):
            if count == 1:
                return Reply(tr("Это единственный рабочий стол, закрывать нечего"), error=True)
            app.after(50, winapi.desktop_close)
            return None
        if a.isdigit():
            target = int(a)
            if not 1 <= target <= count:
                return Reply(tr('Есть только столы 1–{count}', count=count), error=True)
            if target == index:
                return Reply(tr('Ты уже на столе {target}', target=target))
            app.after(50, lambda: winapi.desktop_go(target, count, index))
            return None
        return Reply(tr("Не понял. Введи рб 1–N, рб + или рб -"), error=True)

    reg.add(["рб", "стол", "desk"], tr("рабочие столы: рб 2 — перейти, рб + — новый, рб - — закрыть"),
            desk_cmd, desk_complete)

    # ── открытые окна ──────────────────────────────────────────────────────────
    WIN_ACTIONS = {
        "minimize": ("свернуть", "мин", "min", "minimize", "minimise", "hide", "згорнути"),
        "close": ("закрыть", "close", "cls", "закрити"),
    }

    def split_win_action(text):
        """«закрыть хром» -> ("close", "закрыть", "хром"); без действия -> (None, "", весь текст)."""
        word, _, rest = text.strip().partition(" ")
        for action, words in WIN_ACTIONS.items():
            if word.lower() in words:
                return action, word, rest.strip()
        return None, "", text.strip()

    def match_windows(windows, query, prefix):
        """[(номер, окно, заголовок)]: по номеру (prefix: начало номера, иначе точно) или по части названия."""
        q = query.strip().lower()
        found = []
        for number, (hwnd, title) in enumerate(windows, start=1):
            if not q:
                ok = True
            elif q.isdigit():
                ok = str(number).startswith(q) if prefix else str(number) == q
            else:
                ok = q in title.lower()
            if ok:
                found.append((number, hwnd, title))
        return found

    def win_complete(args):
        windows = winapi.list_windows()
        action, word, rest = split_win_action(args)
        if action:
            # подсказка подставляется вместо всего текста, поэтому действие в ней сохраняем: «закрыть 2»
            return [(f"{word} {n}", str(n), short(title)) for n, _h, title in match_windows(windows, rest, True)]
        a = args.strip().lower()
        items = []
        for key, hint in ((i18n.pick("свернуть", "minimize", "згорнути"), tr("свернуть окно: окно свернуть 1 или название")),
                          (i18n.pick("закрыть", "close", "закрити"), tr("закрыть окно: окно закрыть 1 или название"))):
            if not a or key.startswith(a):
                items.append((key, key, hint))
        items += [(str(n), str(n), short(title)) for n, _h, title in match_windows(windows, a, True)]
        return items

    def win_cmd(args):
        windows = winapi.list_windows()
        a = args.strip()
        if not a:
            return Reply(tr('Открыто окон: {v}. Введи окно и номер или часть названия', v=len(windows)))

        action, _word, rest = split_win_action(a)
        if action:
            if not rest:
                return Reply(tr("Введи номер или часть названия окна"), error=True)
            hits = match_windows(windows, rest, False)
            if not hits:
                return Reply(tr('Нет окна «{v}»', v=rest), error=True)
            _number, hwnd, title = hits[0]
            if action == "minimize":
                winapi.minimize_window(hwnd)
                return Reply(tr('Свёрнуто: {v}', v=short(title)))
            if not winapi.close_window(hwnd):
                return Reply(tr('Не удалось закрыть: {v}', v=short(title)), error=True)
            return Reply(tr('Закрыто: {v}', v=short(title)))

        # просто перейти к окну
        hits = match_windows(windows, a, False)
        if not hits:
            if a.isdigit():
                return Reply(tr('Окна с номером {number} нет, всего окон: {v}', number=a, v=len(windows)), error=True)
            return Reply(tr('Нет окна со словом «{v}»', v=a), error=True)
        hwnd = hits[0][1]
        app.after(50, lambda: winapi.focus_window(hwnd))
        return None

    reg.add(["окно", "пр", "программа", "win"],
            tr("окна: окно 2 — перейти, окно свернуть/закрыть название — действие"), win_cmd, win_complete)

    # ── звук ──────────────────────────────────────────────────────────────────
    def vol_complete(args):
        mute = i18n.pick("выкл", "mute", "вимк")
        items = [("+", "+", tr("громче на 10%")), ("-", "-", tr("тише на 10%")),
                 (mute, mute, tr("включить или выключить звук"))]
        a = args.strip().lower()
        return [item for item in items if item[0].startswith(a)] if a else items

    def vol_cmd(args):
        a = args.strip().lower()
        if a in ("выкл", "вкл", "mute", "m", "вимк", "увімк"):
            winapi.volume("mute")
            return Reply(tr("Звук переключён"))
        if a[:1] in ("+", "-"):
            percent = int(a[1:]) if a[1:].isdigit() else 10
            winapi.volume("up" if a[0] == "+" else "down", max(1, percent // 2))
            return Reply((tr("Громче") if a[0] == "+" else tr("Тише")) + tr(' на {percent}%', percent=percent))
        return Reply(tr("Введи громкость + или -, можно с числом (громкость +20), либо выкл"), error=True)

    reg.add(["громкость", "гр", "volume", "vol"], tr("громкость: + громче, - тише, выкл — звук"), vol_cmd, vol_complete)

    # ── питание ───────────────────────────────────────────────────────────────
    def power_cmd(flag, what):
        def handler(args):
            seconds = max(5, min(3600, int(args))) if args.isdigit() else SHUTDOWN_DELAY
            done = subprocess.run(["shutdown", flag, "/t", str(seconds)], creationflags=NO_WINDOW)
            if done.returncode != 0:
                return Reply(tr("Не получилось: возможно, выключение уже запланировано. Введи «отмена»"), error=True)
            return Reply(tr('{what} через {seconds} с. Команда «отмена» остановит', what=what, seconds=seconds))
        return handler

    def cancel_cmd(args):
        done = subprocess.run(["shutdown", "/a"], creationflags=NO_WINDOW)
        if done.returncode != 0:
            return Reply(tr("Сейчас ничего не запланировано"), error=True)
        return Reply(tr("Выключение отменено"))

    reg.add(["блок", "lock"], tr("заблокировать компьютер"), later(winapi.lock))
    reg.add(["выключить", "shutdown", "off"],
            tr('выключить компьютер через {SHUTDOWN_DELAY} с (можно указать секунды)', SHUTDOWN_DELAY=SHUTDOWN_DELAY),
            power_cmd("/s", tr("Выключение")))
    reg.add(["перезагрузить", "restart", "reboot"],
            tr('перезагрузить компьютер через {SHUTDOWN_DELAY} с', SHUTDOWN_DELAY=SHUTDOWN_DELAY), power_cmd("/r", tr("Перезагрузка")))
    reg.add(["отмена", "cancel", "abort"], tr("отменить запланированное выключение или перезагрузку"), cancel_cmd)

    # ── режим высокой производительности ──────────────────────────────────────
    def perf_complete(args):
        on, off = i18n.pick("вкл", "on", "увімк"), i18n.pick("выкл", "off", "вимк")
        items = [(on, on, tr("включить высокую производительность")), (off, off, tr("вернуть прежнюю схему питания"))]
        a = args.strip().lower()
        return [item for item in items if item[0].startswith(a)] if a else items

    def perf_cmd(args):
        a = args.strip().lower()
        if a and a not in ("вкл", "on", "1", "выкл", "off", "0", "увімк", "вимк"):
            return Reply(tr("Введи производительность вкл, выкл или без слов, чтобы переключить"), error=True)
        want = None if not a else a in ("вкл", "on", "1", "увімк")
        text, error = app.toggle_performance(want)
        return Reply(text, error=error)

    reg.add(["производительность", "perf", "turbo"],
            tr("режим высокой производительности: вкл, выкл или переключить"), perf_cmd, perf_complete)

    # ── заметки ───────────────────────────────────────────────────────────────
    APPEND_WORDS = ("дописать", "append", "add", "дописати")

    def notes_store():
        return NoteStore(app.settings.get("notes_dir") or default_dir())

    def notes_cmd(args):
        """заметки — окно заметок (в нём есть поиск); заметки дописать [Заголовок //] текст."""
        a = args.strip()
        if not a:
            app.after(50, app.open_notes)
            return None
        word, _, rest = a.partition(" ")
        if word.lower() in APPEND_WORDS:
            return append_note(rest.strip())
        return Reply(tr("Введи заметки (окно) или заметки дописать текст"), error=True)

    def notes_complete(args):
        a = args.lstrip()
        word, sep, rest = a.partition(" ")
        if not sep:  # ещё пишут первое слово
            append_w = i18n.pick("дописать", "append", "дописати")
            items = [(append_w + " ", append_w, tr("дописать в заметку: заметки дописать Заголовок // текст"))]
            return [i for i in items if i[1].startswith(word.lower())]
        if word.lower() in APPEND_WORDS and "//" not in rest:
            # выбор заметки: подставляем «дописать Заголовок // », остаётся вписать текст
            q = rest.strip().lower()
            titles = [t for t, _m in notes_store().list_notes() if not q or q in t.lower()]
            return [(f"{word} {t} // ", short(t, 40), tr("дописать в эту заметку")) for t in titles[:10]]
        return []

    def append_note(args):
        """дописать [Заголовок //] текст: добавить строку в конец заметки (без заголовка — в самую свежую)."""
        if not args:
            return Reply(tr("Введи заметки дописать текст или заметки дописать Заголовок // текст"), error=True)
        try:
            store = notes_store()
            notes = store.list_notes()  # свежие сверху
            if "//" in args:
                title_q, _, text = args.partition("//")
                title_q, text = title_q.strip(), text.strip()
                exact = [t for t, _m in notes if t.lower() == title_q.lower()]
                part = [t for t, _m in notes if title_q.lower() in t.lower()]
                if not (exact or part):
                    return Reply(tr('Заметки со словом «{v}» нет', v=title_q), error=True)
                title = (exact or part)[0]
            else:
                if not notes:
                    return Reply(tr("Заметок нет. Сначала создай заметку командой «записать»"), error=True)
                title, text = notes[0][0], args.strip()
            if not text:
                return Reply(tr("Введи текст после //"), error=True)
            current, _mtime = store.read(title)  # read возвращает (текст, время изменения)
            store.write(title, current.rstrip() + "\n" + text)
        except OSError as e:
            return Reply(tr('Не удалось сохранить: {e}', e=e), error=True)
        return Reply(tr('Дописано в «{v}»', v=title))

    def jot_cmd(args):
        if not args:
            return Reply(tr("Введи записать и текст заметки"), error=True)
        try:
            store = notes_store()
            title = store.unique_title(args.splitlines()[0][:40])
            store.write(title, args)
        except OSError as e:
            return Reply(tr('Не удалось сохранить: {e}', e=e), error=True)
        return Reply(tr('Заметка создана: {v}', v=title))

    reg.add(["заметки", "notes", "note"], tr("заметки: окно, заметки дописать …"),
            notes_cmd, notes_complete)
    reg.add(["записать", "jot", "зам"], tr("быстрая заметка: записать купить хлеб"), jot_cmd)
    reg.add(["условия", "terms"], tr("условия использования"), later(lambda: firstrun.TermsWindow(app)))

    # ── папки, поиск, скриншот ────────────────────────────────────────────────
    def search_cmd(args):
        if not args:
            return Reply(tr("Введи поиск и текст запроса, например: поиск погода"), error=True)
        app.after(50, lambda: webbrowser.open(SEARCH_URL + quote_plus(args)))
        return None

    reg.add(["папка", "folder", "dir"],
            tr("папки и файлы: папка загрузки\\..., пробел после пути покажет действия"),
            lambda args: path_nav.run(app, args), path_nav.complete)
    reg.add(["избранное", "favs", "fav"], tr("избранные папки: избранное убрать имя"),
            path_nav.favs_cmd, path_nav.favs_complete)
    reg.add(["поиск", "search", "g"], tr("поиск в интернете: поиск погода"), search_cmd)
    reg.add(["скрин", "shot", "screenshot"], tr("снимок экрана (вырезка, Win+Shift+S)"),
            later(lambda: winapi.send_combo("win", "shift", "s"), SCREENSHOT_DELAY_MS))

    # ── запуск плиток ──────────────────────────────────────────────────────────
    def run_complete(args):
        a = args.strip().lower()
        return [(t["name"], t["name"], t.get("target", "")) for t in app.tiles
                if not a or a in t["name"].lower()]

    def run_cmd(args):
        a = args.strip().lower()
        if not a:
            return Reply(tr("Введи запуск и название плитки"), error=True)
        found = [t for t in app.tiles if t["name"].lower() == a] or [t for t in app.tiles if a in t["name"].lower()]
        if not found:
            return Reply(tr('Нет плитки «{v}»', v=args), error=True)
        app.after(50, lambda: app.run_tile(found[0]))
        return None

    reg.add(["запуск", "run", "пуск"], tr("запустить плитку по названию"), run_cmd, run_complete)

    # ── калькулятор ───────────────────────────────────────────────────────────
    def to_clipboard(text):
        try:
            app.clipboard_clear()
            app.clipboard_append(text)
        except Exception:
            pass

    def calc_cmd(args):
        if not args:
            return Reply(tr("Введи калькулятор и выражение: калькулятор 2+2*3  или  калькулятор 30% от 200"), error=True)
        percent = calc.try_percent(args)
        if percent is not None:
            to_clipboard(percent)
            return Reply(f"{args} = {percent}  📋")
        if converter.parse_expression(args):  # «5 км в мили» — это уже конвертор
            return Reply(tr("Это перевод единиц: используй «конвертор {v}»", v=args), error=True)
        try:
            result = calc.calculate(args)
        except ZeroDivisionError:
            return Reply(tr("Деление на ноль"), error=True)
        except (ValueError, SyntaxError, OverflowError) as e:
            return Reply(tr('Не получилось посчитать: {e}', e=e), error=True)
        to_clipboard(result)
        return Reply(f"{args} = {result}  📋")

    reg.add(["калькулятор", "счёт", "счет", "calc"], tr("калькулятор: калькулятор 2+2  калькулятор 30% от 200"), calc_cmd)

    # ── конвертор единиц ──────────────────────────────────────────────────────
    def conv_split(text):
        """«длина 5 км в мили» -> (категория, «длина», «5 км в мили»); без категории -> (None, "", весь текст)."""
        word, _, rest = text.strip().partition(" ")
        cat = converter.find_category(word)
        return (cat, word, rest.strip()) if cat else (None, "", text.strip())

    def conv_error(code):
        kind, _, rest = code.partition(":")
        if kind == "unit":
            return tr('Не знаю единицу «{v}». Список единиц: конвертор длина (или масса, температура…)', v=rest)
        if kind == "mismatch":
            a, _, b = rest.partition(":")
            return tr('Нельзя перевести «{a}» в «{b}»: это разные величины', a=a, b=b)
        return tr("Пример: конвертор 5 км в мили  или  конвертор длина 5 км в мили")

    def conv_categories_page():
        to_word = i18n.pick("в", "to", "у")
        lines = [([c.title()], f"5 {converter.unit_symbol(c.units[0])} {to_word} {converter.unit_symbol(c.units[1])}")
                 for c in converter.CATEGORIES]
        return Paged(tr("Конвертор: категории"), lines, per_page=8)

    def conv_units_page(cat):
        lines = [([converter.unit_symbol(u)], converter.unit_name(u)) for u in cat.units]
        return Paged(tr('Конвертор: {v}', v=cat.title()), lines, per_page=8)

    def conv_cmd(args):
        a = args.strip()
        if not a:
            return conv_categories_page()
        cat, _word, rest = conv_split(a)
        if cat and not rest:
            return conv_units_page(cat)
        result, err = converter.convert(rest, cat)
        if err:
            return Reply(conv_error(err), error=True)
        to_clipboard(result.split(" = ", 1)[1])
        return Reply(f"{result}  📋")

    _CONV_NUM = re.compile(r"^([+-]?\d[\d.,]*)\s*(.*)$", re.DOTALL)
    _CONV_TARGET = re.compile(rf"^(\S+)\s+({converter.SEPARATORS})(?:\s+(\S*))?\s*$", re.IGNORECASE)
    _CONV_DONE = re.compile(r"^(\S+)\s+$")

    def conv_complete(args):
        a = args.lstrip()
        word, sep, rest = a.partition(" ")
        to_word = i18n.pick("в", "to", "у")
        cat = converter.find_category(word) if sep else None

        if not cat and not sep:  # ещё выбирают категорию
            q = word.lower()
            if q[:1].isdigit():
                return []
            return [(f"{c.title().lower()} ", c.title().lower(),
                     f"5 {converter.unit_symbol(c.units[0])} {to_word} {converter.unit_symbol(c.units[1])}")
                    for c in converter.CATEGORIES if not q or any(n.startswith(q) for n in c.names)]

        pre = f"{word} " if cat else ""
        num = _CONV_NUM.match(rest if cat else a)
        if not num:
            return []
        num_text, tail = num.group(1), num.group(2)

        target = _CONV_TARGET.match(tail)
        done = _CONV_DONE.match(tail)
        if target or done:  # единица «из» известна: подсказываем, во что переводить
            from_tok = (target or done).group(1)
            src = converter.find_unit(from_tok, cat)
            if not src:
                return []
            sep_text = target.group(2) if target else to_word
            partial = ((target.group(3) or "") if target else "").lower()
            return [(f"{pre}{num_text} {from_tok} {sep_text} {converter.unit_symbol(u)}",
                     converter.unit_symbol(u), converter.unit_name(u))
                    for u in src[0].units
                    if u is not src[1] and (not partial or any(x.startswith(partial) for x in u[4]))]

        if cat and " " not in tail:  # набирают единицу «из» (категория названа): подсказываем единицы
            q = tail.lower()
            return [(f"{pre}{num_text} {converter.unit_symbol(u)} ", converter.unit_symbol(u), converter.unit_name(u))
                    for u in cat.units if not q or any(x.startswith(q) for x in u[4])]
        return []

    reg.add(["конвертор", "конвертер", "convert", "conv"],
            tr("конвертор единиц: конвертор 5 км в мили  конвертор длина (список единиц)"), conv_cmd, conv_complete)

    # ── таймер ────────────────────────────────────────────────────────────────
    CANCEL_WORDS = ("отмена", "cancel", "стоп", "stop", "скасувати", "скасуй", "відміна")
    LIST_WORDS = ("список", "list", "перелік")
    ALL_WORDS = ("все", "всё", "all", "усі", "всі")

    def timer_lines(active):
        # строка списка = ([что слева], что справа): с пустым списком слева строка не показывалась
        return [([f"#{tid}"], tr('«{label}» — ещё {left}', label=label, left=timers.fmt_delta(rem)))
                for tid, label, rem in active]

    def timer_complete(args):
        a = args.strip().lower()
        word, sep, _rest = args.lstrip().partition(" ")
        if sep and word.lower() in CANCEL_WORDS:  # выбор таймера для отмены
            return [(f"{word} {tid}", f"#{tid}", tr('«{label}» — ещё {left}', label=label, left=timers.fmt_delta(rem)))
                    for tid, label, rem in timers.list_active()]
        m, h, sec = i18n.pick("м", "m", "хв"), i18n.pick("ч", "h", "год"), i18n.pick("с", "s", "с")
        cancel, listing = i18n.pick("отмена", "cancel", "скасувати"), i18n.pick("список", "list", "список")
        samples = [
            (f"10{m}", f"10{m}", tr("таймер на 10 минут")),
            (f"1{h}", f"1{h}", tr("таймер на 1 час")),
            (f"30{sec}", f"30{sec}", tr("таймер на 30 секунд")),
            (cancel + " ", cancel, tr("отменить таймер: таймер отмена 1")),
            (listing, listing, tr("список активных таймеров")),
        ]
        return [s_ for s_ in samples if not a or s_[1].startswith(a)]

    def timer_cmd(args):
        a = args.strip().lower()
        if not a or a in LIST_WORDS:
            active = timers.list_active()
            if not active:
                return Reply(tr("Таймеров нет. Пример: таймер 10м чай"))
            return Paged(tr("Активные таймеры"), timer_lines(active), per_page=8)

        if a.split(None, 1)[0] in CANCEL_WORDS:
            rest = a.split(None, 1)[1].strip() if len(a.split(None, 1)) > 1 else ""
            active = timers.list_active()
            if not active:
                return Reply(tr("Таймеров нет"))
            if rest in ALL_WORDS:
                for tid, _label, _rem in active:
                    timers.cancel(app, tid)
                return Reply(tr('Отменено таймеров: {n}', n=len(active)))
            if rest.lstrip("#").isdigit():
                n = int(rest.lstrip("#"))
                ok, msg = timers.cancel(app, n)
                return Reply(tr('Таймер #{n} отменён', n=n) if ok else msg, error=not ok)
            tid, label, _rem = active[0]  # без номера — самый старый
            ok, msg = timers.cancel(app, tid)
            return Reply(tr('Таймер #{n} «{label}» отменён', n=tid, label=label) if ok else msg, error=not ok)

        parsed = timers.parse_duration(args.strip())
        if not parsed:
            return Reply(tr("Не понял время. Примеры: таймер 10м чай  таймер 1ч30м  таймер 90с"), error=True)
        seconds, label = parsed
        label = label or tr("Таймер")
        tid = timers.start(app, label, seconds)
        return Reply(tr("Таймер #{tid} «{label}» — {dur}", tid=tid, label=label, dur=timers.fmt_delta(seconds)))

    reg.add(["таймер", "timer"], tr("таймер: таймер 10м чай  таймер 1ч30м  таймер отмена"), timer_cmd, timer_complete)

    # ── процессы ──────────────────────────────────────────────────────────────
    KILL_WORDS = ("убить", "kill", "вбити")

    def proc_complete(args):
        word, sep, rest = args.lstrip().partition(" ")
        if sep and word.lower() in KILL_WORDS:  # «процессы убить хр…»: подсказки по запущенным программам
            return [(f"{word} {ins}", label, desc) for ins, label, desc in kill_complete(rest)]
        a = args.strip().lower()
        lst, kill = i18n.pick("список", "list", "список"), i18n.pick("убить", "kill", "вбити")
        items = [
            (lst, lst, tr("топ-8 процессов по CPU")),
            (kill + " ", kill, tr("убить имя — завершить процесс")),
        ]
        return [i for i in items if not a or i[1].startswith(a)]

    def proc_cmd(args):
        a = args.strip()
        word, _, rest = a.partition(" ")
        if word.lower() in KILL_WORDS:
            return kill_cmd(rest.strip())
        if not a or a.lower() in ("список", "list", "топ", "top", "перелік"):
            procs = proc_tools.top_processes(8)
            if not procs:
                return Reply(tr("Не удалось получить список процессов"), error=True)
            lines = []
            for pid, name, cpu, mem in procs:
                cpu_part = f"CPU {cpu:4.1f}%  ·  " if cpu is not None else ""
                lines.append(([short(name, 28)], f"{cpu_part}RAM {mem} {i18n.pick('МБ', 'MB', 'МБ')}  ·  PID {pid}"))
            title = tr("Процессы (топ по CPU)") if procs[0][2] is not None else tr("Процессы (топ по памяти)")
            return Paged(title, lines, per_page=8)
        return Reply(tr("Введи «процессы список» или «убить имя_процесса»"), error=True)

    def kill_complete(args):
        """Запущенные программы: что подставить (имя или PID), метка, описание."""
        q = args.strip()
        items = []
        for name, count, mem, pid in proc_tools.running(q, limit=10):
            detail = f"PID {pid}" if count == 1 else tr('процессов: {n}', n=count)
            items.append((str(pid) if q.isdigit() else name, short(name, 30), f"{detail}  ·  {mem} {i18n.pick('МБ', 'MB', 'МБ')}"))
        return items

    def kill_cmd(args):
        a = args.strip()
        if not a:
            return Reply(tr("Введи «убить» и имя процесса, например: убить chrome"), error=True)
        if a.isdigit():  # по PID
            ok, err = proc_tools.kill_by_pid(int(a))
            if ok:
                return Reply(tr("PID {pid} завершён", pid=a))
            return Reply(tr("Не удалось: {e}", e=err), error=True)
        count, err = proc_tools.kill_by_name(a)
        if err:
            return Reply(tr("Не удалось: {e}", e=err), error=True)
        return Reply(tr("Завершено процессов: {n}", n=count))

    reg.add(["процессы", "proc", "ps"], tr("процессы: список топ-8, или процессы убить имя"), proc_cmd, proc_complete)
    reg.add(["убить", "kill", "вбити"], tr("завершить процесс: убить chrome  убить 1234 (по PID)"), kill_cmd, kill_complete)

    # ── информация о системе ───────────────────────────────────────────────────
    INFO_WORDS = {
        "battery": ("батарея", "battery", "bat", "заряд"),
        "disks": ("диски", "диск", "disks", "disk"),
        "ip": ("ip", "адрес", "адреса", "address"),
        "uptime": ("аптайм", "uptime", "время"),
        "all": ("всё", "все", "all"),
    }

    def disk_lines(d_list):
        return [([letter], tr('свободно {free} ГБ из {total} ГБ', free=f"{free:.1f}", total=f"{total:.1f}"))
                for letter, total, free in d_list]

    def battery_text():
        pct, charging, has = sysinfo.battery()
        if not has:
            return None
        return f"{pct}%" + (tr(" (заряжается)") if charging else tr(" (от батареи)"))

    def sysinfo_complete(args):
        a = args.strip().lower()
        items = [(i18n.pick("батарея", "battery", "батарея"), tr("уровень заряда")),
                 (i18n.pick("диски", "disks", "диски"), tr("свободное место на дисках")),
                 ("ip", tr("локальный IP-адрес")),
                 (i18n.pick("аптайм", "uptime", "аптайм"), tr("время работы системы")),
                 (i18n.pick("всё", "all", "все"), tr("вся системная информация"))]
        return [(w, w, d) for w, d in items if not a or w.startswith(a)]

    def sysinfo_cmd(args):
        a = args.strip().lower()
        key = "all" if not a else next((k for k, words in INFO_WORDS.items() if a in words), None)

        if key == "all":
            lines = []
            bat = battery_text()
            if bat:
                lines.append(([tr("Батарея")], bat))
            lines += disk_lines(sysinfo.disks())
            lines.append((["IP"], sysinfo.local_ip()))
            lines.append(([tr("Работает")], sysinfo.uptime()))
            return Paged(tr("Система"), lines, per_page=8)
        if key == "battery":
            bat = battery_text()
            if bat is None:
                return Reply(tr("Батарея не обнаружена (стационарный ПК?)"))
            return Reply(tr("Батарея: ") + bat)
        if key == "disks":
            d_list = sysinfo.disks()
            if not d_list:
                return Reply(tr("Информация о дисках недоступна"), error=True)
            return Paged(tr("Диски"), disk_lines(d_list), per_page=8)
        if key == "ip":
            return Reply(f"IP: {sysinfo.local_ip()}")
        if key == "uptime":
            return Reply(tr("Работает: ") + sysinfo.uptime())
        options = " | ".join(i18n.pick("батарея", "battery", "батарея") if k == "battery" else
                             i18n.pick("диски", "disks", "диски") if k == "disks" else
                             "ip" if k == "ip" else
                             i18n.pick("аптайм", "uptime", "аптайм") if k == "uptime" else
                             i18n.pick("всё", "all", "все") for k in INFO_WORDS)
        return Reply(tr("Введи: инфо {options}", options=options), error=True)

    reg.add(["инфо", "info", "sysinfo", "sys"], tr("информация о системе: батарея, диски, ip, аптайм"),
            sysinfo_cmd, sysinfo_complete)

    # ── режимы (наборы действий) ──────────────────────────────────────────────
    MODE_WORDS = {
        "work": ("работа", "work", "робота"),
        "cinema": ("кино", "cinema", "film", "movie", "кіно"),
        "quiet": ("тихий", "quiet", "mute", "тихо"),
        "normal": ("нормальный", "normal", "обычный", "нормальний", "звичайний"),
    }

    def mode_complete(args):
        a = args.strip().lower()
        from user_commands import load as load_cmds
        entries = [e for e in load_cmds() if e.get("action") == "set"]
        set_items = [(e["names"][0], e["names"][0], e.get("description", "")) for e in entries if e.get("names")]
        work, cinema = i18n.pick("работа", "work", "робота"), i18n.pick("кино", "cinema", "кіно")
        quiet, normal = i18n.pick("тихий", "quiet", "тихий"), i18n.pick("нормальный", "normal", "нормальний")
        builtin_modes = [
            (work, work, tr("включить рабочий режим (высокая производительность)")),
            (cinema, cinema, tr("кино: свернуть окна + высокая производительность")),
            (quiet, quiet, tr("тихий: выключить звук")),
            (normal, normal, tr("нормальный: вернуть звук и схему питания")),
        ]
        return [i for i in builtin_modes + set_items if not a or i[0].lower().startswith(a)]

    def mode_cmd(args):
        a = args.strip().lower()
        if not a:
            options = " | ".join((i18n.pick("работа", "work", "робота"), i18n.pick("кино", "cinema", "кіно"),
                                  i18n.pick("тихий", "quiet", "тихий"), i18n.pick("нормальный", "normal", "нормальний")))
            return Reply(tr("Введи режим: {options}, или имя своего набора", options=options))

        key = next((k for k, words in MODE_WORDS.items() if a in words), None)
        if key == "work":
            text, _ = app.toggle_performance(True, power_only=True)
            return Reply(tr("Режим «Работа»: ") + text)
        if key == "cinema":
            winapi.send_combo("win", "d")  # Win+D = показать рабочий стол
            text, _ = app.toggle_performance(True, power_only=True)
            return Reply(tr("Режим «Кино»: все окна свёрнуты, ") + text)
        if key == "quiet":
            winapi.volume("mute")
            return Reply(tr("Режим «Тихий»: звук выключен"))
        if key == "normal":
            app.toggle_performance(False)
            winapi.volume("mute")  # переключаем: если звук был выключен, включится
            return Reply(tr("Режим «Нормальный»: схема питания и звук восстановлены"))

        # свой набор действий пользователя: режим <имя набора>
        from user_commands import load as load_cmds
        for entry in load_cmds():
            if entry.get("action") == "set" and a in [n.lower() for n in entry.get("names", [])]:
                cmd = reg.find(a)
                if cmd:
                    return cmd.handler("")
        return Reply(tr('Режим «{v}» не найден. Встроенные: {options}', v=args.strip(), options=", ".join(
            i18n.pick(*w) for w in (("работа", "work", "робота"), ("кино", "cinema", "кіно"),
                                    ("тихий", "quiet", "тихий"), ("нормальный", "normal", "нормальний")))), error=True)

    reg.add(["режим", "mode"], tr("режимы: работа | кино | тихий | нормальный"), mode_cmd, mode_complete)

    # ── буфер обмена ──────────────────────────────────────────────────────────
    def clipboard_complete(args):
        a = args.strip()
        history = clipboard_history.get_history()
        items = [(str(n), str(n), short(text)) for n, text, _full in history]
        return [i for i in items if not a or i[0].startswith(a)]

    def clipboard_cmd(args):
        a = args.strip()
        history = clipboard_history.get_history()
        if not history:
            return Reply(tr("История буфера пуста — скопируй что-нибудь"))
        if a.isdigit():
            idx = int(a)
            ok = clipboard_history.paste(app, idx)
            if not ok:
                return Reply(tr("Нет записи с номером {n}", n=idx), error=True)
            return None  # вставили — закрываем строку
        return Paged(tr("Буфер обмена"), [([str(n)], short(text, 70)) for n, text, _full in history], per_page=8)

    reg.add(["буфер", "clipboard", "cb"], tr("буфер обмена: буфер — список, буфер 2 — вставить №2"), clipboard_cmd, clipboard_complete)

    # ── Wi-Fi ─────────────────────────────────────────────────────────────────
    WIFI_STATUS_WORDS = ("статус", "status", "стан")
    WIFI_NETS_WORDS = ("сети", "networks", "scan", "мережі")
    WIFI_RADIO_WORDS = {"вкл": "on", "on": "on", "увімк": "on", "выкл": "off", "off": "off", "вимк": "off"}

    def wifi_complete(args):
        a = args.strip().lower()
        status, nets = i18n.pick("статус", "status", "стан"), i18n.pick("сети", "networks", "мережі")
        on, off = i18n.pick("вкл", "on", "увімк"), i18n.pick("выкл", "off", "вимк")
        base = [
            (on, on, tr("включить Wi-Fi")),
            (off, off, tr("выключить Wi-Fi")),
            (status, status, tr("текущая сеть и состояние")),
            (nets, nets, tr("список доступных Wi-Fi сетей")),
        ]
        saved = []
        try:  # подключаться можно только к сохранённым сетям; список профилей быстрый, в отличие от сканирования
            saved = [(name, name, tr("сохранённая сеть: Enter — подключиться")) for name in sysinfo.wifi_profiles()]
        except Exception:
            pass
        return [i for i in base + saved if not a or i[0].lower().startswith(a)]

    def wifi_cmd(args):
        a = args.strip().lower()
        ssid, enabled = sysinfo.wifi_status()
        if not enabled:
            return Reply(tr("Wi-Fi адаптер не найден на этом устройстве"), error=True)

        if a in WIFI_RADIO_WORDS:  # включить или выключить сам Wi-Fi (радиомодуль); около секунды
            ok, msg = sysinfo.wifi_radio_set(WIFI_RADIO_WORDS[a])
            return Reply(msg, error=not ok)

        if not a or a in WIFI_STATUS_WORDS:
            if ssid:
                return Reply(tr('Wi-Fi: подключено к «{ssid}»  |  IP: {ip}', ssid=ssid, ip=sysinfo.local_ip()))
            if sysinfo.wifi_radio("status")[0] == "off":
                return Reply(tr("Wi-Fi выключен"))
            return Reply(tr("Wi-Fi включён, но не подключён ни к какой сети"))

        if a in WIFI_NETS_WORDS:
            nets = sysinfo.wifi_networks(max_age=0)
            if not nets:
                return Reply(tr("Доступных сетей не найдено"))
            lines = [([short(name, 28)], f"{'▇' * max(1, s // 20):<5}  {s}%" + (tr("  (подключено)") if name == ssid else ""))
                     for name, s in nets]
            return Paged(tr("Wi-Fi сети"), lines, per_page=8)

        name = args.strip()  # подключение к сохранённой сети по имени

        def connect_task():  # идёт в фоне: сначала команда Windows, потом ожидание, подключились ли на самом деле
            if not sysinfo.wifi_connect(name):
                # Windows не подключает, пока Wi-Fi выключен, и отвечает так же, как про несохранённую сеть:
                # если он выключен, включаем сам и пробуем снова
                if sysinfo.wifi_radio("status")[0] == "off":
                    if sysinfo.wifi_radio("on")[0] != "on":
                        return tr("Wi-Fi выключен, и включить его не удалось"), True
                    connected = False
                    for _ in range(10):  # адаптеру нужно несколько секунд, чтобы проснуться
                        time.sleep(1)
                        if sysinfo.wifi_connect(name):
                            connected = True
                            break
                    if not connected:
                        return tr('Не удалось подключиться к «{v}»: сеть должна быть сохранена в Windows', v=name), True
                else:
                    return tr('Не удалось подключиться к «{v}»: сеть должна быть сохранена в Windows', v=name), True
            if sysinfo.wifi_wait(name):
                return tr('Подключено к «{v}»', v=name), False
            return tr('Не удалось подключиться к «{v}»: нет сигнала или сеть не отвечает', v=name), True

        return Reply(tr('Подключение к «{v}»...', v=name), task=connect_task)

    reg.add(["wifi", "вайфай", "сеть"], tr("Wi-Fi: wifi статус | wifi сети | wifi Имя_сети"), wifi_cmd, wifi_complete)

    # ── Bluetooth ─────────────────────────────────────────────────────────────
    BT_RADIO_WORDS = {"вкл": "on", "on": "on", "1": "on", "увімк": "on",
                      "выкл": "off", "off": "off", "0": "off", "вимк": "off",
                      "статус": "status", "status": "status", "стан": "status"}
    BT_LIST_WORDS = ("список", "list", "devices", "устройства", "пристрої")
    BT_CONNECT_WORDS = ("подключить", "connect", "підключити")
    BT_DISCONNECT_WORDS = ("отключить", "disconnect", "відключити")

    def bt_device_items(prefix, query):
        """Подсказки со сопряжёнными устройствами: подставляем «prefix имя»."""
        q = query.strip().lower()
        items = []
        for name, connected, _info in bt_tools.devices():
            if q and q not in name.lower():
                continue
            state = tr("подключено") if connected else tr("не подключено")
            items.append((f"{prefix}{name}", short(name, 30), state))
        return items

    def bt_complete(args):
        word, sep, rest = args.lstrip().partition(" ")
        w = word.lower()
        if sep and w in BT_CONNECT_WORDS + BT_DISCONNECT_WORDS:
            return bt_device_items(f"{word} ", rest)
        a = args.strip().lower()
        on, off, status = i18n.pick("вкл", "on", "увімк"), i18n.pick("выкл", "off", "вимк"), i18n.pick("статус", "status", "стан")
        lst, con, dis = (i18n.pick("список", "list", "список"), i18n.pick("подключить", "connect", "підключити"),
                         i18n.pick("отключить", "disconnect", "відключити"))
        items = [(on, on, tr("включить Bluetooth")), (off, off, tr("выключить Bluetooth")),
                 (status, status, tr("узнать, включён ли Bluetooth")),
                 (lst, lst, tr("список сопряжённых устройств")),
                 (con + " ", con, tr("подключить устройство: bluetooth подключить имя")),
                 (dis + " ", dis, tr("отключить устройство: bluetooth отключить имя"))]
        items = [i for i in items if not a or i[1].startswith(a)]
        # имя устройства без слова «подключить» тоже подключает: bluetooth JBL
        return items + [(name_ins, label, desc) for name_ins, label, desc in bt_device_items("", args)
                        if a and label.lower().startswith(a)]

    def bt_result_text(ok, key, name):
        if key == "none":
            return tr('Устройство «{v}» не найдено среди сопряжённых', v=name), False
        if key == "already":
            return tr('«{v}» уже подключено', v=name), True
        if ok:
            return tr('Подключаю «{v}»... (если не подключилось, включи устройство и повтори)', v=name), True
        return tr('Не удалось подключиться к «{v}»: устройство должно быть включено и сопряжено в Windows', v=name), False

    def bt_cmd(args):
        a = args.strip()
        low = a.lower()
        word, _, rest = a.partition(" ")
        if low in BT_RADIO_WORDS or not a:
            ok, msg = sysinfo.bluetooth_set(BT_RADIO_WORDS.get(low, "toggle"))  # около секунды: Windows отвечает не сразу
            return Reply(msg, error=not ok)

        if low in BT_LIST_WORDS:
            devices = bt_tools.devices()
            if not devices:
                return Reply(tr("Сопряжённых Bluetooth-устройств не найдено"))
            return Paged(tr("Bluetooth-устройства"),
                         [([short(n, 28)], tr("подключено") if c else tr("не подключено")) for n, c, _i in devices],
                         per_page=8)

        if word.lower() in BT_DISCONNECT_WORDS:
            if not rest.strip():
                return Reply(tr("Введи bluetooth отключить и имя устройства"), error=True)
            target = rest.strip()

            def disconnect_task():  # идёт в фоне: Windows отключает устройство не сразу
                ok, key, name = bt_tools.disconnect(target)
                if key == "none":
                    return tr('Устройство «{v}» не найдено среди сопряжённых', v=name), True
                if key == "already":
                    return tr('«{v}» уже отключено', v=name), False
                if ok:
                    return tr('«{v}» отключено', v=name), False
                return tr('Не удалось отключить «{v}»', v=name), True

            return Reply(tr('Отключаю «{v}»...', v=target), task=disconnect_task)

        target = rest.strip() if word.lower() in BT_CONNECT_WORDS else a  # без слова «подключить» — просто имя
        if not target:
            return Reply(tr("Введи bluetooth подключить и имя устройства"), error=True)

        def connect_task():  # идёт в фоне: Windows подключает устройство несколько секунд
            ok, key, name = bt_tools.connect(target)
            if key == "none":
                return tr('Устройство «{v}» не найдено среди сопряжённых', v=name), True
            if key == "already":
                return tr('«{v}» уже подключено', v=name), False
            if ok and bt_tools.wait_connected(name):
                return tr('«{v}» подключено', v=name), False
            return tr('Не удалось подключиться к «{v}»: устройство должно быть включено и сопряжено в Windows', v=name), True

        return Reply(tr('Подключение к «{v}»...', v=target), task=connect_task)

    reg.add(["bluetooth", "блютус", "bt"],
            tr("Bluetooth: переключить; вкл | выкл | статус | список | подключить имя"), bt_cmd, bt_complete)

    # ── погода ────────────────────────────────────────────────────────────────
    def weather_cmd(args):
        city = args.strip() or weather_mod.city_name(weather_mod.CITIES[0])
        result, err = weather_mod.weather(city)
        if result is None:
            return Reply(tr('Погода: {e}', e=err), error=True)
        return Reply(result)

    def weather_complete(args):
        typed = args.strip()
        a = typed.lower()
        # города показываем на языке интерфейса, а ищем по названию на любом
        cities = [(weather_mod.city_name(c), weather_mod.city_name(c), "") for c in weather_mod.CITIES
                  if not a or any(n.lower().startswith(a) for n in c)]
        if not a:  # подсказка, что список не ограничен
            cities.append(("", tr("свой город"), tr("впиши любой город после слова «погода», например: погода Лиссабон")))
        elif not cities:
            cities.append((typed, typed, tr("Enter — погода для этого города")))
        return cities

    reg.add(["погода", "weather"], tr("погода: погода Киев, или любой свой город (нужен интернет)"), weather_cmd, weather_complete)

    # ── экспорт / импорт своих команд ─────────────────────────────────────────
    def export_cmd(args):
        app.after(50, lambda: cmd_export.export_commands(app))
        return None

    def import_cmd(args):
        app.after(50, lambda: cmd_export.import_commands(app))
        return None

    reg.add(["экспорт", "export"], tr("экспортировать свои команды в файл"), export_cmd)
    reg.add(["импорт", "import"], tr("импортировать свои команды из файла"), import_cmd)

    # ── свои команды пользователя ─────────────────────────────────────────────
    reg.builtin_names = {name for cmd in reg.commands for name in cmd.names}
    user_commands.register_all(reg, app)
    return reg
