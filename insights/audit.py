"""Checks a website for SEO (search engines), GEO (AI systems) and AEO (direct answers)."""
import json
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from bs4 import BeautifulSoup

from .fetch import FetchError, fetch
from .tracking import belongs_to

MAX_PAGES = 6
AREAS = [
    ("seo", "SEO", "Gefunden werden bei Google und Bing"),
    ("geo", "GEO", "Von ChatGPT, Perplexity und Co. verstanden und genannt werden"),
    ("aeo", "AEO", "Direkte Antworten auf Fragen liefern"),
]
# Crawlers that feed answers with links; blocking them means not being cited there.
AI_SEARCH_BOTS = {
    "OAI-SearchBot": "ChatGPT", "PerplexityBot": "Perplexity", "Claude-SearchBot": "Claude",
    "Bingbot": "Copilot", "Googlebot": "Google KI-Übersicht",
}
AI_TRAINING_BOTS = ["GPTBot", "ClaudeBot", "Google-Extended", "CCBot"]
BUSINESS = re.compile(r"Business|Store|Restaurant|Organization|Corporation|Person|Contractor|Service$|Dentist|Physician|Hotel")
QUESTION = re.compile(r"\?\s*$|^(was|wie|warum|wieso|wann|wo|wer|welche[rsnm]?|wieviel|what|how|why|when|where|who|which)\b", re.I)


class Site:
    """Everything that was loaded, without judgement."""

    def __init__(self, domain, home, robots=None, sitemap=None, llms=None, pages=(), insecure=None):
        self.domain, self.home = domain, home
        self.robots, self.sitemap, self.llms, self.insecure = robots, sitemap, llms, insecure
        self.pages = [read_page(page) for page in (home, *pages)]
        self.rules = parse_robots(robots)

    def allows(self, bot, url=None):
        return self.rules.can_fetch(bot, url or self.home.url)


def parse_robots(page):
    rules = RobotFileParser()
    rules.parse(page.text.splitlines() if page and page.status == 200 and "<html" not in page.text[:500].lower() else [])
    return rules


def _text(node):
    return " ".join(node.get_text(" ").split()) if node else ""


def _join(base, link):
    try:
        return urljoin(base, link)
    except ValueError:
        return ""


def _schemas(soup):
    """(all objects, number of broken blocks)"""
    found, broken = [], 0

    def walk(value):
        if isinstance(value, list):
            for item in value:
                walk(item)
        elif isinstance(value, dict):
            if "@type" in value:
                found.append(value)
            for item in value.values():
                walk(item)

    for tag in soup.find_all("script", type="application/ld+json"):
        try:
            walk(json.loads(tag.string or ""))
        except (ValueError, RecursionError):
            broken += 1
    return found, broken


def types_of(schema):
    kinds = schema.get("@type")
    return [str(kind) for kind in (kinds if isinstance(kinds, list) else [kinds])]


