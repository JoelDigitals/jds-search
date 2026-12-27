"""Answers shown above the hits without anybody having to open a page: calculator, units, currencies, weather, time
and the box about a person, place or thing. All sources are free and need no key; they get the search term only."""
import ast
import hashlib
import logging
import operator
import random
import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

import requests
from django.core.cache import cache
from django.utils import timezone

from .engine import normalize_text

logger = logging.getLogger(__name__)

AGENT = {"User-Agent": "JDS-Search/1.0 (https://jds-search.de)"}
DAYS = ["Montag", "Dienstag", "Mittwoch", "Donnerstag", "Freitag", "Samstag", "Sonntag"]
MONTHS = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]


def _get(url, params, seconds):
    """JSON of a public service, kept for some time; None if it does not answer."""
    key = "instant:" + hashlib.sha256(repr((url, sorted(params.items()))).encode()).hexdigest()
    data = cache.get(key)
    if data is None:
        try:
            response = requests.get(url, params=params, headers=AGENT, timeout=5)
            response.raise_for_status()
            data = response.json()
        except (requests.RequestException, ValueError) as exc:
            # No query in the log: it is personal data.
            logger.warning("Instant answer: %s from %s", type(exc).__name__, url)
            return None
        cache.set(key, data, seconds)
    return data


def _german(number, digits=6):
    """1234.5 -> "1.234,5" """
    if number == int(number) and abs(number) < 1e15:
        text = f"{int(number):,}"
    elif abs(number) >= 1e15 or 0 < abs(number) < 1e-6:
        return f"{number:.6g}".replace(".", ",")
    else:
        text = f"{number:,.{digits}f}".rstrip("0").rstrip(".")
    return text.translate(str.maketrans(",.", ".,"))


def _number(text):
    """"1.234,5", "1234.5" and "2.5" as a German reader means them."""
    if "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    return float(text)


# === CALCULATOR ===
WORDS = [(r"geteilt durch", "/"), (r"(?<=\d)\s*(?:x|×|mal)\s*(?=[\d(])", "*"), (r"\bplus\b", "+"), (r"\bminus\b", "-"),
         (r"\bhoch\b|\^", "**"), (r"÷|(?<=\d)\s*:\s*(?=\d)", "/"), (r"(?:wurzel (?:aus|von)|√)\s*([\d.,]+)", r"(\1)**0.5")]
OPERATORS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
             ast.Mod: operator.mod, ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _evaluate(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.UnaryOp):
        return OPERATORS[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.BinOp):
        left, right = _evaluate(node.left), _evaluate(node.right)
        if isinstance(node.op, ast.Pow) and (abs(right) > 100 or abs(left) > 1e6):
            raise ValueError("too big")
        return OPERATORS[type(node.op)](left, right)
    raise ValueError("not a calculation")


def calculate(query):
    text = query.lower().strip(" =?")
    text = re.sub(r"^(was ist|was sind|wie viel ist|wieviel ist|berechne|rechne)\s+", "", text)
    share = re.fullmatch(r"([\d.,]+)\s*(?:%|prozent)\s*(?:von|aus|auf)\s*([\d.,]+)", text)
    try:
        if share:
            return {"kind": "text", "label": f"{text} =", "value": _german(_number(share[1]) * _number(share[2]) / 100)}
        # Dates, phone numbers and "24/7" are no calculations.
        if re.fullmatch(r"[\d]{1,4}([-/.])\d{1,2}\1\d{2,4}|24/7", text) or re.search(r"(?<![\d.,])0\d", text):
            return None
        shown = text
        for pattern, sign in WORDS:
            text = re.sub(pattern, sign, text)
        if len(text) > 100 or not re.fullmatch(r"[\d\s+\-*/().,%]+", text) or not re.search(r"\d.*[+\-*/%]+.*\d", text):
            return None
        text = re.sub(r"\d[\d.,]*", lambda match: repr(_number(match[0].rstrip(".,"))), text)
        result = _evaluate(ast.parse(text.strip(), mode="eval").body)
        if isinstance(result, complex) or result != result or abs(result) == float("inf"):
            return None
        return {"kind": "text", "label": f"{shown} =", "value": _german(round(result, 10), 10)}
    except ZeroDivisionError:
        return {"kind": "text", "label": f"{shown} =", "value": "Nicht definiert"}
    except (ValueError, SyntaxError, KeyError, OverflowError, TypeError, RecursionError):
        return None


