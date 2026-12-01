"""Конвертор единиц для команды «конвертор»: длина, масса, температура, объём, скорость, площадь, данные, время.

Единицы принимаются в любом написании (ру/англ/укр), а показываются на языке интерфейса.
Категорию можно назвать («конвертор длина 5 км в мили») или не называть («конвертор 5 км в мили»)."""
import re
from decimal import Decimal

import i18n

# единица: (ключ, множитель к базовой, (символ ру, англ, укр), (название ру, англ, укр), другие написания через пробел)
# База: длина — метр, масса — кг, объём — литр, скорость — м/с, площадь — м², данные — байт, время — секунда.
_U = [
    ("length", (1, ("длина", "length", "довжина"), "len"), [
        ("km", 1000, ("км", "km", "км"), ("километр", "kilometre", "кілометр"), "км km километр километры километров кілометр kilometer kilometre kilometers"),
        ("m", 1, ("м", "m", "м"), ("метр", "metre", "метр"), "м m метр метры метров метри meter metre meters"),
        ("cm", 0.01, ("см", "cm", "см"), ("сантиметр", "centimetre", "сантиметр"), "см cm сантиметр сантиметры"),
        ("mm", 0.001, ("мм", "mm", "мм"), ("миллиметр", "millimetre", "міліметр"), "мм mm миллиметр міліметр"),
        ("mi", 1609.344, ("миля", "mi", "миля"), ("миля", "mile", "миля"), "миля мили миль милі mile miles mi"),
        ("yd", 0.9144, ("ярд", "yd", "ярд"), ("ярд", "yard", "ярд"), "ярд ярды ярдов yard yards yd"),
        ("ft", 0.3048, ("фут", "ft", "фут"), ("фут", "foot", "фут"), "фут футы футов фути foot feet ft"),
        ("in", 0.0254, ("дюйм", "in", "дюйм"), ("дюйм", "inch", "дюйм"), "дюйм дюймы дюймов inch inches in"),
    ]),
    ("weight", (1, ("масса", "weight", "маса"), "mass вес вага"), [
        ("t", 1000, ("т", "t", "т"), ("тонна", "tonne", "тонна"), "т тонна тонны тонн tonne ton tons"),
        ("kg", 1, ("кг", "kg", "кг"), ("килограмм", "kilogram", "кілограм"), "кг kg килограмм кілограм kilogram kilograms"),
        ("g", 0.001, ("г", "g", "г"), ("грамм", "gram", "грам"), "г g грамм грамма граммов грам gram grams"),
        ("mg", 1e-6, ("мг", "mg", "мг"), ("миллиграмм", "milligram", "міліграм"), "мг mg миллиграмм"),
        ("lb", 0.45359237, ("фунт", "lb", "фунт"), ("фунт", "pound", "фунт"), "фунт фунты фунтов фунти lb lbs pound pounds"),
        ("oz", 0.0283495231, ("унция", "oz", "унція"), ("унция", "ounce", "унція"), "унция унции унцій унція oz ounce ounces"),
    ]),
    ("temperature", (None, ("температура", "temperature", "температура"), "temp"), [
        ("c", None, ("°C", "°C", "°C"), ("градус Цельсия", "Celsius", "градус Цельсія"), "°c c цельсий цельсия цельсія celsius"),
        ("f", None, ("°F", "°F", "°F"), ("градус Фаренгейта", "Fahrenheit", "градус Фаренгейта"), "°f f фаренгейт фаренгейта fahrenheit"),
        ("k", None, ("K", "K", "K"), ("кельвин", "kelvin", "кельвін"), "k к кельвин кельвін kelvin"),
    ]),
    ("volume", (1, ("объём", "volume", "об’єм"), "объем обєм vol"), [
        ("l", 1, ("л", "l", "л"), ("литр", "litre", "літр"), "л l литр литры литров літр liter litre liters litres"),
        ("ml", 0.001, ("мл", "ml", "мл"), ("миллилитр", "millilitre", "мілілітр"), "мл ml миллилитр мілілітр"),
        ("m3", 1000, ("м³", "m³", "м³"), ("кубометр", "cubic metre", "кубометр"), "м³ м3 m3 m³ кубометр"),
        ("gal", 3.785411784, ("галлон", "gal", "галон"), ("галлон", "gallon (US)", "галон"), "галлон галлоны галон gal gallon gallons"),
        ("floz", 0.0295735296, ("жид. унция", "fl oz", "рід. унція"), ("жидкая унция", "fluid ounce", "рідка унція"), "floz fl.oz"),
    ]),
    ("speed", (1, ("скорость", "speed", "швидкість"), "скорость швидкiсть"), [
        ("ms", 1, ("м/с", "m/s", "м/с"), ("метр в секунду", "metre per second", "метр за секунду"), "м/с m/s mps"),
        ("kmh", 1 / 3.6, ("км/ч", "km/h", "км/год"), ("километр в час", "kilometre per hour", "кілометр за годину"), "км/ч км/год km/h kmh кмч"),
        ("mph", 0.44704, ("миль/ч", "mph", "миль/год"), ("миля в час", "mile per hour", "миля за годину"), "миль/ч миль/год mph"),
        ("kn", 0.514444, ("узел", "kn", "вузол"), ("узел", "knot", "вузол"), "узел узлов узла вузол kn kt knot knots"),
    ]),
    ("area", (1, ("площадь", "area", "площа"), "площа"), [
        ("m2", 1, ("м²", "m²", "м²"), ("квадратный метр", "square metre", "квадратний метр"), "м² м2 m2 m² кв.м sqm"),
        ("km2", 1e6, ("км²", "km²", "км²"), ("квадратный километр", "square kilometre", "квадратний кілометр"), "км² км2 km2 km²"),
        ("ha", 10000, ("га", "ha", "га"), ("гектар", "hectare", "гектар"), "га ha гектар hectare"),
        ("are", 100, ("сотка", "are", "сотка"), ("сотка (ар)", "are (100 m²)", "сотка (ар)"), "сотка сотки соток сот are"),
        ("ac", 4046.8564224, ("акр", "ac", "акр"), ("акр", "acre", "акр"), "акр акры акров ac acre acres"),
        ("ft2", 0.09290304, ("фут²", "ft²", "фут²"), ("квадратный фут", "square foot", "квадратний фут"), "фут² фут2 ft2 ft² sqft"),
    ]),
    ("data", (1, ("данные", "data", "дані"), "информация размер size дані"), [
        ("b", 1, ("Б", "B", "Б"), ("байт", "byte", "байт"), "б b байт байты байтов byte bytes"),
        ("kb", 1024, ("КБ", "KB", "КБ"), ("килобайт", "kilobyte", "кілобайт"), "кб kb килобайт кілобайт kilobyte"),
        ("mb", 1024 ** 2, ("МБ", "MB", "МБ"), ("мегабайт", "megabyte", "мегабайт"), "мб mb мегабайт megabyte"),
        ("gb", 1024 ** 3, ("ГБ", "GB", "ГБ"), ("гигабайт", "gigabyte", "гігабайт"), "гб gb гигабайт гігабайт gigabyte"),
        ("tb", 1024 ** 4, ("ТБ", "TB", "ТБ"), ("терабайт", "terabyte", "терабайт"), "тб tb терабайт terabyte"),
    ]),
    ("time", (1, ("время", "time", "час"), "время"), [
        ("sec", 1, ("с", "s", "с"), ("секунда", "second", "секунда"), "с s сек sec секунда секунды секунд секунди seconds second"),
        ("min", 60, ("мин", "min", "хв"), ("минута", "minute", "хвилина"), "мин min хв минута минуты минут хвилина хвилин minutes minute"),
        ("h", 3600, ("ч", "h", "год"), ("час", "hour", "година"), "ч h час часа часов год година годин hour hours hr"),
        ("day", 86400, ("сут", "d", "дн"), ("сутки", "day", "доба"), "сут сутки день дня дней дн доба d day days"),
        ("week", 604800, ("нед", "wk", "тиж"), ("неделя", "week", "тиждень"), "нед неделя недели недель тиж тиждень wk week weeks"),
    ]),
]

