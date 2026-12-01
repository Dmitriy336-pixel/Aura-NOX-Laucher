"""Работа с папками тем для страницы «Темы»: добавить готовую, создать свою, картинка-превью карточки.
Отделено от theme.py, чтобы тот оставался чистым генератором QSS."""
import json
import os
import re
import posixpath
import shutil
import zipfile

from PySide6.QtCore import QRectF, Qt
from PySide6.QtCore import QPointF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap, QPolygonF

import backdrop
import theme
from i18n import tr

PREVIEW_FILES = ("preview.png", "preview.webp", "preview.jpg")
_cache = {}


def clear_previews():
    _cache.clear()


def add_theme(src):
    """Копирует папку темы в themes. Возвращает (имя папки, None) или (None, текст ошибки)."""
    src = os.path.normpath(src)
    if not os.path.isfile(os.path.join(src, "theme.json")):
        return None, tr("В выбранной папке нет theme.json")
    name = os.path.basename(src)
    if name == theme.DEFAULT_NAME or name.startswith(("_", ".")):
        return None, tr("Недопустимое имя папки темы")
    if os.path.normcase(os.path.dirname(src)) == os.path.normcase(os.path.normpath(theme.THEMES_DIR)):
        return name, None  # папка уже лежит в themes
    dest = os.path.join(theme.THEMES_DIR, name)
    if os.path.exists(dest):
        return None, tr('Тема «{name}» уже есть в папке themes', name=name)
    try:
        os.makedirs(theme.THEMES_DIR, exist_ok=True)
        shutil.copytree(src, dest)
    except OSError as e:
        return None, str(e)
    return name, None


def create_theme(title):
    """Создаёт тему-копию стандартной с полным списком цветов. Возвращает (имя папки, None) или (None, ошибка)."""
    title = (title or "").strip()
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title).strip(" .")[:40]
    if not name or name.startswith(("_", ".")) or name == theme.DEFAULT_NAME:
        return None, tr("Недопустимое название темы")
    dest = os.path.join(theme.THEMES_DIR, name)
    if os.path.exists(dest):
        return None, tr('Тема «{name}» уже есть в папке themes', name=name)
    data = {
        "name": title,
        "auto_contrast": True,  # почти сливающийся с фоном текст лаунчер заменяет на читаемый; false: ровно как в файле
        "colors": {key: list(pair) for key, pair in theme.COLORS.items()},
        "shapes": dict(theme.SHAPES),
        "fonts": {"family": "Segoe UI", "size": 13, "icon_family": theme.DEFAULT_ICON_FONT,
                  "tile_family": "", "notes_family": ""},  # пустое: общий шрифт
        "tiles": {"palette": list(theme.TILE_COLORS)},
    }
    try:
        os.makedirs(dest)
        with open(os.path.join(dest, "theme.json"), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except OSError as e:
        return None, str(e)
    backdrop.ensure_pool_dir(dest)   # подпапка wallpapers для набора обоев сразу на месте
    return name, None


def _unique_folder(base):
    name, n = base, 1
    while os.path.exists(os.path.join(theme.THEMES_DIR, name)):
        n += 1
        name = f"{base} {n}"
    return name


def _write_title(folder, title):
    path = os.path.join(theme.THEMES_DIR, folder, "theme.json")
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    data["name"] = title
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, path)


def copy_theme(folder, title):
    """Копия темы вместе с её картинками. Стандартная копируется в полный theme.json. Возвращает (папка, None) или (None, ошибка)."""
    if folder == theme.DEFAULT_NAME:
        return create_theme(title + tr(" (копия)"))
    base = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", title + tr(" копия")).strip(" .")[:40] or "theme"
    name = _unique_folder(base)
    try:
        shutil.copytree(os.path.join(theme.THEMES_DIR, folder), os.path.join(theme.THEMES_DIR, name))
        _write_title(name, title + tr(" (копия)"))
    except (OSError, ValueError) as e:
        shutil.rmtree(os.path.join(theme.THEMES_DIR, name), ignore_errors=True)
        return None, str(e)
    return name, None