# === UNITS AND CURRENCIES ===
UNITS = {}
for group, units in {
    "Länge": [(0.001, "mm millimeter"), (0.01, "cm zentimeter"), (0.0254, "zoll inch"), (0.3048, "fuß fuss feet ft"),
              (0.9144, "yard yards"), (1, "m meter"), (1000, "km kilometer"), (1609.344, "meilen meile miles mi"), (1852, "seemeilen seemeile")],
    "Gewicht": [(1e-6, "mg milligramm"), (0.001, "g gramm"), (0.028349523, "unze unzen oz"), (0.45359237, "lb lbs pound pounds"),
                (0.5, "pfund"), (1, "kg kilo kilogramm"), (50, "zentner"), (1000, "t tonne tonnen")],
    "Volumen": [(0.001, "ml milliliter"), (0.01, "cl zentiliter"), (0.1, "dl deziliter"), (1, "l liter"),
                (3.785411784, "gallone gallonen gallon gallons"), (1000, "m³ m3 kubikmeter")],
    "Fläche": [(0.0001, "cm² cm2 quadratzentimeter"), (1, "m² m2 qm quadratmeter"), (100, "ar"), (10000, "ha hektar"), (4046.8564, "acre acres"), (1e6, "km² km2 qkm quadratkilometer")],
    "Zeit": [(1, "s sek sekunde sekunden"), (60, "min minute minuten"), (3600, "h std stunde stunden"), (86400, "tag tage tagen"), (604800, "woche wochen"), (31557600, "jahr jahre jahren")],
    "Geschwindigkeit": [(1 / 3.6, "km/h kmh"), (1, "m/s"), (0.44704, "mph"), (0.514444, "knoten")],
    "Daten": [(1, "byte bytes"), (1e3, "kb kilobyte"), (1e6, "mb megabyte"), (1e9, "gb gigabyte"), (1e12, "tb terabyte")],
    "Energie": [(1, "j joule"), (1000, "kj kilojoule"), (4184, "kcal kalorien kilokalorien"), (3.6e6, "kwh kilowattstunde kilowattstunden")],
    "Leistung": [(1, "kw kilowatt"), (0.73549875, "ps")],
}.items():
    for factor, names in units:
        for unit in names.split():
            UNITS[unit] = (group, factor)
TEMPERATURES = {"celsius": "C", "°c": "C", "grad": "C", "fahrenheit": "F", "°f": "F", "kelvin": "K"}
CURRENCIES = {
    "€": "EUR", "euro": "EUR", "eur": "EUR", "$": "USD", "dollar": "USD", "us-dollar": "USD", "usd": "USD", "£": "GBP", "gbp": "GBP",
    "britische pfund": "GBP", "chf": "CHF", "franken": "CHF", "schweizer franken": "CHF", "yen": "JPY", "jpy": "JPY", "zloty": "PLN", "pln": "PLN",
    "türkische lira": "TRY", "lira": "TRY", "try": "TRY", "czk": "CZK", "tschechische kronen": "CZK", "sek": "SEK", "schwedische kronen": "SEK",
    "nok": "NOK", "norwegische kronen": "NOK", "dkk": "DKK", "dänische kronen": "DKK", "huf": "HUF", "forint": "HUF", "cny": "CNY", "yuan": "CNY",
    "aud": "AUD", "cad": "CAD", "inr": "INR", "rupien": "INR", "thb": "THB", "baht": "THB", "krw": "KRW", "won": "KRW", "brl": "BRL", "real": "BRL",
}