def read_page(page):
    soup = BeautifulSoup(page.text, "html.parser")

    def meta(name):
        tag = soup.find("meta", attrs={"name": re.compile(f"^{name}$", re.I)})
        return " ".join((tag.get("content") or "").split()) if tag else ""

    canonical = soup.find("link", rel="canonical")
    robots = f"{meta('robots')},{meta('googlebot')},{page.headers.get('x-robots-tag', '')}".lower()
    schemas, broken = _schemas(soup)
    data = {
        "url": page.url, "path": urlsplit(page.url).path or "/", "status": page.status, "seconds": page.seconds,
        "size": len(page.text), "title": _text(soup.title), "description": meta("description"),
        "viewport": meta("viewport"), "lang": (soup.html.get("lang") or "") if soup.html else "",
        "canonical": _join(page.url, canonical.get("href") or "") if canonical else "", "robots": robots,
        "og": bool(soup.find("meta", property="og:image")), "schemas": schemas, "broken_schemas": broken,
        "images": len(soup.find_all("img")), "no_alt": len([i for i in soup.find_all("img") if i.get("alt") is None]),
        "links": [_join(page.url, a["href"]).split("#")[0] for a in soup.find_all("a", href=True)
                  if not a["href"].startswith(("mailto:", "tel:", "javascript:", "#"))],
        "link_words": " ".join(f"{_text(a)} {a['href']}" for a in soup.find_all("a", href=True)).lower(),
        "dated": bool(soup.find("time")) or any("dateModified" in s or "datePublished" in s for s in schemas),
        "lists": len([x for x in soup.find_all(["ul", "ol"]) if not x.find_parent(["nav", "header", "footer"])])
        + len(soup.find_all("table")),
    }
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()
    data["words"] = len(re.findall(r"\w{2,}", _text(soup.body or soup)))
    headings = soup.find_all(re.compile("^h[1-6]$")) + soup.find_all("summary")
    data["h1"] = [_text(tag) for tag in headings if tag.name == "h1" and _text(tag)]
    data["h2"] = len([tag for tag in headings if tag.name == "h2"])
    questions = [tag for tag in headings if tag.name != "h1" and QUESTION.search(_text(tag))]
    data["questions"] = len(questions)
    data["answered"] = 0
    for tag in questions:
        after = tag.find_next(["p", "ul", "ol", "table", "h1", "h2", "h3"])
        if after and after.name not in ("h1", "h2", "h3"):
            data["answered"] += 1 if after.name != "p" or 5 <= len(_text(after).split()) <= 80 else 0
    return data


def _some(pages):
    names = ", ".join(page["path"] for page in pages[:3])
    return names + (f" und {len(pages) - 3} weitere" if len(pages) > 3 else "")


