"""Сопряжённые Bluetooth-устройства: список, подключение, отключение (Win32 bthprops.cpl через ctypes).

Подключение работает через включение аудиослужб устройства (A2DP, гарнитура, hands-free): так подключаются
наушники и колонки. Устройство должно быть уже сопряжено в Windows. Мыши и клавиатуры на BLE этим способом
не подключаются: им достаточно включённого Bluetooth, они подключаются сами."""
import ctypes
import time
import uuid
from ctypes import wintypes

_SERVICES = [  # A2DP sink, Headset, Hands-free, AVRCP target
    "0000110b-0000-1000-8000-00805f9b34fb",
    "00001108-0000-1000-8000-00805f9b34fb",
    "0000111e-0000-1000-8000-00805f9b34fb",
    "0000110c-0000-1000-8000-00805f9b34fb",
]


class _SystemTime(ctypes.Structure):
    _fields_ = [(n, wintypes.WORD) for n in
                ("year", "month", "weekday", "day", "hour", "minute", "second", "ms")]


class _DeviceInfo(ctypes.Structure):  # BLUETOOTH_DEVICE_INFO
    _fields_ = [("dwSize", wintypes.DWORD), ("address", ctypes.c_ulonglong), ("device_class", wintypes.ULONG),
                ("connected", wintypes.BOOL), ("remembered", wintypes.BOOL), ("authenticated", wintypes.BOOL),
                ("last_seen", _SystemTime), ("last_used", _SystemTime), ("name", ctypes.c_wchar * 248)]


class _SearchParams(ctypes.Structure):  # BLUETOOTH_DEVICE_SEARCH_PARAMS
    _fields_ = [("dwSize", wintypes.DWORD), ("return_authenticated", wintypes.BOOL),
                ("return_remembered", wintypes.BOOL), ("return_unknown", wintypes.BOOL),
                ("return_connected", wintypes.BOOL), ("issue_inquiry", wintypes.BOOL),
                ("timeout_multiplier", ctypes.c_ubyte), ("radio", wintypes.HANDLE)]


class _Guid(ctypes.Structure):
    _fields_ = [("d1", wintypes.DWORD), ("d2", wintypes.WORD), ("d3", wintypes.WORD), ("d4", ctypes.c_ubyte * 8)]


def _lib():
    lib = ctypes.WinDLL("bthprops.cpl")  # на не-Windows даст ошибку: вызывающий её ловит
    lib.BluetoothFindFirstDevice.argtypes = [ctypes.POINTER(_SearchParams), ctypes.POINTER(_DeviceInfo)]
    lib.BluetoothFindFirstDevice.restype = wintypes.HANDLE
    lib.BluetoothFindNextDevice.argtypes = [wintypes.HANDLE, ctypes.POINTER(_DeviceInfo)]
    lib.BluetoothFindNextDevice.restype = wintypes.BOOL
    lib.BluetoothFindDeviceClose.argtypes = [wintypes.HANDLE]
    lib.BluetoothFindDeviceClose.restype = wintypes.BOOL
    lib.BluetoothSetServiceState.argtypes = [wintypes.HANDLE, ctypes.POINTER(_DeviceInfo),
                                             ctypes.POINTER(_Guid), wintypes.DWORD]
    lib.BluetoothSetServiceState.restype = wintypes.DWORD
    return lib


def devices():
    """Сопряжённые устройства: [(имя, подключено_ли, _DeviceInfo)]. Пустой список, если Bluetooth недоступен."""
    try:
        lib = _lib()
    except (OSError, AttributeError):
        return []
    params = _SearchParams()
    params.dwSize = ctypes.sizeof(_SearchParams)
    params.return_authenticated = params.return_remembered = params.return_connected = 1
    info = _DeviceInfo()
    info.dwSize = ctypes.sizeof(_DeviceInfo)
    handle = lib.BluetoothFindFirstDevice(ctypes.byref(params), ctypes.byref(info))
    found = []
    if not handle:
        return found
    try:
        while True:
            if info.name:
                found.append((info.name, bool(info.connected), _DeviceInfo.from_buffer_copy(info)))
            info.dwSize = ctypes.sizeof(_DeviceInfo)
            if not lib.BluetoothFindNextDevice(handle, ctypes.byref(info)):
                break
    finally:
        lib.BluetoothFindDeviceClose(handle)
    return found


def find(name):
    """Устройство по имени: точное совпадение важнее части названия. None, если нет."""
    q = name.strip().lower()
    items = devices()
    return (next((d for d in items if d[0].lower() == q), None)
            or next((d for d in items if q and q in d[0].lower()), None))


def _set_services(info, enable):
    """Включить или выключить аудиослужбы устройства. True, если хоть одна приняла команду."""
    lib = _lib()
    ok = False
    for text in _SERVICES:
        guid = _Guid.from_buffer_copy(uuid.UUID(text).bytes_le)
        if lib.BluetoothSetServiceState(None, ctypes.byref(info), ctypes.byref(guid), 1 if enable else 0) == 0:
            ok = True
    return ok


def connect(name):
    """Подключить сопряжённое устройство. Возвращает (ok, ключ_результата, имя): 'done' | 'already' | 'none' | 'fail'."""
    device = find(name)
    if not device:
        return False, "none", name
    dev_name, connected, info = device
    if connected:
        return True, "already", dev_name
    _set_services(info, False)  # сначала сбрасываем: так Windows заново открывает соединение
    time.sleep(0.4)
    if _set_services(info, True):
        return True, "done", dev_name
    return False, "fail", dev_name


def wait_connected(name, timeout=12):
    """Ждать, пока устройство станет подключённым (служба принимает команду сразу, а соединение открывается дольше).
    True, если подключилось; False, если за timeout секунд не вышло."""
    deadline = time.time() + timeout
    while True:
        device = find(name)
        if device and device[1]:
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.7)


def _wait_disconnected(name, seconds):
    """Ждать, пока устройство станет неподключённым. True, если стало."""
    deadline = time.time() + seconds
    while True:
        device = find(name)
        if device is None or not device[1]:
            return True
        if time.time() >= deadline:
            return False
        time.sleep(0.5)


def disconnect(name, attempts=3):
    """Отключить устройство, не удаляя сопряжение. Те же ключи результата, плюс 'already' (уже отключено).
    Ответ Windows на выключение служб ненадёжен: она то отвечает ошибкой, хотя устройство вот-вот отключится, то
    наоборот принимает команду, а соединение остаётся. Поэтому верим только состоянию устройства: повторяем
    команду и ждём, пока оно действительно перестанет быть подключённым (до нескольких секунд)."""
    device = find(name)
    if not device:
        return False, "none", name
    dev_name, connected, info = device
    if not connected:
        return True, "already", dev_name
    for _ in range(attempts):
        try:
            _set_services(info, False)
        except OSError:
            pass
        if _wait_disconnected(dev_name, 4):
            return True, "done", dev_name
        fresh = find(dev_name)  # описание устройства могло устареть
        if fresh:
            info = fresh[2]
    return False, "fail", dev_name