def rename_theme(folder, title):
    """Меняет название темы (папка остаётся). Возвращает None или текст ошибки."""
    title = (title or "").strip()
    if folder == theme.DEFAULT_NAME or not title:
        return tr("Недопустимое название темы")
    try:
        _write_title(folder, title)
    except (OSError, ValueError) as e:
        return str(e)
    return None


def delete_theme(folder):
    """Удаляет папку темы. Возвращает None или текст ошибки."""
    if folder == theme.DEFAULT_NAME or folder.startswith(("_", ".")) or not os.path.isfile(os.path.join(theme.THEMES_DIR, folder, "theme.json")):
        return tr("Эту тему удалить нельзя")
    try:
        shutil.rmtree(os.path.join(theme.THEMES_DIR, folder))
    except OSError as e:
        return str(e)
    return None


ZIP_EXTS = (".json", ".png", ".webp", ".jpg", ".jpeg", ".txt", ".md")
ZIP_MAX_FILES = 200
ZIP_MAX_BYTES = 30 * 1024 * 1024


def export_theme(folder, zip_path):
    """Пакует папку темы в zip (файлы лежат в корне архива). Возвращает None или текст ошибки."""
    src = os.path.join(theme.THEMES_DIR, folder)
    if folder == theme.DEFAULT_NAME or not os.path.isfile(os.path.join(src, "theme.json")):
        return tr("Стандартную тему экспортировать нельзя: сначала сделай из неё свою копию.")
    try:
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
            for root, dirs, files in os.walk(src):
                dirs[:] = [d for d in dirs if not d.startswith(("_", "."))]
                for name in files:
                    if name.endswith(".tmp") or name.startswith("."):
                        continue
                    full = os.path.join(root, name)
                    z.write(full, os.path.relpath(full, src).replace(os.sep, "/"))
    except OSError as e:
        return str(e)
    return None


def import_theme(zip_path):
    """Распаковывает тему из zip в themes. Возвращает (имя папки, None) или (None, текст ошибки).
    Архив проверяется: только безопасные пути, ограниченное число и размер файлов, только картинки и текст."""
    try:
        z = zipfile.ZipFile(zip_path)
    except (OSError, zipfile.BadZipFile):
        return None, tr("Это не zip-архив или он повреждён")
    with z:
        members = []
        for info in z.infolist():
            if info.is_dir():
                continue
            path = posixpath.normpath(info.filename.replace("\\", "/"))
            if path.startswith(("/", "../")) or path == ".." or ":" in path.split("/")[0] or "/." in "/" + path:
                return None, tr("В архиве небезопасные пути: {path}", path=info.filename)
            if os.path.splitext(path)[1].lower() not in ZIP_EXTS:
                continue   # лишнее (скрипты, программы) просто не распаковываем
            members.append((info, path))
        if not members or len(members) > ZIP_MAX_FILES or sum(i.file_size for i, _p in members) > ZIP_MAX_BYTES:
            return None, tr("В архиве слишком много файлов или он слишком большой для темы")
        jsons = sorted((p for _i, p in members if posixpath.basename(p) == "theme.json"), key=lambda p: p.count("/"))
        if not jsons:
            return None, tr("В архиве нет theme.json")
        prefix = posixpath.dirname(jsons[0])
        stem = os.path.splitext(os.path.basename(zip_path))[0]
        name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", prefix.split("/")[-1] if prefix else stem).strip(" .")[:40]
        if not name or name.startswith(("_", ".")) or name == theme.DEFAULT_NAME:
            name = "theme"
        base, n = name, 1
        while os.path.exists(os.path.join(theme.THEMES_DIR, name)):
            n += 1
            name = f"{base} {n}"
        dest = os.path.join(theme.THEMES_DIR, name)
        try:
            for info, path in members:
                if prefix and not path.startswith(prefix + "/"):
                    continue
                rel = path[len(prefix) + 1:] if prefix else path
                target = os.path.join(dest, *rel.split("/"))
                os.makedirs(os.path.dirname(target), exist_ok=True)
                with z.open(info) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out)
        except OSError as e:
            shutil.rmtree(dest, ignore_errors=True)
            return None, str(e)
    if theme._theme_json(name) is None:
        shutil.rmtree(dest, ignore_errors=True)
        return None, tr("theme.json в архиве повреждён")
    return name, None