def evaluate(site):
    """List of checks: area, title, state (ok, warn, bad, info), text, code."""
    checks = []

    def add(area, weight, title, state, text, code=""):
        checks.append({"area": area, "weight": weight, "title": title, "state": state, "text": text, "code": code})

    def per_page(area, weight, title, faulty, good, advice, worst="warn", code=""):
        """One result for a rule that applies to every page; bad when most pages break it."""
        if not faulty:
            add(area, weight, title, "ok", good)
        else:
            state = worst if len(faulty) * 2 > len(pages) else "warn"
            add(area, weight, title, state, f"{advice} Betroffen: {_some(faulty)}.", code)

    home = site.pages[0]
    broken = [page for page in site.pages if page["status"] >= 400]
    pages = [page for page in site.pages if page["status"] < 400] or [home]

    # --- SEO ---
    if not home["url"].startswith("https://"):
        add("seo", 3, "Verschlüsselung", "bad", "Die Website läuft ohne HTTPS. Richte bei deinem Hoster ein Zertifikat ein.")
    elif site.insecure and not site.insecure.url.startswith("https://"):
        add("seo", 2, "Verschlüsselung", "warn", "Die http-Adresse leitet nicht auf https weiter. Richte eine dauerhafte Weiterleitung (301) ein.")
    else:
        add("seo", 2, "Verschlüsselung", "ok", "Die Website läuft über HTTPS.")

    hidden = [page for page in pages if re.search(r"\b(noindex|none)\b", page["robots"])]
    if not site.allows("Googlebot"):
        add("seo", 5, "Für Google sichtbar", "bad", "Die robots.txt sperrt Google aus. Entferne die Sperre für die Startseite.", "User-agent: Googlebot\nAllow: /")
    elif home in hidden:
        add("seo", 5, "Für Google sichtbar", "bad", "Die Startseite steht auf „noindex“ und erscheint deshalb nicht bei Google. Entferne diese Angabe.")
    elif hidden:
        add("seo", 5, "Für Google sichtbar", "warn", f"Diese Seiten stehen auf „noindex“ und erscheinen nicht bei Google: {_some(hidden)}. Bei Danke-Seiten und Ähnlichem ist das richtig.")
    else:
        add("seo", 5, "Für Google sichtbar", "ok", "Google darf alle geprüften Seiten aufnehmen.")

    # Texts of pages that nobody finds in a search do not matter.
    pages = [page for page in pages if page not in hidden] or [home]
    per_page("seo", 3, "Seitentitel", [p for p in pages if not 10 <= len(p["title"]) <= 65],
             "Alle Titel haben eine gute Länge.", "Titel fehlen oder haben nicht 10 bis 65 Zeichen. Nenne Thema, Ort und Marke.",
             "bad", "<title>Heizung reparieren in Oldenburg – Firma Muster</title>")
    double = [title for title, count in Counter(p["title"] for p in pages if p["title"]).items() if count > 1]
    if len(pages) > 1:
        add("seo", 2, "Eindeutige Titel", "warn" if double else "ok",
            f"Mehrere Seiten haben denselben Titel: „{double[0]}“. Gib jeder Seite einen eigenen." if double else "Jede geprüfte Seite hat einen eigenen Titel.")
    per_page("seo", 2, "Beschreibung", [p for p in pages if not 50 <= len(p["description"]) <= 170],
             "Alle Seiten haben eine passende Beschreibung.", "Beschreibungen fehlen oder haben nicht 50 bis 170 Zeichen. Google zeigt sie oft unter dem Titel an.",
             code='<meta name="description" content="Was gibt es auf dieser Seite, für wen und warum bei dir?">')
    per_page("seo", 2, "Hauptüberschrift", [p for p in pages if len(p["h1"]) != 1],
             "Jede Seite hat genau eine Hauptüberschrift.", "Diese Seiten haben keine oder mehrere H1-Überschriften. Eine pro Seite macht das Thema klar.")
    elsewhere = [p for p in pages if p["canonical"] and urlsplit(p["canonical"]).path.rstrip("/") != urlsplit(p["url"]).path.rstrip("/")]
    if elsewhere:
        add("seo", 2, "Originaladresse (Canonical)", "warn", f"Der Canonical zeigt auf eine andere Seite, Google zeigt dann diese an. Betroffen: {_some(elsewhere)}.")
    else:
        per_page("seo", 1, "Originaladresse (Canonical)", [p for p in pages if not p["canonical"]],
                 "Alle Seiten nennen ihre Originaladresse.", "Ohne Canonical kann Google Varianten derselben Seite als Dopplung sehen.",
                 code=f'<link rel="canonical" href="{home["url"]}">')
    per_page("seo", 3, "Handy-Ansicht", [p for p in pages if "width" not in p["viewport"]],
             "Die Seiten sind für Handys vorbereitet.", "Die Angabe für Handys fehlt, die Seite erscheint dort winzig.", "bad",
             '<meta name="viewport" content="width=device-width, initial-scale=1">')
    listed = site.sitemap and site.sitemap.status == 200 and "<loc>" in site.sitemap.text
    add("seo", 2, "Sitemap", "ok" if listed else "warn",
        "Die Sitemap ist vorhanden." if listed else "Keine Sitemap gefunden. Lege eine an und nenne sie in der robots.txt, damit neue Seiten schneller gefunden werden.",
        "" if listed else f"Sitemap: {urljoin(home['url'], '/sitemap.xml')}")
    if broken:
        add("seo", 3, "Defekte Seiten", "bad", f"Diese Seiten liefern einen Fehler: {_some(broken)}. Repariere sie oder leite sie weiter.")
    elif len(pages) > 1:
        add("seo", 3, "Defekte Seiten", "ok", "Alle geprüften Seiten sind erreichbar.")
    slow = home["seconds"]
    speed = f"{slow:.1f}".replace(".", ",")
    add("seo", 2, "Antwortzeit", "ok" if slow < 1 else "warn" if slow < 2 else "bad",
        f"Bis zur ersten Antwort vergehen {speed} Sekunden, mit Verbindungsaufbau." + ("" if slow < 1 else " Unter einer Sekunde ist gut. Zwischenspeicher oder ein schnellerer Hoster helfen."))
    if sum(p["images"] for p in pages):
        per_page("seo", 1, "Bildbeschreibungen", [p for p in pages if p["no_alt"]], "Alle Bilder haben einen Alternativtext.",
                 "Bildern fehlt der Alternativtext. Er hilft blinden Menschen und der Bildersuche.", code='<img src="bad.jpg" alt="Modernes Bad mit bodentiefer Dusche">')
    per_page("seo", 1, "Sprache", [p for p in pages if not p["lang"]], "Die Sprache ist angegeben.",
             "Die Sprache der Seite fehlt.", code='<html lang="de">')
    add("seo", 1, "Vorschau beim Teilen", "ok" if home["og"] else "warn",
        "Beim Teilen erscheint ein Bild." if home["og"] else "Beim Teilen in WhatsApp oder sozialen Netzen fehlt ein Bild.",
        "" if home["og"] else f'<meta property="og:image" content="{urljoin(home["url"], "/vorschau.jpg")}">')

    # --- GEO ---
    blocked = [bot for bot in AI_SEARCH_BOTS if not site.allows(bot)]
    add("geo", 4, "Zugang für KI-Suchen", "bad" if len(blocked) > 2 else "warn" if blocked else "ok",
        "Die robots.txt sperrt: " + ", ".join(f"{bot} ({AI_SEARCH_BOTS[bot]})" for bot in blocked) + ". Dort wirst du dann kaum als Quelle genannt."
        if blocked else "ChatGPT, Perplexity, Claude, Copilot und Google dürfen deine Seite lesen.",
        "\n\n".join(f"User-agent: {bot}\nAllow: /" for bot in blocked))
    training = [bot for bot in AI_TRAINING_BOTS if not site.allows(bot)]
    add("geo", 0, "KI-Training", "info", (f"Gesperrt: {', '.join(training)}. " if training else "Deine Inhalte dürfen zum Training genutzt werden. ")
        + "Das ist deine Entscheidung und ändert nichts an der Nennung in KI-Suchen.")
    words = home["words"]
    add("geo", 4, "Text ohne JavaScript", "ok" if words >= 150 else "warn" if words >= 50 else "bad",
        f"Die Startseite enthält {words} Wörter direkt im HTML." + ("" if words >= 150 else " Viele KI-Systeme führen kein JavaScript aus und sehen nur diesen Text. Beschreibe Angebot, Ort und Zielgruppe direkt im HTML."))
    schemas = [schema for page in pages for schema in page["schemas"]]
    owner = [schema for schema in schemas if any(BUSINESS.search(kind) for kind in types_of(schema))]
    named = [schema for schema in owner if schema.get("name") and (schema.get("url") or schema.get("sameAs"))]
    add("geo", 3, "Wer steckt dahinter?", "ok" if named else "warn" if owner else "bad",
        "Name und Adresse des Anbieters sind maschinenlesbar hinterlegt." if named else "KI-Systeme können dich nicht eindeutig zuordnen. Hinterlege, wer du bist, und trage deine echten Daten ein.",
        "" if named else '<script type="application/ld+json">\n' + json.dumps({
            "@context": "https://schema.org", "@type": "LocalBusiness", "name": "Dein Firmenname", "url": home["url"],
            "telephone": "+49 …", "address": {"@type": "PostalAddress", "streetAddress": "…", "postalCode": "…", "addressLocality": "…", "addressCountry": "DE"},
        }, ensure_ascii=False, indent=2) + "\n</script>")
    linked = any(schema.get("sameAs") for schema in owner)
    add("geo", 1, "Verknüpfte Profile", "ok" if linked else "warn",
        "Deine anderen Profile sind verknüpft." if linked else "Nenne deine Profile, zum Beispiel Google, Instagram oder LinkedIn. So erkennen KI-Systeme, dass alles zu dir gehört.",
        "" if linked else '"sameAs": ["https://www.instagram.com/dein-name", "https://www.linkedin.com/company/dein-name"]')
    trust = re.search(r"impressum|imprint|legal", home["link_words"]), re.search(r"über uns|ueber-uns|about|team|kontakt|contact", home["link_words"])
    add("geo", 2, "Vertrauen", "ok" if all(trust) else "warn" if any(trust) else "bad",
        "Impressum und Kontakt oder Über-uns sind verlinkt." if all(trust) else "Verlinke auf der Startseite Impressum und Kontakt oder eine Über-uns-Seite.")
    dated = any(page["dated"] for page in pages)
    add("geo", 1, "Aktualität", "ok" if dated else "warn",
        "Auf der Website stehen maschinenlesbare Daten." if dated else "Kein Datum gefunden. Zeige bei Ratgebern und News, wann sie zuletzt geändert wurden.",
        "" if dated else '<time datetime="2026-01-31">Stand: 31. Januar 2026</time>')
    has_llms = site.llms and site.llms.status == 200 and "<html" not in site.llms.text[:500].lower()
    add("geo", 0, "llms.txt", "info", ("Vorhanden. " if has_llms else "Nicht vorhanden. ") + "Die Datei ist freiwillig. Google nutzt sie nicht, und ein Nutzen bei anderen ist nicht belegt.")

    # --- AEO ---
    closed = [p for p in pages if re.search(r"nosnippet|max-snippet:\s*0", p["robots"])]
    add("aeo", 2, "Auszüge erlaubt", "bad" if closed else "ok",
        f"„nosnippet“ verbietet Textauszüge, damit auch direkte Antworten. Betroffen: {_some(closed)}." if closed else "Suchmaschinen dürfen Auszüge zeigen.")
    questions, answered = sum(p["questions"] for p in pages), sum(p["answered"] for p in pages)
    add("aeo", 3, "Fragen als Überschrift", "ok" if questions >= 3 else "warn" if questions else "bad",
        f"{questions} Überschriften stellen eine Frage." if questions >= 3 else ("Nur wenige Überschriften stellen" if questions else "Keine Überschrift stellt") + " eine Frage. Nutze echte Kundenfragen, zum Beispiel „Was kostet …?“ oder „Wie lange dauert …?“",
        "" if questions >= 3 else "<h2>Was kostet eine Wartung?</h2>\n<p>Eine Wartung kostet … Euro und dauert etwa … Minuten.</p>")
    if questions:
        add("aeo", 3, "Kurze Antwort zuerst", "ok" if answered * 3 >= questions * 2 else "warn",
            f"{answered} von {questions} Fragen werden sofort kurz beantwortet." + ("" if answered * 3 >= questions * 2 else " Beantworte die Frage im ersten Absatz mit ein bis drei Sätzen, Details folgen danach."))
    if any(p["words"] > 200 for p in pages):
        per_page("aeo", 2, "Gliederung", [p for p in pages if p["words"] > 200 and p["h2"] < 2], "Lange Seiten sind gut gegliedert.",
                 "Lange Texte ohne Zwischenüberschriften lassen sich schlecht zitieren.")
    lists = sum(p["lists"] for p in pages)
    add("aeo", 1, "Listen und Tabellen", "ok" if lists else "warn",
        "Listen oder Tabellen sind vorhanden." if lists else "Stelle Schritte, Preise oder Vergleiche als Liste oder Tabelle dar.")
    faulty = sum(p["broken_schemas"] for p in pages)
    if faulty:
        add("aeo", 2, "Strukturierte Daten", "bad", f"{faulty} Block mit strukturierten Daten ist fehlerhaft und wird ignoriert." if faulty == 1 else f"{faulty} Blöcke mit strukturierten Daten sind fehlerhaft und werden ignoriert.")
    else:
        kinds = list(dict.fromkeys(kind for schema in schemas for kind in types_of(schema)))
        add("aeo", 2, "Strukturierte Daten", "ok" if kinds else "warn",
            f"Gefunden: {', '.join(kinds[:6])}." if kinds else "Keine strukturierten Daten gefunden. Sie erklären Maschinen, was auf der Seite steht: Unternehmen, Produkt oder Artikel.")
    local = [schema for schema in owner if schema.get("address") or schema.get("openingHours") or schema.get("openingHoursSpecification")]
    if local:
        missing = [label for keys, label in ((("address",), "Adresse"), (("telephone",), "Telefon"), (("openingHours", "openingHoursSpecification"), "Öffnungszeiten"))
                   if not any(schema.get(key) for schema in local for key in keys)]
        add("aeo", 2, "Angaben zum Unternehmen", "warn" if missing else "ok",
            f"Es fehlt: {', '.join(missing)}. Damit kann eine Suche direkt antworten." if missing else "Adresse, Telefon und Öffnungszeiten sind hinterlegt.")
    return checks