def convert(query):
    text = query.lower().strip(" ?")
    text = re.sub(r"^(wie viel sind|wieviel sind|wie viel ist|wieviel ist|wie viele|was sind)\s+", "", text)
    match = re.fullmatch(r"(-?[\d.,]*\d)?\s*(\D+?)\s+(?:in|zu|nach|sind)\s+(?:wie viele?\s+)?(.+)", text)
    pair = None
    if match:
        pair = match[1], match[2].strip(), match[3].strip()
    else:
        words = text.split()
        if len(words) == 2 and all(word in CURRENCIES and len(word) == 3 for word in words):
            pair = None, *words
    if not pair:
        return None
    source, target = pair[1], pair[2]
    amount = _number(pair[0]) if pair[0] else 1.0
    if source in CURRENCIES and target in CURRENCIES and CURRENCIES[source] != CURRENCIES[target]:
        source, target = CURRENCIES[source], CURRENCIES[target]
        data = _get("https://api.frankfurter.dev/v1/latest", {"base": source, "symbols": target}, 3600)
        rate = (data or {}).get("rates", {}).get(target)
        if not rate:
            return None
        day = "{2}.{1}.{0}".format(*data["date"].split("-"))
        return {"kind": "text", "label": f"{_german(amount, 2)} {source} =", "value": f"{_german(round(amount * rate, 2), 2)} {target}",
                "note": f"1 {source} = {_german(rate, 4)} {target}. Kurs der Europäischen Zentralbank vom {day}, ohne Gewähr."}
    if source in TEMPERATURES and target in TEMPERATURES and pair[0]:
        celsius = {"C": amount, "F": (amount - 32) / 1.8, "K": amount - 273.15}[TEMPERATURES[source]]
        result = {"C": celsius, "F": celsius * 1.8 + 32, "K": celsius + 273.15}[TEMPERATURES[target]]
        signs = {"C": "°C", "F": "°F", "K": "K"}
        return {"kind": "text", "label": f"{_german(amount)} {signs[TEMPERATURES[source]]} =",
                "value": f"{_german(round(result, 2))} {signs[TEMPERATURES[target]]}", "note": "Temperatur"}
    if source in UNITS and target in UNITS and UNITS[source][0] == UNITS[target][0]:
        result = amount * UNITS[source][1] / UNITS[target][1]
        return {"kind": "text", "label": f"{_german(amount)} {pair[1]} =", "value": f"{_german(result)} {pair[2]}", "note": UNITS[source][0]}
    return None


# === PLACES: TIME AND WEATHER ===
def _place(name):
    data = _get("https://geocoding-api.open-meteo.com/v1/search", {"name": name, "count": 1, "language": "de"}, 7 * 86400)
    return next(iter((data or {}).get("results") or []), None)


def clock(query):
    text = query.lower().strip(" ?")
    now = timezone.localtime()
    if re.fullmatch(r"(uhrzeit|wie sp(ä|ae)t( ist es)?|aktuelle uhrzeit|wieviel uhr ist es|wie viel uhr ist es)", text):
        return {"kind": "text", "label": "Uhrzeit in Deutschland", "value": f"{now:%H:%M} Uhr", "note": _day(now.date())}
    if re.fullmatch(r"(datum|datum heute|heutiges datum|welcher tag ist heute|welches datum ist heute|kalenderwoche|aktuelle kalenderwoche|kw)", text):
        return {"kind": "text", "label": "Heute", "value": _day(now.date()), "note": f"Kalenderwoche {now.isocalendar().week}"}
    match = re.fullmatch(r"(?:aktuelle )?(?:uhrzeit|zeit|wie sp(?:ä|ae)t ist es|wie ?viel uhr ist es)\s+(?:in\s+)?(.{2,60})", text)
    place = _place(match[1]) if match else None
    if not place or not place.get("timezone"):
        return None
    there = datetime.now(ZoneInfo(place["timezone"]))
    hours = (there.utcoffset() - now.utcoffset()).total_seconds() / 3600
    gap = "Gleiche Zeit wie in Deutschland" if not hours else \
        f"{_german(abs(hours))} Stunde{'' if abs(hours) == 1 else 'n'} {'später' if hours > 0 else 'früher'} als in Deutschland"
    return {"kind": "text", "label": f"Uhrzeit in {place['name']}, {place.get('country', '')}".rstrip(", "),
            "value": f"{there:%H:%M} Uhr", "note": f"{_day(there.date())}. {gap}"}


def _day(day):
    return f"{DAYS[day.weekday()]}, {day.day}. {MONTHS[day.month - 1]} {day.year}"


