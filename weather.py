"""Погода через wttr.in (JSON, без ключа) на языке интерфейса."""
import json
import urllib.parse
import urllib.request

import i18n
import sounds
from i18n import tr

# Города в подсказках: (русское, английское, украинское название). Запрос идёт по английскому имени:
# так сервис находит город надёжнее, а на экране он остаётся на языке интерфейса.
CITIES = [
    ("Москва", "Moscow", "Москва"),
    ("Киев", "Kyiv", "Київ"),
    ("Варшава", "Warsaw", "Варшава"),
    ("Лондон", "London", "Лондон"),
    ("Берлин", "Berlin", "Берлін"),
]


def city_name(city):
    """Название города на языке интерфейса (для подсказок)."""
    return i18n.pick(*city)


def find_city(text):
    """Город из списка по названию на любом языке (без учёта регистра) или None."""
    t = text.strip().lower()
    return next((c for c in CITIES if t in (n.lower() for n in c)), None)


def weather(city):
    """Возвращает (текст, None) или (None, сообщение_об_ошибке)."""
    shown = city.strip()
    if not shown:
        return None, tr("укажи город: погода Лиссабон")
    known = find_city(shown)
    query = known[1] if known else shown
    if known:
        shown = city_name(known)
    lang = i18n.language()
    url = f"https://wttr.in/{urllib.parse.quote(query)}?format=j1&lang={lang}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "launcher/1.0"})
        with urllib.request.urlopen(req, timeout=6) as resp:
            data = json.loads(resp.read().decode())
        cur = data["current_condition"][0]
        # описание на языке интерфейса лежит в поле lang_xx; английское — запасной вариант
        desc_list = cur.get(f"lang_{lang}") or cur.get("weatherDesc") or [{}]
        desc = desc_list[0].get("value", "")
        forecast = [f"{d['date']}: {d['mintempC']}…{d['maxtempC']}°C" for d in data.get("weather", [])[:3]]
        summary = (tr("{city}: {t}°C, ощущается {feels}°C, {desc}\nВетер: {wind} км/ч, влажность: {hum}%",
                      city=shown, t=cur["temp_C"], feels=cur["FeelsLikeC"], desc=desc.lower(),
                      wind=cur.get("windspeedKmph", "?"), hum=cur.get("humidity", "?")))
        if forecast:
            summary += "\n" + tr("Прогноз: ") + "  |  ".join(forecast)
        return summary, None
    except OSError:
        sounds.play("error")
        return None, tr("нет подключения к интернету")
    except Exception as e:
        sounds.play("error")
        return None, tr("ошибка: {e}", e=e)
