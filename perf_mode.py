"""Режим производительности (игровой): что именно он делает с системой. Окна и Qt здесь нет.

При включении, по выбору человека:
  • схема электропитания Windows переключается на высокую производительность (powerplan.py);
  • уведомления Windows выключаются (реестр, права администратора не нужны);
  • выбранные программы закрываются;
  • играм из списка поднимается приоритет процесса.
При выключении схема питания и уведомления возвращаются как были. Закрытые программы запоминаются (имя и путь к .exe),
и окно итога (perf_summary.py) предлагает запустить их снова: все сразу или по одной.

Ограничения: приоритет и завершение процессов работают только для программ, запущенных от того же пользователя
(для окон «от имени администратора» лаунчер тоже нужно запускать от администратора)."""
import os
import sys

import powerplan
import proc_tools

try:
    import winreg
except ImportError:  # не Windows (например, при проверке кода): уведомления просто не трогаем
    winreg = None

TOAST_KEY = r"Software\Microsoft\Windows\CurrentVersion\PushNotifications"
TOAST_VALUE = "ToastEnabled"
ABSENT = -1  # значения в реестре не было: при возврате его удаляем

# без этих процессов Windows перестаёт работать как надо: закрывать их нельзя
PROTECTED = {
    "system", "system idle process", "registry", "smss.exe", "csrss.exe", "wininit.exe", "winlogon.exe",
    "services.exe", "lsass.exe", "svchost.exe", "explorer.exe", "dwm.exe", "fontdrvhost.exe",
    "sihost.exe", "taskhostw.exe", "ctfmon.exe", "searchhost.exe", "startmenuexperiencehost.exe",
    "shellexperiencehost.exe", "runtimebroker.exe", "audiodg.exe", "taskmgr.exe",
}


def normalize(name):
    """Имя программы для списка: без пробелов по краям и без пути (если вставили путь к файлу)."""
    name = (name or "").strip().strip('"')
    return os.path.basename(name.replace("\\", "/")).strip()


def is_protected(name):
    low = normalize(name).lower()
    return low in PROTECTED or (low + ".exe") in PROTECTED or low == os.path.basename(sys.executable).lower()


# ── уведомления Windows ───────────────────────────────────────────────────────
def notifications_get():
    """1 — уведомления включены, 0 — выключены, ABSENT — значения нет (по умолчанию включены), None — нельзя узнать."""
    if winreg is None:
        return None
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, TOAST_KEY) as key:
            return int(winreg.QueryValueEx(key, TOAST_VALUE)[0])
    except FileNotFoundError:
        return ABSENT
    except OSError:
        return None


def notifications_set(value):
    """Записать состояние (1 | 0 | ABSENT = удалить значение). True, если получилось."""
    if winreg is None:
        return False
    try:
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, TOAST_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if value == ABSENT:
                try:
                    winreg.DeleteValue(key, TOAST_VALUE)
                except FileNotFoundError:
                    pass
            else:
                winreg.SetValueEx(key, TOAST_VALUE, 0, winreg.REG_DWORD, int(value))
        return True
    except OSError:
        return False


# ── процессы ──────────────────────────────────────────────────────────────────
def running_names(names):
    """Какие из этих программ сейчас запущены: множество имён в нижнем регистре (как они записаны в списке)."""
    wanted = {}
    for name in names:
        low = normalize(name).lower()
        if low:
            wanted[low] = low
            wanted[low if low.endswith(".exe") else low + ".exe"] = low
    if not wanted:
        return set()
    found = set()
    ps = proc_tools._psutil()
    if ps is not None:
        for p in ps.process_iter(["name"]):
            try:
                low = (p.info["name"] or "").lower()
            except (ps.NoSuchProcess, ps.AccessDenied):
                continue
            if low in wanted:
                found.add(wanted[low])
    else:
        for _pid, pname, _mem in proc_tools._tasklist():
            if pname.lower() in wanted:
                found.add(wanted[pname.lower()])
    return found


def exe_paths(names):
    """Пути к .exe запущенных программ одним проходом по процессам: {имя в нижнем регистре, как в списке: путь}.
    Нужно до закрытия программ, чтобы потом их можно было запустить снова. Нет прав узнать путь: записи не будет."""
    wanted = {}
    for name in names:
        low = normalize(name).lower()
        if low:
            wanted[low] = low
            wanted[low if low.endswith(".exe") else low + ".exe"] = low
    found = {}
    ps = proc_tools._psutil()
    if not wanted or ps is None:
        return found
    for p in ps.process_iter(["name", "exe"]):
        try:
            key = wanted.get((p.info["name"] or "").lower())
            if key and key not in found and p.info["exe"]:
                found[key] = p.info["exe"]
        except (ps.NoSuchProcess, ps.AccessDenied):
            continue
    return found


def close_programs(names):
    """Закрыть программы из списка. Возвращает (сколько процессов закрыто, список имён, которые не удалось закрыть,
    закрытые программы: [{"name", "path"}]; path пустой, если путь узнать не удалось)."""
    closed, failed, apps = 0, [], []
    names = [n for n in names if not is_protected(n)]
    paths = exe_paths(names)   # пути берём до закрытия: у закрытой программы их уже не спросить
    for name in names:
        count, error = proc_tools.kill_by_name(name)
        closed += count
        if count:
            apps.append({"name": normalize(name), "path": paths.get(normalize(name).lower(), "")})
        if error and not count and "не найден" not in error:  # «не найден» значит, что программа и так не запущена
            failed.append(name)
    return closed, failed, apps


