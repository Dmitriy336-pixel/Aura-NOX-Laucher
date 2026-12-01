"""Обои и стекло главного окна: данные темы и картинки. Здесь нет Qt: всё считает PIL, поэтому модуль легко проверять отдельно.

Что лежит в теме:
  wallpaper.png (или .webp .jpg .jpeg)      обои для обеих тем; для светлой и тёмной по отдельности: wallpaper_light, wallpaper_dark
  theme.json, блок "background":  {"fit": cover|contain|stretch|tile|center, "zoom": 50..300, "off_x": -100..100, "off_y": -100..100,
                              "blur": 0..100, "dim": 0..100}
              fit: как обои ложатся на окно; zoom: дополнительное растяжение в процентах (100 — как вписано, больше —
              крупнее и с обрезкой краёв, меньше — мельче, пустое место заливается цветом окна);
              off_x / off_y: сдвиг обоев в процентах от запаса картинки (0 по центру, плюс — вправо и вниз, на краях запаса
              обои упираются в край окна, пустоты не остаётся);
              rotate: off | random | daytime, смена обоев из подпапки wallpapers темы (random: случайная, daytime: сутки
              поровну делятся между картинками по алфавиту; без картинок там остаются wallpaper.*);
              rotate_when: launch | show | hide, когда меняется случайная картинка (launch: только при запуске лаунчера,
              show: при каждом показе окна, hide: когда окно закрыли или свернули, к следующему показу обои уже новые);
              blur: размытие обоев; dim: насколько обои затемняются (на светлой теме осветляются)
  theme.json, блок "glass":       {"enabled": bool, "opacity": 0..100, "blur": 0..100,
                                   "tiles": bool, "buttons": bool, "item_opacity": 0..100,
                                   "edge": 0..100, "grain": 0..100, "windows": bool, "base": desktop|color}
              enabled: боковая панель становится «стеклом»; opacity: сколько на ней цвета панели (0 прозрачная, 100 сплошная);
              blur: размытие того, что видно сквозь стекло;
              tiles / buttons: стеклянными становятся плитки / кнопки боковой панели (кнопкам нужна стеклянная панель);
              item_opacity: сколько на плитках и кнопках их собственного цвета (0 прозрачные, 100 сплошные);
              windows: окна настроек, заметок и производительности получают стеклянный фон (их области прокрутки и
              боковые списки становятся прозрачными, карточки и поля остаются сплошными);
              edge: яркость тонкой кромки стеклянных частей (0 без кромки); grain: зерно на стекле (0 гладкое).
              base: что видно сквозь стекло, когда обоев нет. desktop: размытый рабочий стол (снимок экрана делает само окно,
              backdrop_view.py), окно при этом просвечивает; color: просто цвет окна, окно остаётся сплошным.
Без обоев и с base = desktop стекло показывает размытый рабочий стол."""
import datetime
import os
import random

from PIL import Image, ImageChops, ImageDraw, ImageFilter

WALLPAPER_BASE = "wallpaper"
WALLPAPER_EXTS = (".png", ".webp", ".jpg", ".jpeg")
FITS = ("cover", "contain", "stretch", "tile", "center")
ZOOM_MIN, ZOOM_MAX = 50, 300   # растяжение обоев, %
ROTATES = ("off", "random", "daytime")   # смена обоев из папки wallpapers: нет / случайная / по времени суток
ROTATE_WHENS = ("launch", "show", "hide")  # когда меняется случайная картинка: запуск лаунчера / показ окна / закрытие окна
POOL_DIR = "wallpapers"                    # подпапка темы с набором обоев для смены
BG_DEFAULTS = {"fit": "cover", "zoom": 100, "off_x": 0, "off_y": 0, "blur": 0, "dim": 25, "rotate": "off",
               "rotate_when": "hide"}
