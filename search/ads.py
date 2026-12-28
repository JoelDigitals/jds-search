"""Which ads fit a search, and suggestions by the AI for new ones."""
import json
import random
import re

from django.utils import timezone

from . import engine

MAX_KEYWORDS = 50


def clean_keywords(text):
    """One keyword per line. Commas separate as well."""
    words = (" ".join(part.split())[:80] for part in re.split(r"[,;\n]", text or ""))
    return "\n".join(list(dict.fromkeys(word for word in words if engine.tokenize(word)))[:MAX_KEYWORDS])


def _singular(word):
    """Rad, Räder: the engine writes ä as ae."""
    return re.sub(r"(?<=[^aeiouq])(ae|oe|ue)", lambda match: match.group()[0], word)


def _same(word, other):
    """Plural forms, synonyms and typing errors count as the same word."""
    if word == other or other in engine.word_variants(word):
        return True
    short, long = sorted((_singular(word), _singular(other)), key=len)
    return (len(short) >= 4 and long.startswith(short) and len(long) - len(short) <= 3) or (
        len(word) >= 5 and engine._similar(word, other))


def _phrase(words, query):
    return any(query[start:start + len(words)] == words for start in range(len(query) - len(words) + 1))


def keyword_level(keyword, query):
    """0 to 100. As usual for ads: [exact], "phrase" or broad."""
    words = [word for word in engine.tokenize(keyword) if word not in engine.STOPWORDS]
    if not words:
        return 0
    if keyword.startswith("["):
        return 100 if words == query else 0
    if keyword.startswith('"'):
        return 90 if _phrase(words, query) else 0
    if words == query:
        return 95
    if _phrase(words, query):
        return 80
    return 60 if all(any(_same(word, other) for other in query) for word in words) else 0


def matching_keyword(ad, query):
    """The keyword that brings up the ad for this search, or an empty text."""
    words = engine.query_words(query)
    level, keyword = max(((keyword_level(keyword, words), keyword) for keyword in ad.keywords.splitlines()),
                         key=lambda item: item[0], default=(0, ""))
    return keyword if level else ""


def relevance(ad, query):
    words = engine.query_words(query)
    if not words:
        return 0
    for keyword in ad.negative_keywords.splitlines():
        excluded = engine.tokenize(keyword)
        if excluded and all(word in words for word in excluded):
            return 0
    keywords = ad.keywords.splitlines()
    if keywords:
        return max(keyword_level(keyword, words) for keyword in keywords)
    # Without keywords, the ad and what its website says about itself decide.
    own, site = set(engine.tokenize(f"{ad.title} {ad.description}")), set(engine.tokenize(ad.site_text))
    found = sum(1.0 if any(_same(w, t) for t in own) else 0.8 if any(_same(w, t) for t in site) else 0 for w in words)
    share = found / len(words)
    return round(share * 50) if share >= 0.6 else 0


def pick(ads, query, count):
    """Best fit first; with the same fit, the higher bid."""
    today = timezone.localdate()
    fitting = []
    for ad in ads:
        if (ad.starts_on and ad.starts_on > today) or (ad.ends_on and ad.ends_on < today):
            continue
        if ad.remaining_budget() < ad.cost_per_click:
            continue
        if ad.daily_budget and getattr(ad, "spent_today", 0) + ad.cost_per_click > ad.daily_budget:
            continue
        level = relevance(ad, query)
        if level:
            fitting.append((-level, -ad.cost_per_click, random.random(), ad))
    return [item[-1] for item in sorted(fitting, key=lambda item: item[:3])[:count]]


def _words(value):
    if isinstance(value, str):
        value = re.split(r"[,;\n]", value)
    return clean_keywords("\n".join(str(item) for item in value)) if isinstance(value, list) else ""


def parse_suggestion(text):
    """The JSON object in an answer of the AI, or None."""
    start, end = text.find("{"), text.rfind("}")
    try:
        data = json.loads(text[start:end + 1]) if 0 <= start < end else None
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    result = {
        "title": " ".join(str(data.get("title") or "").split())[:70],
        "description": " ".join(str(data.get("description") or "").split())[:180],
        "keywords": _words(data.get("keywords")),
        "negative_keywords": _words(data.get("negative_keywords")),
    }
    return result if result["title"] and result["keywords"] else None


def suggestion_from(data):
    """Without AI: what the metadata of the website offers."""
    return {
        "title": data["title"][:70], "description": data["description"][:180],
        "keywords": clean_keywords("\n".join(data["keywords"][:20] or data["headings"][:6])), "negative_keywords": "",
    }