def scores(checks):
    points = {"ok": 1, "warn": 0.5, "bad": 0}
    result = {}
    for area, _, _ in AREAS:
        own = [check for check in checks if check["area"] == area and check["weight"]]
        total = sum(check["weight"] for check in own)
        result[area] = round(100 * sum(check["weight"] * points[check["state"]] for check in own) / total) if total else 0
    return result


def _try(url):
    try:
        return fetch(url)
    except FetchError:
        return None


def _candidates(site_domain, home, sitemap, rules, wanted):
    """Most visited pages first, then the sitemap, then links on the home page."""
    urls = [urljoin(home.url, path) for path in wanted]
    links = read_page(home)["links"]
    urls += re.findall(r"<loc>\s*([^<\s]+)", sitemap.text)[:200] if sitemap and sitemap.status == 200 else []
    seen, result = {home.url.rstrip("/")}, []
    for url in urls + links:
        url = url.replace("&amp;", "&")
        try:
            parts = urlsplit(url)
            fits = parts.scheme in ("http", "https") and belongs_to(parts.hostname or "", site_domain)
        except ValueError:
            continue
        if not fits or url.rstrip("/") in seen or re.search(r"\.(xml|pdf|jpe?g|png|webp|svg|gif|zip|css|js|txt)$", parts.path, re.I):
            continue
        # Pages the owner keeps bots away from (such as a cart) are not checked.
        if not rules.can_fetch("SiteCheck", url):
            continue
        seen.add(url.rstrip("/"))
        result.append(url)
    return result[:MAX_PAGES - 1]