WEATHER = [
    ((0,), "Klar", "☀️"), ((1,), "Überwiegend klar", "🌤️"), ((2,), "Teils bewölkt", "⛅"), ((3,), "Bewölkt", "☁️"), ((45, 48), "Nebel", "🌫️"),
    ((51, 53, 55, 56, 57), "Nieselregen", "🌦️"), ((61, 63, 65, 66, 67), "Regen", "🌧️"), ((71, 73, 75, 77), "Schnee", "🌨️"),
    ((80, 81, 82), "Regenschauer", "🌦️"), ((85, 86), "Schneeschauer", "🌨️"), ((95, 96, 99), "Gewitter", "⛈️"),
]


def _sky(code):
    return next(((name, sign) for codes, name, sign in WEATHER if code in codes), ("Wechselhaft", "⛅"))


def weather(query):
    text = query.strip(" ?")
    match = re.fullmatch(r"(?:wie (?:ist|wird) das )?wetter(?:vorhersage|bericht)?\s+(?:(?:heute|morgen)\s+)?(?:in\s+)?(.{2,60}?)(?:\s+(?:heute|morgen))?", text, re.I) \
        or re.fullmatch(r"(.{2,60}?)\s+wetter", text, re.I)
    if not match or match[1].lower() in ("heute", "morgen", "online", "app", "radar", "bericht"):
        return None
    place = _place(match[1])
    if not place:
        return None
    data = _get("https://api.open-meteo.com/v1/forecast", {
        "latitude": place["latitude"], "longitude": place["longitude"], "timezone": "auto", "forecast_days": 7,
        "current": "temperature_2m,weather_code,wind_speed_10m,relative_humidity_2m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max",
    }, 900)
    try:
        now, days = data["current"], data["daily"]
        name, sign = _sky(now["weather_code"])
        return {
            "kind": "weather", "label": ", ".join(filter(None, [place["name"], place.get("admin1"), place.get("country")])),
            "degrees": round(now["temperature_2m"]), "sky": name, "sign": sign, "wind": round(now["wind_speed_10m"]),
            "humidity": now["relative_humidity_2m"], "rain": days["precipitation_probability_max"][0],
            "days": [{
                "name": DAYS[date.fromisoformat(day).weekday()][:2], "sky": _sky(code)[0], "sign": _sky(code)[1], "high": round(high), "low": round(low),
            } for day, code, high, low in zip(days["time"], days["weather_code"], days["temperature_2m_max"], days["temperature_2m_min"])],
        }
    except (TypeError, KeyError, IndexError):
        return None


def chance(query):
    text = query.lower().strip(" ?")
    if re.fullmatch(r"(münze werfen|münzwurf|kopf oder zahl)", text):
        return {"kind": "text", "label": "Münzwurf", "value": random.choice(["Kopf", "Zahl"]), "again": True}
    if re.fullmatch(r"(würfeln|würfel werfen|würfel)", text):
        return {"kind": "text", "label": "Würfel", "value": str(random.randint(1, 6)), "again": True}
    match = re.fullmatch(r"zufallszahl(?:\s+(?:zwischen\s+|von\s+)?(\d{1,9})\s+(?:und|bis)\s+(\d{1,9}))?", text)
    if match:
        low, high = sorted((int(match[1] or 1), int(match[2] or 100)))
        return {"kind": "text", "label": f"Zufallszahl von {low} bis {high}", "value": str(random.randint(low, high)), "again": True}
    return None


def answer(query):
    for find in (calculate, convert, clock, weather, chance):
        found = find(query)
        if found:
            return found
    return None


def is_direct(query):
    """Whether the short answer is all there is to say. Hits about it are out of date, so no AI answer is written from them."""
    return bool(
        calculate(query) or chance(query) or re.search(r"\b(wetter|uhrzeit|wie sp(ä|ae)t|kalenderwoche)\b", query, re.I)
        or re.fullmatch(r"\s*\d[\d.,]*\s*\S+\s+(in|zu)\s+\S+\s*", query)
    )


# === PEOPLE, PLACES AND THINGS ===
FACTS = [("P569", "Geboren"), ("P19", "Geburtsort"), ("P570", "Gestorben"), ("P106", "Beruf"), ("P571", "Gegründet"), ("P112", "Gründer"),
         ("P169", "Leitung"), ("P159", "Sitz"), ("P36", "Hauptstadt"), ("P6", "Regierungschef"), ("P1082", "Einwohner"), ("P2046", "Fläche"),
         ("P2044", "Höhe"), ("P577", "Erschienen"), ("P57", "Regie"), ("P178", "Entwickler")]