def _draw_preview(folder, size):
    colors, shapes, tiles = theme.load(folder)
    pick = lambda key: QColor(theme._pick(colors[key], theme.current_mode()))
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setPen(Qt.PenStyle.NoPen)
    r = shapes["tile_radius"]
    p.setBrush(pick("window_bg"))
    p.drawRoundedRect(QRectF(0, 0, size, size), 10, 10)
    bar = size * 0.2
    p.setBrush(pick("panel_bg"))
    p.drawRoundedRect(QRectF(size - bar - 6, 6, bar, size - 12), 6, 6)
    cell = (size - bar - 6 - 6 - 8) / 2
    for i in range(4):
        x, y = 6 + (i % 2) * (cell + 8), 6 + (i // 2) * (cell + 8)
        p.setBrush(QColor(tiles[i % len(tiles)]))
        p.drawRoundedRect(QRectF(x, y, cell, cell), r, r)
    p.setBrush(pick("accent"))
    p.drawEllipse(QRectF(size - bar - 6 + bar / 2 - 5, 16, 10, 10))
    p.end()
    return pm


def preview(folder, size=96):
    """QPixmap карточки темы: preview.png из папки темы или нарисованный по цветам темы."""
    key = (folder, size)
    if key in _cache:
        return _cache[key]
    pm = None
    if folder != theme.DEFAULT_NAME:
        for fname in PREVIEW_FILES:
            path = os.path.join(theme.THEMES_DIR, folder, fname)
            if os.path.isfile(path):
                loaded = QPixmap(path)
                if not loaded.isNull():
                    pm = loaded.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                                       Qt.TransformationMode.SmoothTransformation)
                    break
    if pm is None:
        pm = _draw_preview(folder, size)
    _cache[key] = pm
    return pm


CARD_SCALE = 2   # превью карточки рисуется с запасом по резкости (экраны с масштабом)