def run(domain, wanted=()):
    """Raises FetchError when the home page cannot be read."""
    with ThreadPoolExecutor(MAX_PAGES) as pool:
        insecure = pool.submit(_try, f"http://{domain}/")
        try:
            home = fetch(f"https://{domain}/")
        except FetchError:
            home = insecure.result() or fetch(f"https://www.{domain}/")
        if not belongs_to(urlsplit(home.url).hostname or "", domain):
            raise FetchError(f"{domain} leitet auf {urlsplit(home.url).hostname} weiter. Lege diese Domain an.")
        if home.status in (401, 403, 429, 503):
            raise FetchError(f"Die Website lehnt die Prüfung ab (Fehler {home.status}). Vielleicht blockiert ein Schutz automatische Besucher.")
        if home.status >= 400 or not home.is_html:
            raise FetchError(f"Die Startseite liefert keine lesbare Seite (Status {home.status}).")
        robots, sitemap, llms = pool.map(_try, [urljoin(home.url, name) for name in ("/robots.txt", "/sitemap.xml", "/llms.txt")])
        named = re.search(r"^\s*sitemap:\s*(\S+)", robots.text, re.I | re.M) if robots and robots.status == 200 else None
        if named and not (sitemap and sitemap.status == 200 and "<loc>" in sitemap.text):
            sitemap = _try(named.group(1))
        tree = sitemap
        if sitemap and "<sitemapindex" in sitemap.text:
            children = re.findall(r"<loc>\s*([^<\s]+)", sitemap.text)
            tree = _try(children[0]) if children else None
        urls = _candidates(domain, home, tree, parse_robots(robots), wanted)
        pages = [page for page in pool.map(_try, urls)
                 if page and page.is_html and belongs_to(urlsplit(page.url).hostname or "", domain)]
    unique = {page.url: page for page in pages if page.url != home.url}
    site = Site(domain, home, robots, sitemap, llms, list(unique.values()), insecure.result())
    checks = evaluate(site)
    return {
        "scores": scores(checks), "checks": checks,
        "pages": [{key: page[key] for key in ("url", "path", "status", "title", "description", "words")} for page in site.pages],
    }