def _when(value):
    match = re.match(r"\+(\d{4})-(\d\d)-(\d\d)", value.get("time", ""))
    if not match:
        return ""
    year, month, day = map(int, match.groups())
    return f"{day}. {MONTHS[month - 1]} {year}" if value.get("precision", 0) >= 11 and month and day else str(year)


def _facts(item):
    """Facts of Wikidata: [(label, text)]."""
    api = "https://www.wikidata.org/w/api.php"
    data = _get(api, {"action": "wbgetentities", "ids": item, "props": "claims", "format": "json"}, 86400)
    claims = (data or {}).get("entities", {}).get(item, {}).get("claims", {})
    found, names = [], set()
    for number, label in FACTS:
        rows = [row for row in claims.get(number, []) if row.get("rank") != "deprecated" and row["mainsnak"].get("datavalue")]
        # Only what still holds: a former mayor has an end date.
        rows = [row for row in rows if "P582" not in row.get("qualifiers", {})] or rows[-1:]
        rows = [row for row in rows if row["rank"] == "preferred"] or rows
        values = [row["mainsnak"]["datavalue"]["value"] for row in rows[:3]]
        if number == "P1082":
            values = values[-1:]
        if values and len(found) < 7:
            found.append((label, number, values))
            names |= {value["id"] for value in values if isinstance(value, dict) and "id" in value}
    labels = {}
    if names:
        data = _get(api, {"action": "wbgetentities", "ids": "|".join(sorted(names)[:50]), "props": "labels",
                          "languages": "de|en|mul", "format": "json"}, 86400)
        for key, entity in (data or {}).get("entities", {}).items():
            texts = entity.get("labels", {})
            labels[key] = next((texts[code]["value"] for code in ("de", "mul", "en") if code in texts), "")
    result = []
    for label, number, values in found:
        texts = []
        for value in values:
            if isinstance(value, dict) and "id" in value:
                texts.append(labels.get(value["id"], ""))
            elif isinstance(value, dict) and "time" in value:
                texts = [_when(value)]
                break
            elif isinstance(value, dict) and "amount" in value:
                unit = {"P2046": {"Q712226": " km²", "Q35852": " ha", "Q25343": " m²"}, "P2044": {"Q11573": " m"}}.get(number)
                unit = unit.get(value.get("unit", "").rpartition("/")[2]) if unit else ""
                texts = [_german(float(value["amount"]), 2) + unit] if unit is not None else []
                break
        texts = list(dict.fromkeys(filter(None, texts)))
        if texts:
            result.append((label, ", ".join(texts)))
    return result


def knowledge(query):
    """The Wikipedia article whose title is the query, or None."""
    wanted = normalize_text(query)
    if len(wanted) < 2 or len(wanted) > 80:
        return None
    data = _get("https://de.wikipedia.org/w/api.php", {
        "action": "query", "format": "json", "formatversion": 2, "generator": "search", "gsrsearch": query, "gsrlimit": 5,
        "prop": "extracts|pageimages|description|info|pageprops", "exintro": 1, "explaintext": 1, "exsentences": 3, "exlimit": 5,
        "piprop": "thumbnail", "pithumbsize": 480, "inprop": "url", "ppprop": "disambiguation|wikibase_item",
    }, 86400)
    for page in sorted((data or {}).get("query", {}).get("pages", []), key=lambda page: page.get("index", 9)):
        props = page.get("pageprops", {})
        title = normalize_text(re.sub(r"\s*\(.*\)$", "", page.get("title", "")))
        if "disambiguation" in props or not page.get("extract") or title != wanted:
            continue
        image = page.get("thumbnail", {}).get("source", "")
        return {
            "title": page["title"], "text": page["extract"][:600], "kind": page.get("description", ""), "url": page["fullurl"],
            "image": image if image.startswith("https://") else "",
            "facts": _facts(props["wikibase_item"]) if props.get("wikibase_item") else [],
        }
    return None