GLASS_BASES = ("desktop", "color")   # что под стеклом без обоев: размытый рабочий стол / цвет окна
GLASS_DEFAULTS = {"enabled": False, "opacity": 55, "blur": 60, "tiles": False, "buttons": False, "item_opacity": 55,
                  "edge": 40, "grain": 0, "windows": False, "base": "desktop"}
MAX_ZOOM_PIXELS = 24_000_000   # холст растяжения больше этого строить не будем (память)
MAX_SIDE = 3840        # обои крупнее уменьшаются: так быстрее и меньше памяти, а на экране разницы нет
BLUR_PART = 0.04       # радиус размытия при силе 100: эта доля короткой стороны картинки
SNAPSHOT_DOWNSCALE = 4  # снимок экрана размываем в уменьшенном виде


def _number(value, lo, hi, default):
    """Целое число из theme.json в пределах lo..hi или default."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not lo <= value <= hi:
        return default
    return int(round(value))


def valid_background(raw):
    """Блок "background" темы: только известные ключи и допустимые значения, остальное стандартное."""
    out = dict(BG_DEFAULTS)
    if isinstance(raw, dict):
        if raw.get("fit") in FITS:
            out["fit"] = raw["fit"]
        out["zoom"] = _number(raw.get("zoom"), ZOOM_MIN, ZOOM_MAX, out["zoom"])
        out["off_x"] = _number(raw.get("off_x"), -100, 100, out["off_x"])
        out["off_y"] = _number(raw.get("off_y"), -100, 100, out["off_y"])
        out["blur"] = _number(raw.get("blur"), 0, 100, out["blur"])
        out["dim"] = _number(raw.get("dim"), 0, 100, out["dim"])
        if raw.get("rotate") in ROTATES:
            out["rotate"] = raw["rotate"]
        if raw.get("rotate_when") in ROTATE_WHENS:
            out["rotate_when"] = raw["rotate_when"]
    return out


def valid_glass(raw):
    """Блок "glass" темы."""
    out = dict(GLASS_DEFAULTS)
    if isinstance(raw, dict):
        for flag in ("enabled", "tiles", "buttons", "windows"):
            if isinstance(raw.get(flag), bool):
                out[flag] = raw[flag]
        out["opacity"] = _number(raw.get("opacity"), 0, 100, out["opacity"])
        out["blur"] = _number(raw.get("blur"), 0, 100, out["blur"])
        out["item_opacity"] = _number(raw.get("item_opacity"), 0, 100, out["item_opacity"])
        out["edge"] = _number(raw.get("edge"), 0, 100, out["edge"])
        out["grain"] = _number(raw.get("grain"), 0, 100, out["grain"])
        if raw.get("base") in GLASS_BASES:
            out["base"] = raw["base"]
    return out


def find_wallpaper(folder, mode):
    """Файл обоев в папке темы для режима "light" или "dark" (свой, а если его нет, общий) или ""."""
    if not folder:
        return ""
    for base in (f"{WALLPAPER_BASE}_{mode}", WALLPAPER_BASE):
        for ext in WALLPAPER_EXTS:
            path = os.path.join(folder, base + ext)
            if os.path.isfile(path):
                return path
    return ""


_roll = random.random()   # 0..1: какая картинка набора «выпала» случайной; одно на запуск, пока его не перебросят


def current_roll():
    return _roll


def reroll(count):
    """Перебрасывает случайный выбор: при count > 1 выпадает другая картинка, чем сейчас (одна и та же дважды подряд
    раздражает). Возвращает новое число 0..1."""
    global _roll
    count = max(1, int(count))
    if count == 1:
        _roll = random.random()
    else:
        now = min(count - 1, int(_roll * count))
        index = random.randrange(count - 1)
        index += index >= now      # любая, кроме текущей
        _roll = (index + 0.5) / count
    return _roll


def ensure_pool_dir(folder):
    """Создаёт подпапку wallpapers в папке темы, если её нет. Возвращает путь или "" (нет папки темы или нет прав)."""
    if not folder or not os.path.isdir(folder):
        return ""
    path = os.path.join(folder, POOL_DIR)
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        return ""
    return path


def wallpaper_pool(folder, mode):
    """Картинки набора в подпапке wallpapers темы по алфавиту. Файлы с _light или _dark в имени берутся только
    для своего режима, остальные для обоих."""
    base = os.path.join(folder, POOL_DIR) if folder else ""
    try:
        names = sorted(os.listdir(base)) if base else []
    except OSError:
        return []
    other = "_dark" if mode == "light" else "_light"
    out = []
    for name in names:
        stem, ext = os.path.splitext(name)
        if ext.lower() in WALLPAPER_EXTS and not stem.lower().endswith(other) and os.path.isfile(os.path.join(base, name)):
            out.append(os.path.join(base, name))
    return out


def pick_wallpaper(folder, mode, rotate="off", now=None, roll=None):
    """Обои, которые сейчас показывает тема: из набора wallpapers (random: по числу roll, а без него по текущему
    броску current_roll(); daytime: сутки поровну делятся между картинками по алфавиту) или, если смены нет или набор
    пуст, обычные wallpaper.* (find_wallpaper)."""
    pool = wallpaper_pool(folder, mode) if rotate in ("random", "daytime") else []
    if not pool:
        return find_wallpaper(folder, mode)
    if rotate == "random":
        return pool[min(len(pool) - 1, int((_roll if roll is None else roll) * len(pool)))]
    now = now or datetime.datetime.now()
    hours = now.hour + now.minute / 60
    return pool[min(len(pool) - 1, int(hours * len(pool) / 24))]


def hex_rgb(color):
    """Цвет "#rrggbb" -> (r, g, b)."""
    return tuple(int(color[i:i + 2], 16) for i in (1, 3, 5))


def open_source(path):
    """Обои как картинка PIL (RGB), уменьшенная до MAX_SIDE, или None, если файл не читается."""
    try:
        with Image.open(path) as opened:
            opened.load()
            image = opened.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError):
        return None
    flat = Image.new("RGBA", image.size, (0, 0, 0, 255))   # прозрачные места обоев становятся чёрными
    flat.alpha_composite(image)
    image = flat.convert("RGB")
    if max(image.size) > MAX_SIDE:
        image.thumbnail((MAX_SIDE, MAX_SIDE), Image.LANCZOS)
    return image


def _place(image, size, fill, off_x, off_y):
    """Кладёт image на холст size. Картинка больше окна: окно смотрит на её часть, off 0 по центру, плюс сдвигает обои
    вправо или вниз, на краях запаса обои упираются в край окна. Меньше окна: двигается в пределах свободного места,
    остальное цвет fill."""
    w, h = size
    iw, ih = image.size
    x = -round((iw - w) * (1 - off_x / 100) / 2) if iw >= w else round((w - iw) * (1 + off_x / 100) / 2)
    y = -round((ih - h) * (1 - off_y / 100) / 2) if ih >= h else round((h - ih) * (1 + off_y / 100) / 2)
    canvas = Image.new("RGB", (w, h), tuple(fill))
    canvas.paste(image, (x, y))
    return canvas


def fit_image(source, size, fit, fill, zoom=100, offset=(0, 0)):
    """Обои размером ровно size: cover заполняет окно с обрезкой, contain вписывает целиком, stretch растягивает,
    tile кладёт плиткой, center ставит по центру без масштаба. Пустые места заливаются цветом fill.
    zoom (ZOOM_MIN..ZOOM_MAX, %): дополнительное растяжение поверх fit, offset (x, y в процентах -100..100): сдвиг обоев.
    Растяжение сразу строит нужную картинку из исходной, поэтому резкость не страдает."""
    w, h = max(1, int(size[0])), max(1, int(size[1]))
    sw, sh = source.size
    z = max(ZOOM_MIN, min(ZOOM_MAX, zoom)) / 100
    ox, oy = max(-100, min(100, offset[0])), max(-100, min(100, offset[1]))

    def scaled(nw, nh):
        nw, nh = max(1, round(nw)), max(1, round(nh))
        if nw * nh > MAX_ZOOM_PIXELS:   # слишком большая картинка для памяти: чуть уменьшаем, растяжение будет немного слабее
            f = (MAX_ZOOM_PIXELS / (nw * nh)) ** 0.5
            nw, nh = max(1, round(nw * f)), max(1, round(nh * f))
        return source.resize((nw, nh), Image.LANCZOS)

    if fit == "stretch":
        return _place(scaled(w * z, h * z), (w, h), fill, ox, oy)
    if fit == "contain":
        k = min(w / sw, h / sh) * z
        return _place(scaled(sw * k, sh * k), (w, h), fill, ox, oy)
    if fit == "center":
        return _place(scaled(sw * z, sh * z), (w, h), fill, ox, oy)
    if fit == "tile":
        tile = scaled(sw * z, sh * z)
        tw, th = tile.size
        canvas = Image.new("RGB", (w, h), tuple(fill))
        x0 = round(ox * w / 200) % tw - tw    # плитки ползут вместе с обоями и повторяются без стыков
        y0 = round(oy * h / 200) % th - th
        for y in range(y0, h, th):
            for x in range(x0, w, tw):
                canvas.paste(tile, (x, y))
        return canvas
    k = max(w / sw, h / sh) * z   # cover
    return _place(scaled(sw * k, sh * k), (w, h), fill, ox, oy)


_noise = {}


def _noise_layer(size):
    """Шум зерна нужного размера. Считается один раз на размер: и быстрее, и зерно не мерцает, когда крутят другие ползунки."""
    if size not in _noise:
        if len(_noise) >= 4:
            _noise.pop(next(iter(_noise)))
        _noise[size] = Image.effect_noise(size, 48)
    return _noise[size]


def add_grain(image, strength):
    """Мелкое зерно на картинке (матовость стекла). strength 0..100, 0 картинка как есть."""
    if strength <= 0:
        return image
    noise = _noise_layer(image.size)
    layer = ImageChops.overlay(image, Image.merge("RGB", (noise, noise, noise)))
    return Image.blend(image, layer, min(100, strength) / 100 * 0.6)


def edge_alpha(glass):
    """Прозрачность (0..255) тонкой кромки стеклянных частей по настройке edge."""
    return round(1.4 * max(0, min(100, glass.get("edge", 40))))


_blur_cache = {}              # (id картинки, сила) -> (картинка, размытая копия)
BLUR_CACHE_PIXELS = 12_000_000  # сколько пикселей держим в кэше размытия (картинка в кэше жива, поэтому id не повторится)


def blur_image(image, strength):
    """Размытая копия того же размера; одну и ту же картинку с той же силой считаем один раз: обои под плитками,
    стекло панели и стекло плиток размывают одно и то же, а ползунок плотности размытие не меняет.
    Возвращённую картинку менять нельзя."""
    if strength <= 0:
        return image
    key = (id(image), strength)
    hit = _blur_cache.get(key)
    if hit is not None:
        return hit[1]
    result = _blur_image(image, strength)
    _blur_cache[key] = (image, result)
    while len(_blur_cache) > 1 and sum(v[1].width * v[1].height for v in _blur_cache.values()) > BLUR_CACHE_PIXELS:
        _blur_cache.pop(next(iter(_blur_cache)))
    return result


def _blur_image(image, strength):
    """Размытая копия того же размера. strength 0..100: от нуля до радиуса BLUR_PART короткой стороны.
    Размываем уменьшенную копию: результат на глаз тот же, а считается в разы быстрее."""
    w, h = image.size
    radius = min(w, h) * BLUR_PART * min(100, strength) / 100
    factor = 4 if radius >= 8 else (2 if radius >= 3 else 1)
    small = image.resize((max(1, w // factor), max(1, h // factor)), Image.BILINEAR) if factor > 1 else image
    small = small.filter(ImageFilter.GaussianBlur(radius / factor))
    return small.resize((w, h), Image.BILINEAR) if factor > 1 else small


def blur_snapshot(image, strength):
    """Снимок экрана для стекла: уменьшенная в SNAPSHOT_DOWNSCALE раз размытая копия (растягивает обратно Qt)."""
    return blur_image(image.reduce(SNAPSHOT_DOWNSCALE), strength)


def tint(image, rgb, percent):
    """Подмешивает цвет rgb: percent 0..100 (0 картинка как есть, 100 сплошной цвет)."""
    percent = max(0, min(100, percent))
    if percent == 0:
        return image
    return Image.blend(image, Image.new("RGB", image.size, tuple(rgb)), percent / 100)


def main_layer(source, size, bg, fill, shade, fitted=None):
    """Обои под плитками: вписаны, размыты по bg["blur"] и затемнены (shade: чёрный или белый) по bg["dim"].
    fitted: уже вписанная картинка, если она есть (чтобы при смене размытия не вписывать заново)."""
    image = fitted if fitted is not None else fit_image(source, size, bg["fit"], fill, bg["zoom"], (bg["off_x"], bg["off_y"]))
    return tint(blur_image(image, bg["blur"]), shade, bg["dim"])


def frost_layer(source, size, glass, fill, panel, bg, fitted=None):
    """Матовое стекло панели: те же обои, так же вписанные (bg: fit, zoom, сдвиг), но без затемнения; размыты по
    glass["blur"], подкрашены цветом панели и чуть зернисты."""
    image = fitted if fitted is not None else fit_image(source, size, bg["fit"], fill, bg["zoom"], (bg["off_x"], bg["off_y"]))
    return add_grain(tint(blur_image(image, glass["blur"]), panel, glass["opacity"]), glass["grain"])


def item_layer(source, size, glass, bg, fill, shade, fitted=None):
    """То, что видно сквозь стеклянные плитки и кнопки: обои, как под плитками (вписаны и затемнены), но размытые
    по glass["blur"]. Цвет самой плитки поверх кладёт тот, кто её рисует."""
    image = fitted if fitted is not None else fit_image(source, size, bg["fit"], fill, bg["zoom"], (bg["off_x"], bg["off_y"]))
    return add_grain(tint(blur_image(image, glass["blur"]), shade, bg["dim"]), glass["grain"])


def flat_image(size, rgb):
    """Одноцветная картинка (стекло без обоев на цвете окна)."""
    return Image.new("RGB", (max(1, int(size[0])), max(1, int(size[1]))), tuple(rgb))


_sample = {}


def sample_desktop(size):
    """Образец рабочего стола для предпросмотра стекла (в редакторе настоящего снимка экрана нет):
    градиент с цветными пятнами, на которых хорошо видно размытие."""
    key = (int(size[0]), int(size[1]))
    if key not in _sample:
        w, h = key
        base = Image.new("RGB", key)
        draw = ImageDraw.Draw(base)
        for y in range(h):
            t = y / max(1, h - 1)
            draw.line([(0, y), (w, y)], fill=(round(40 + 90 * t), round(90 - 30 * t), round(160 - 20 * t)))
        for cx, cy, r, color in ((0.18, 0.30, 0.20, (240, 170, 60)), (0.55, 0.70, 0.26, (70, 200, 160)),
                                 (0.82, 0.25, 0.18, (230, 90, 140)), (0.40, 0.15, 0.10, (250, 250, 250)),
                                 (0.92, 0.80, 0.12, (110, 80, 220))):
            rad = r * min(w, h)
            draw.ellipse([cx * w - rad, cy * h - rad, cx * w + rad, cy * h + rad], fill=color)
        _sample[key] = base
    return _sample[key]