def launch_program(path):
    """Запустить программу по пути к .exe (из её папки: так она находит свои файлы). Бросает OSError."""
    if not path or not os.path.isfile(path):
        raise FileNotFoundError(path or "")
    folder = os.path.dirname(path)
    try:
        os.startfile(path, cwd=folder)  # только Windows
    except TypeError:
        os.startfile(path)              # старый Python: без параметра cwd


def boost_priority(names, done=None):
    """Поднять приоритет запущенным играм из списка. done: множество уже обработанных PID (чтобы не дёргать каждый раз).
    Возвращает, сколько процессов получили приоритет."""
    ps = proc_tools._psutil()
    if ps is None or not names:
        return 0
    wanted = set()
    for name in names:
        low = normalize(name).lower()
        if low:
            wanted.update((low, low if low.endswith(".exe") else low + ".exe"))
    high = getattr(ps, "HIGH_PRIORITY_CLASS", None)
    if high is None:  # не Windows
        return 0
    count = 0
    for p in ps.process_iter(["pid", "name"]):
        try:
            if (p.info["name"] or "").lower() not in wanted:
                continue
            if done is not None:
                if p.info["pid"] in done:
                    continue
                done.add(p.info["pid"])
            p.nice(high)
            count += 1
        except (ps.NoSuchProcess, ps.AccessDenied):
            pass
    return count


def as_names(names):
    """Одно имя или несколько: всегда список."""
    if names is None:
        return []
    return [names] if isinstance(names, str) else list(names)


def pids_of(names):
    """PID всех запущенных процессов с этим именем (game.exe) или с любым из имён списка."""
    wanted = set()
    for name in as_names(names):
        low = normalize(name).lower()
        if low:
            wanted.update((low, low if low.endswith(".exe") else low + ".exe"))
    if not wanted:
        return set()
    found = set()
    ps = proc_tools._psutil()
    if ps is not None:
        for p in ps.process_iter(["pid", "name"]):
            try:
                if (p.info["name"] or "").lower() in wanted:
                    found.add(p.info["pid"])
            except (ps.NoSuchProcess, ps.AccessDenied):
                continue
    else:
        for pid, pname, _mem in proc_tools._tasklist():
            if pname.lower() in wanted:
                found.add(int(pid))
    return found


def request_close(names):
    """Вежливо закрыть окна программы (или нескольких процессов игры), как крестиком: игра успевает сохраниться и выйти сама.
    Возвращает, скольким окнам отправлен запрос (0: окон нет или это не Windows)."""
    names = [n for n in as_names(names) if not is_protected(n)]
    if sys.platform != "win32" or not names:
        return 0
    pids = pids_of(names)
    pids.discard(os.getpid())
    if not pids:
        return 0
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    sent = [0]
    enum_proc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def callback(hwnd, _lparam):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and user32.IsWindowVisible(hwnd):
            user32.PostMessageW(hwnd, 0x0010, 0, 0)   # WM_CLOSE
            sent[0] += 1
        return True

    user32.EnumWindows(enum_proc(callback), 0)
    return sent[0]


def force_close(names):
    """Принудительно завершить все процессы программы (или всех процессов игры). Возвращает (сколько завершено,
    ошибка или None). Защищённые системные процессы не трогаем."""
    names = as_names(names)
    if not names or all(is_protected(n) for n in names):
        return 0, "protected"
    total, error = 0, None
    for name in names:
        if is_protected(name):
            continue
        count, err = proc_tools.kill_by_name(name)
        total += count
        if err and not count and "не найден" not in err:
            error = err
    return total, (None if total else error)


def power_available():
    return powerplan.active_scheme() is not None


def exe_path(name):
    """Полный путь к запущенной программе по имени процесса (game.exe) или пустая строка, если не нашли."""
    low = normalize(name).lower()
    ps = proc_tools._psutil()
    if not low or ps is None:
        return ""
    wanted = {low, low if low.endswith(".exe") else low + ".exe"}
    for p in ps.process_iter(["name", "exe"]):
        try:
            if (p.info["name"] or "").lower() in wanted and p.info["exe"]:
                return p.info["exe"]
        except (ps.NoSuchProcess, ps.AccessDenied):
            continue
    return ""


def game_exes(game):
    """Имена процессов одной игры из библиотеки: её .exe и привязанные дополнительные (игры Steam, Epic и других
    лаунчеров запускаются через лаунчер, а процесс у игры другой). Если у карточки стоит launcher_only, её собственный
    .exe нужен только для запуска, а о работе игры говорят одни дополнительные имена."""
    names, seen = [], set()
    main = os.path.basename((game.get("path") or "").replace("\\", "/")) or game.get("exe") or ""
    extra = [e for e in (game.get("extra") or []) if isinstance(e, str)]
    parts = (extra if (game.get("launcher_only") and extra) else [main] + extra)
    for raw in parts:
        name = normalize(raw)
        low = name.lower()
        key = low if low.endswith(".exe") else low + ".exe"   # game и game.exe — одно и то же
        if name and key != ".exe" and key not in seen:
            seen.add(key)
            names.append(name)
    return names


def is_game_running(game, running):
    """Запущена ли игра: любое из её имён процессов есть среди running (имена в нижнем регистре)."""
    return any(name.lower() in running for name in game_exes(game))


def library_names(library):
    """Имена процессов игр из библиотеки (для списка perf_games, по которому работают приоритет и автовключение)."""
    names, seen = [], set()
    for game in library:
        for name in game_exes(game):
            key = name.lower() if name.lower().endswith(".exe") else name.lower() + ".exe"
            if key not in seen:
                seen.add(key)
                names.append(name)
    return names