SEPARATORS = r"(?:в|у|in|to|->|→)"


class Category:
    def __init__(self, key, factor_info, units):
        self.key = key
        _f, names, extra = factor_info
        self.names = [n.lower() for n in names] + extra.lower().split()
        self.shown = names
        self.units = units  # [(key, factor, syms, names, aliases_set)]

    def title(self):
        return i18n.pick(*self.shown)


CATEGORIES = []
for _key, _info, _units in _U:
    CATEGORIES.append(Category(_key, _info, [(k, f, syms, names, {a.lower() for a in aliases.split()} | {s.lower() for s in syms} | {n.lower() for n in names})
                                             for k, f, syms, names, aliases in _units]))


def unit_symbol(unit):
    return i18n.pick(*unit[2])


def unit_name(unit):
    return i18n.pick(*unit[3])


def find_category(word):
    """Категория по названию на любом языке ('длина', 'length', 'довжина', 'len') или None."""
    w = word.lower()
    return next((c for c in CATEGORIES if w in c.names), None)


def find_unit(token, category=None):
    """(категория, единица) по написанию или None; без категории ищем во всех, по порядку."""
    t = token.lower()
    for cat in ([category] if category else CATEGORIES):
        for unit in cat.units:
            if t in unit[4]:
                return cat, unit
    return None


def fmt(val):
    """6 значащих цифр без научной записи: 1500000, 0.000123, 98.6."""
    if val == 0:
        return "0"
    text = format(Decimal(f"{val:.6g}"), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _temp(val, frm, to):
    celsius = {"c": val, "f": (val - 32) * 5 / 9, "k": val - 273.15}[frm]
    return {"c": celsius, "f": celsius * 9 / 5 + 32, "k": celsius + 273.15}[to]


_EXPR = re.compile(rf"^([+-]?\d[\d.,]*)\s*([^\d\s][^\s]*)\s+{SEPARATORS}\s+([^\s]+)$", re.IGNORECASE)


def parse_expression(text):
    """'5 км в мили' -> (5.0, 'км', 'мили') или None."""
    m = _EXPR.match(text.strip())
    if not m:
        return None
    try:
        return float(m.group(1).replace(",", ".")), m.group(2), m.group(3)
    except ValueError:
        return None


def convert(text, category=None):
    """Возвращает (результат_строкой, None) или (None, причина_ошибки)."""
    parsed = parse_expression(text)
    if not parsed:
        return None, "format"
    value, frm_tok, to_tok = parsed
    src = find_unit(frm_tok, category)
    if not src:
        return None, "unit:" + frm_tok
    cat, frm = src
    dst = find_unit(to_tok, cat)
    if not dst:
        other = find_unit(to_tok)  # единица есть, но из другой категории: «км в кг»
        return None, ("mismatch:" + cat.title() + ":" + other[0].title()) if other else "unit:" + to_tok
    to = dst[1]
    if cat.key == "temperature":
        result = _temp(value, frm[0], to[0])
    else:
        result = value * frm[1] / to[1]
    return f"{fmt(value)} {unit_symbol(frm)} = {fmt(result)} {unit_symbol(to)}", None