def _cover(pm, w, h):
    """Картинка pm, заполняющая w×h с обрезкой по центру."""
    scaled = pm.scaled(w, h, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation)
    return scaled.copy((scaled.width() - w) // 2, (scaled.height() - h) // 2, w, h)


def _card_wallpaper(base, mode, bg, loaded):
    """QPixmap обоев темы для мини-окна режима mode или None. Если у темы обои меняются из подпапки wallpapers и своих
    одиночных нет, берётся первая картинка набора. loaded: уже прочитанные файлы (светлая и тёмная половины часто делят один)."""
    if not base:
        return None
    path = backdrop.find_wallpaper(base, mode)
    if not path and bg["rotate"] != "off":
        pool = backdrop.wallpaper_pool(base, mode)
        path = pool[0] if pool else ""
    if not path:
        return None
    if path not in loaded:
        loaded[path] = QPixmap(path)
    return None if loaded[path].isNull() else loaded[path]


def _draw_card(folder, w, h, mode, loaded=None):
    """Мини-окно лаунчера в цветах и формах темы для режима mode ("light" или "dark"): обои, боковая панель (стеклянная,
    если так задано в теме), плитки и кнопки."""
    colors, shapes, tiles = theme.load(folder)
    raw = theme._theme_json(folder) or {}
    bg, glass = backdrop.valid_background(raw.get("background")), backdrop.valid_glass(raw.get("glass"))
    pick = lambda key: QColor(theme._pick(colors[key], mode))
    base = os.path.join(theme.THEMES_DIR, folder) if folder != theme.DEFAULT_NAME else ""
    wall = _card_wallpaper(base, mode, bg, {} if loaded is None else loaded)
    wall = _cover(wall, w, h) if wall is not None else None

    pm = QPixmap(w * CARD_SCALE, h * CARD_SCALE)
    pm.setDevicePixelRatio(CARD_SCALE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
    p.setClipPath(clip)
    p.setPen(Qt.PenStyle.NoPen)
    p.fillRect(QRectF(0, 0, w, h), pick("window_bg"))
    if wall is not None:
        p.drawPixmap(0, 0, wall)
        shade = QColor(255, 255, 255) if mode == "light" else QColor(0, 0, 0)
        shade.setAlpha(round(255 * bg["dim"] / 100))
        p.fillRect(QRectF(0, 0, w, h), shade)

    pad, bar_w = 8, 46
    px = w - bar_w - pad                                   # боковая панель справа, как в лаунчере
    panel = pick("glass_tint") if glass["enabled"] else pick("panel_bg")
    if glass["enabled"] and wall is not None:
        panel.setAlpha(round(255 * glass["opacity"] / 100))
    p.setBrush(panel)
    pr = min(shapes.get("sidebar_panel_radius", 6), 14)
    p.drawRoundedRect(QRectF(px, pad, bar_w, h - 2 * pad), pr, pr)
    br = min(shapes["button_radius"], 8)
    p.setBrush(pick("accent"))
    p.drawEllipse(QRectF(px + bar_w / 2 - 6, pad + 8, 12, 12))
    for i in range(3):
        button = pick("button")
        if glass["buttons"] and glass["enabled"] and wall is not None:
            button.setAlpha(round(255 * glass["item_opacity"] / 100))
        p.setBrush(button)
        p.drawRoundedRect(QRectF(px + 6, pad + 28 + i * 20, bar_w - 12, 14), br, br)

    cols, rows, gap = 3, 2, 6
    cw = (px - pad - gap * cols) / cols
    ch = (h - 2 * pad - gap * (rows - 1)) / rows
    tr_ = min(shapes["tile_radius"], 12)
    for i in range(cols * rows):
        x, y = pad + (i % cols) * (cw + gap), pad + (i // cols) * (ch + gap)
        fill = QColor(tiles[i % len(tiles)])
        if glass["tiles"] and wall is not None:
            fill.setAlpha(round(255 * glass["item_opacity"] / 100))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(QRectF(x, y, cw, ch), tr_, tr_)
        bright = 0.299 * fill.red() + 0.587 * fill.green() + 0.114 * fill.blue()
        label = QColor(0, 0, 0, 150) if bright > 160 else QColor(255, 255, 255, 190)
        p.setBrush(label)
        p.drawRoundedRect(QRectF(x + 7, y + ch - 12, cw * 0.55, 4), 2, 2)
    p.end()
    return pm


def _diagonal(light, dark, w, h):
    """Две картинки одного размера в одной: светлая в левом верхнем углу, тёмная в правом нижнем, граница по диагонали."""
    pm = QPixmap(w * CARD_SCALE, h * CARD_SCALE)
    pm.setDevicePixelRatio(CARD_SCALE)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.drawPixmap(0, 0, dark)
    p.save()
    corner = QPolygonF([QPointF(0, 0), QPointF(w, 0), QPointF(0, h)])   # левый верхний треугольник
    clip = QPainterPath()
    clip.addPolygon(corner)
    clip.closeSubpath()
    p.setClipPath(clip)
    p.drawPixmap(0, 0, light)
    p.restore()
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(0, 0, w, h), 8, 8)
    p.setClipPath(clip)
    p.setPen(QPen(QColor(255, 255, 255, 110), 1.5))
    p.drawLine(QPointF(w, 0), QPointF(0, h))
    p.end()
    return pm


def card_preview(folder, w=208, h=124):
    """Превью карточки менеджера тем: preview.png из папки темы (по центру с обрезкой) или мини-окно по цветам темы,
    разрезанное по диагонали: слева сверху светлая тема, справа снизу тёмная (видно сразу обе)."""
    key = ("card", folder, w, h)
    if key in _cache:
        return _cache[key]
    pm = None
    if folder != theme.DEFAULT_NAME:
        for fname in PREVIEW_FILES:
            path = os.path.join(theme.THEMES_DIR, folder, fname)
            if os.path.isfile(path):
                loaded = QPixmap(path)
                if not loaded.isNull():
                    pm = _cover(loaded, w * CARD_SCALE, h * CARD_SCALE)
                    pm.setDevicePixelRatio(CARD_SCALE)
                    break
    if pm is None:
        loaded = {}
        pm = _diagonal(_draw_card(folder, w, h, "light", loaded), _draw_card(folder, w, h, "dark", loaded), w, h)
    _cache[key] = pm
    return pm
