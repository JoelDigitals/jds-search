"""Content of the developer portal (/api/): the guides and the reference of the REST API."""
import json
from urllib.parse import urlencode

from django.urls import resolve

RATE_LIMIT_TEXT = "100 Aufrufe pro Stunde, je Schlüssel und Endpunkt"

LISTED_MAIL = {
    "id": 8, "sender": "tom@jds-search.de", "recipient": "mia@jds-search.de", "subject": "Treffen am Montag",
    "folder": "inbox", "is_read": False, "is_starred": False, "created_at": "2026-12-27T16:02:11.120Z",
}
MAIL = {**LISTED_MAIL, "body": "Passt dir 10 Uhr?"}
EVENT = {
    "id": 3, "title": "Zahnarzt", "description": "", "location": "Hauptstraße 5",
    "start_time": "2027-01-11T09:30:00+01:00", "end_time": "2027-01-11T10:00:00+01:00", "all_day": False,
    "color": "#007aff", "calendar": 1, "repeat": "", "repeat_until": None,
}
NOTE = {
    "id": 4, "title": "Einkauf", "content": "Milch, Brot", "color": "#ffffff", "is_pinned": False, "is_archived": False,
    "created_at": "2026-12-28T08:00:00Z", "updated_at": "2026-12-28T08:00:00Z",
}
PRODUCT = {
    "id": 5, "name": "Holzregal", "description": "Eiche, 80 cm breit", "price": "49.00", "image_url": "",
    "category__name": "Möbel", "created_at": "2026-12-19T12:40:00Z",
}

# Parameter: name, type, required, explanation, example (also filled in under "Ausprobieren").
ENDPOINTS = {
    "suche": [
        {
            "id": "search", "method": "GET", "path": "/api/v1/search/", "title": "Suchen", "key": False,
            "text": "Durchsucht Titel, Beschreibung und Text der Seiten im JDS-Index.",
            "params": [
                ("q", "Text", True, "Suchbegriff. Ohne ihn ist die Trefferliste leer.", "kaffee"),
                ("page", "Zahl", False, "Seite der Trefferliste, beginnend bei 1.", ""),
                ("limit", "Zahl", False, "Treffer pro Seite, 1 bis 50. Standard: 10.", "3"),
            ],
            "answer": {
                "query": "kaffee", "page": 1, "total": 42,
                "results": [{
                    "id": 17, "url": "https://beispiel.de/kaffee", "title": "Kaffee richtig zubereiten",
                    "description": "So gelingt Filterkaffee zu Hause.", "category": "Web",
                    "indexed_at": "2026-12-20T09:14:03.512Z",
                }],
            },
            "fields": [
                ("total", "Zahl aller Treffer, nicht nur auf dieser Seite"),
                ("results[].category", "Art des Treffers"),
                ("results[].indexed_at", "Zeitpunkt der Aufnahme in den Index (ISO 8601)"),
            ],
        },
        {
            "id": "stats", "method": "GET", "path": "/api/v1/search/stats/", "title": "Umfang des Index", "key": False,
            "text": "Zahlen zum Suchindex, zum Beispiel für ein Dashboard.",
            "params": [],
            "answer": {
                "total_indexed": 12840, "today_indexed": 96,
                "categories": [{"category": "Web", "count": 11020}], "searches_total": 5310,
            },
            "fields": [
                ("today_indexed", "Aufgenommene Seiten der letzten 24 Stunden"),
                ("categories", "Die 20 häufigsten Kategorien"),
            ],
        },
    ],
    "mail": [
        {
            "id": "inbox", "method": "GET", "path": "/api/v1/mail/inbox/", "title": "Mails auflisten", "key": True,
            "text": "Die Mails eines Ordners, neueste zuerst, 50 pro Seite. Den Text einer Mail holst du einzeln ab.",
            "params": [
                ("folder", "Text", False, "inbox, sent, draft, archive, spam oder trash. Standard: inbox.", "inbox"),
                ("unread", "Ja/Nein", False, "Mit true nur ungelesene Mails.", ""),
                ("q", "Text", False, "Nur Mails mit diesem Begriff in Betreff, Text oder Adressen.", ""),
                ("page", "Zahl", False, "Seite der Liste, beginnend bei 1.", ""),
            ],
            "answer": {
                "folder": "inbox", "count": 1, "page": 1, "total": 1, "messages": [LISTED_MAIL],
            },
            "fields": [("count", "Zahl der Mails auf dieser Seite"), ("total", "Zahl aller passenden Mails"),
                       ("messages[].is_read", "Schon gelesen"), ("messages[].is_starred", "Mit Stern markiert")],
        },
        {
            "id": "message", "method": "GET", "path": "/api/v1/mail/messages/{id}/", "title": "Mail lesen", "key": True,
            "text": "Eine einzelne Mail mit ihrem Text. Sie gilt danach nicht von selbst als gelesen.",
            "params": [("id", "Zahl", True, "Nummer der Mail aus der Liste.", "8")],
            "answer": MAIL, "fields": [("body", "Text der Mail")],
        },
        {
            "id": "change", "method": "PATCH", "path": "/api/v1/mail/messages/{id}/", "title": "Mail ändern", "key": True,
            "text": "Markiert eine Mail oder verschiebt sie. Sende nur, was sich ändern soll.",
            "params": [
                ("id", "Zahl", True, "Nummer der Mail.", "8"),
                ("is_read", "Ja/Nein", False, "Gelesen oder ungelesen.", "true"),
                ("is_starred", "Ja/Nein", False, "Stern setzen oder entfernen.", ""),
                ("folder", "Text", False, "Verschieben nach inbox, archive, spam oder trash.", "archive"),
            ],
            "answer": {**MAIL, "folder": "archive", "is_read": True}, "fields": [],
        },
        {
            "id": "trash", "method": "DELETE", "path": "/api/v1/mail/messages/{id}/", "title": "Mail in den Papierkorb",
            "key": True, "text": "Verschiebt die Mail in den Papierkorb. Endgültig löschen kannst du sie nur in JDS Mail.",
            "warning": "Verschiebt die Mail wirklich in den Papierkorb.",
            "params": [("id", "Zahl", True, "Nummer der Mail.", "8")],
            "answer": {"status": "trashed"}, "fields": [],
        },
        {
            "id": "send", "method": "POST", "path": "/api/v1/mail/send/", "title": "Mail senden", "key": True,
            "text": "Sendet eine Mail von deiner JDS-Adresse. Andere JDS-Adressen erreichst du immer; ob Mails nach "
                    "außen gehen, hängt von deinem Konto ab.",
            "warning": "Hier wird wirklich eine Mail verschickt.",
            "params": [
                ("to", "Text", True, "Adresse des Empfängers.", ""),
                ("subject", "Text", False, "Betreff. Nach 500 Zeichen wird er abgeschnitten.", "Hallo von der API"),
                ("body", "Text", False, "Text der Mail.", "Meine erste Mail über die JDS API."),
            ],
            "answer": {"status": "sent", "id": 9},
            "fields": [("status", "sent, sobald die Mail zugestellt oder übergeben ist"),
                       ("id", "Nummer der Mail im Ordner sent")],
            "errors": [("400", "Die Adresse in to ist ungültig"),
                       ("502", "Nicht zugestellt; der Grund steht in error, die Mail liegt in den Entwürfen")],
        },
    ],
    "kalender": [
        {
            "id": "events", "method": "GET", "path": "/api/v1/calendar/events/", "title": "Termine auflisten", "key": True,
            "text": "Mit from oder to bekommst du alle Termine eines Zeitraums, Serien mit jedem einzelnen Termin. "
                    "Ohne beide kommt jeder Eintrag einmal, der älteste zuerst, 50 pro Seite.",
            "params": [
                ("from", "Tag", False, "Erster Tag. Standard: heute, wenn to angegeben ist.", "2027-01-01"),
                ("to", "Tag", False, "Der Tag nach dem letzten, höchstens 400 Tage nach from. Standard: 30 Tage.",
                 "2027-02-01"),
                ("q", "Text", False, "Nur Termine mit diesem Begriff in Titel, Beschreibung oder Ort.", ""),
                ("page", "Zahl", False, "Seite der Liste. Gilt nur ohne from und to.", ""),
            ],
            "answer": {"count": 1, "events": [EVENT]},
            "fields": [
                ("events[].start_time", "Beginn in deutscher Zeit (ISO 8601)"),
                ("events[].calendar", "Nummer des Kalenders"),
                ("events[].repeat", "Rhythmus der Serie, sonst leer"),
                ("page, total", "Nur ohne from und to: Seite und Zahl aller Termine"),
            ],
        },
        {
            "id": "create", "method": "POST", "path": "/api/v1/calendar/events/", "title": "Termin anlegen", "key": True,
            "text": "Trägt einen Termin ein. Zeiten ohne Zeitzone gelten als deutsche Zeit. Antwortet mit Status 201.",
            "warning": "Trägt den Termin wirklich in deinen Kalender ein.",
            "params": [
                ("title", "Text", True, "Titel, höchstens 300 Zeichen.", "Zahnarzt"),
                ("start_time", "Zeitpunkt", True, "Beginn, zum Beispiel 2027-01-11T09:30.", "2027-01-11T09:30"),
                ("end_time", "Zeitpunkt", False, "Ende. Standard: eine Stunde nach dem Beginn.", "2027-01-11T10:00"),
                ("all_day", "Ja/Nein", False, "Mit true dauert der Termin ganze Tage, die Uhrzeiten zählen nicht.", ""),
                ("location", "Text", False, "Ort, höchstens 500 Zeichen.", "Hauptstraße 5"),
                ("description", "Text", False, "Beschreibung.", ""),
                ("calendar", "Zahl", False, "Nummer des Kalenders. Standard: dein erster.", ""),
                ("color", "Text", False, "Farbe wie #1f63d6. Standard: Farbe des Kalenders.", ""),
                ("repeat", "Text", False, "daily, weekly, biweekly, monthly oder yearly.", ""),
                ("repeat_until", "Tag", False, "Letzter Tag der Wiederholung.", ""),
            ],
            "answer": EVENT, "fields": [("id", "Nummer, mit der du den Termin später änderst oder löschst")],
        },
        {
            "id": "event", "method": "GET", "path": "/api/v1/calendar/events/{id}/", "title": "Termin abrufen",
            "key": True, "text": "Ein einzelner Termin. Bei einer Serie sind es die Zeiten des ersten Termins.",
            "params": [("id", "Zahl", True, "Nummer des Termins.", "3")], "answer": EVENT, "fields": [],
        },
        {
            "id": "change", "method": "PATCH", "path": "/api/v1/calendar/events/{id}/", "title": "Termin ändern",
            "key": True,
            "text": "Sende nur, was sich ändern soll, möglich ist alles wie beim Anlegen. Änderst du nur den Beginn, "
                    "bleibt die Dauer gleich.",
            "params": [
                ("id", "Zahl", True, "Nummer des Termins.", "3"),
                ("title", "Text", False, "Neuer Titel.", ""),
                ("start_time", "Zeitpunkt", False, "Neuer Beginn.", "2027-01-11T14:00"),
                ("location", "Text", False, "Neuer Ort.", ""),
            ],
            "answer": {**EVENT, "start_time": "2027-01-11T14:00:00+01:00", "end_time": "2027-01-11T14:30:00+01:00"},
            "fields": [],
            "errors": [("409", "Zeiten einer Serie änderst du im JDS Kalender. Eingebundene Kalender anderer Anbieter "
                               "kannst du nur lesen")],
        },
        {
            "id": "delete", "method": "DELETE", "path": "/api/v1/calendar/events/{id}/", "title": "Termin löschen",
            "key": True, "text": "Löscht den Termin endgültig, bei einer Serie alle ihre Termine.",
            "warning": "Löscht den Termin endgültig.",
            "params": [("id", "Zahl", True, "Nummer des Termins.", "3")], "answer": {"status": "deleted"}, "fields": [],
        },
        {
            "id": "calendars", "method": "GET", "path": "/api/v1/calendar/calendars/", "title": "Kalender auflisten",
            "key": True, "text": "Alle deine Kalender mit der Nummer, die du beim Anlegen von Terminen brauchst.",
            "params": [],
            "answer": {"calendars": [{"id": 1, "name": "Mein Kalender", "color": "#007aff", "read_only": False}]},
            "fields": [("calendars[].read_only", "true bei eingebundenen Kalendern anderer Anbieter")],
        },
    ],
    "notizen": [
        {
            "id": "list", "method": "GET", "path": "/api/v1/notes/", "title": "Notizen auflisten", "key": True,
            "text": "Angeheftete Notizen zuerst, danach die zuletzt geänderten, 50 pro Seite.",
            "params": [
                ("q", "Text", False, "Nur Notizen mit diesem Begriff in Titel oder Text.", ""),
                ("archived", "Ja/Nein", False, "Mit true die Notizen aus dem Archiv.", ""),
                ("page", "Zahl", False, "Seite der Liste, beginnend bei 1.", ""),
            ],
            "answer": {"count": 1, "page": 1, "total": 1, "notes": [NOTE]},
            "fields": [("total", "Zahl aller passenden Notizen"), ("notes[].is_pinned", "Angeheftet")],
        },
        {
            "id": "create", "method": "POST", "path": "/api/v1/notes/", "title": "Notiz anlegen", "key": True,
            "text": "Braucht title oder content. Antwortet mit Status 201.",
            "warning": "Legt die Notiz wirklich in deinem Konto an.",
            "params": [
                ("title", "Text", False, "Titel, höchstens 300 Zeichen.", "Einkauf"),
                ("content", "Text", False, "Text der Notiz.", "Milch, Brot"),
                ("color", "Text", False, "Farbe wie #ffe58a. Standard: weiß.", ""),
                ("is_pinned", "Ja/Nein", False, "Oben anheften.", ""),
            ],
            "answer": NOTE, "fields": [("id", "Nummer, mit der du die Notiz später änderst oder löschst")],
        },
        {
            "id": "note", "method": "GET", "path": "/api/v1/notes/{id}/", "title": "Notiz abrufen", "key": True,
            "text": "Eine einzelne Notiz.",
            "params": [("id", "Zahl", True, "Nummer der Notiz.", "4")], "answer": NOTE, "fields": [],
        },
        {
            "id": "change", "method": "PATCH", "path": "/api/v1/notes/{id}/", "title": "Notiz ändern", "key": True,
            "text": "Sende nur, was sich ändern soll. content ersetzt den ganzen Text.",
            "params": [
                ("id", "Zahl", True, "Nummer der Notiz.", "4"),
                ("title", "Text", False, "Neuer Titel.", ""),
                ("content", "Text", False, "Neuer Text.", "Milch, Brot, Käse"),
                ("color", "Text", False, "Neue Farbe.", ""),
                ("is_pinned", "Ja/Nein", False, "Anheften oder lösen.", ""),
                ("is_archived", "Ja/Nein", False, "Ins Archiv legen oder zurückholen.", ""),
            ],
            "answer": {**NOTE, "content": "Milch, Brot, Käse"}, "fields": [],
        },
        {
            "id": "delete", "method": "DELETE", "path": "/api/v1/notes/{id}/", "title": "Notiz löschen", "key": True,
            "text": "Löscht die Notiz endgültig. Willst du sie behalten, setze stattdessen is_archived auf true.",
            "warning": "Löscht die Notiz endgültig.",
            "params": [("id", "Zahl", True, "Nummer der Notiz.", "4")], "answer": {"status": "deleted"}, "fields": [],
        },
    ],
    "marktplatz": [
        {
            "id": "products", "method": "GET", "path": "/api/v1/marketplace/products/", "title": "Produkte auflisten",
            "key": False, "text": "Alle aktiven Produkte, neueste zuerst, 50 pro Seite, und alle Kategorien.",
            "params": [
                ("q", "Text", False, "Nur Produkte, in deren Name oder Beschreibung der Begriff vorkommt.", ""),
                ("category", "Text", False, "Nur Produkte dieser Kategorie, angegeben mit ihrem slug.", ""),
                ("page", "Zahl", False, "Seite der Liste, beginnend bei 1.", ""),
            ],
            "answer": {
                "count": 1, "page": 1, "total": 1, "products": [PRODUCT],
                "categories": [{"id": 2, "name": "Möbel", "slug": "moebel"}],
            },
            "fields": [("products[].price", "Preis in Euro, als Text, damit nichts gerundet wird"),
                       ("products[].category__name", "Name der Kategorie oder null")],
        },
        {
            "id": "product", "method": "GET", "path": "/api/v1/marketplace/products/{id}/", "title": "Produkt abrufen",
            "key": False, "text": "Ein einzelnes aktives Produkt.",
            "params": [("id", "Zahl", True, "Nummer des Produkts.", "5")], "answer": PRODUCT, "fields": [],
        },
        {
            "id": "create", "method": "POST", "path": "/api/v1/marketplace/products/", "title": "Produkt anbieten",
            "key": True, "text": "Stellt ein Produkt unter deinem Namen in den Marktplatz. Antwortet mit Status 201.",
            "warning": "Das Produkt ist sofort für alle sichtbar.",
            "params": [
                ("name", "Text", True, "Name, höchstens 500 Zeichen.", "Holzregal"),
                ("price", "Text", True, "Preis in Euro.", "49.00"),
                ("description", "Text", False, "Beschreibung.", "Eiche, 80 cm breit"),
                ("category", "Text", False, "Kategorie, angegeben mit ihrem slug.", ""),
                ("image_url", "Text", False, "Adresse eines Bildes mit https://, höchstens 200 Zeichen.", ""),
            ],
            "answer": {**PRODUCT, "category__name": None}, "fields": [],
        },
        {
            "id": "change", "method": "PATCH", "path": "/api/v1/marketplace/products/{id}/", "title": "Produkt ändern",
            "key": True, "text": "Geht nur bei eigenen Produkten. Sende nur, was sich ändern soll.",
            "warning": "Die Änderung ist sofort für alle sichtbar.",
            "params": [
                ("id", "Zahl", True, "Nummer des Produkts.", "5"),
                ("name", "Text", False, "Neuer Name.", ""),
                ("price", "Text", False, "Neuer Preis.", "39.00"),
                ("description", "Text", False, "Neue Beschreibung.", ""),
                ("category", "Text", False, "Neue Kategorie.", ""),
                ("image_url", "Text", False, "Neues Bild.", ""),
            ],
            "answer": {**PRODUCT, "price": "39.00"}, "fields": [],
        },
        {
            "id": "remove", "method": "DELETE", "path": "/api/v1/marketplace/products/{id}/",
            "title": "Produkt herausnehmen", "key": True,
            "text": "Nimmt ein eigenes Produkt aus dem Marktplatz. Zurückholen kannst du es über die API nicht.",
            "warning": "Nimmt das Produkt sofort aus dem Marktplatz.",
            "params": [("id", "Zahl", True, "Nummer des Produkts.", "5")], "answer": {"status": "removed"}, "fields": [],
        },
    ],
    "profil": [
        {
            "id": "profile", "method": "GET", "path": "/api/v1/user/profile/", "title": "Eigenes Profil", "key": True,
            "text": "Das Konto, zu dem der Schlüssel gehört. Gut geeignet, um einen Schlüssel zu testen.",
            "params": [],
            "answer": {
                "username": "mia", "email": "mia@jds-search.de", "date_joined": "2026-11-02T10:00:00+00:00",
                "api_keys": [{"name": "Mein Server", "prefix": "jds_3f9a1c", "rights": "mail:read", "request_count": 12,
                              "last_used": "2026-12-28T07:55:41.300Z"}],
            },
            "fields": [("api_keys", "Aktive Schlüssel des Kontos, nur mit ihren ersten Zeichen"),
                       ("api_keys[].rights", "Rechte des Schlüssels, mit Leerzeichen getrennt")],
        },
    ],
}

# slug: group, name in the menu, icon, one line for cards and search engines, further words for the search
PAGES = {
    "erste-schritte": ("Grundlagen", "Erste Schritte", "home", "In drei Schritten zum ersten Aufruf.",
                       "start schnellstart quickstart beispiel anfang"),
    "schluessel": ("Grundlagen", "API-Schlüssel", "lock", "Schlüssel anlegen, mitsenden und sicher aufbewahren.",
                   "key authentifizierung authorization bearer token header auth"),
    "rechte": ("Grundlagen", "Rechte", "eye", "Festlegen, was ein Schlüssel darf und was nicht.",
               "scopes berechtigung nur lesen schreiben zugriff 403"),
    "limits": ("Grundlagen", "Limits und Fehler", "warn", "Wie viele Aufrufe möglich sind und was Fehler bedeuten.",
               "rate limit quota statuscode error 401 403 429 cors browser"),
    "antworten": ("Grundlagen", "Format der Antworten", "note", "JSON, Zeiten, Preise und weitere Seiten.",
                  "datum zeitzone paginierung page blättern decimal utf-8"),
    "schreiben": ("Grundlagen", "Anlegen, ändern, löschen", "plus", "Wie du mit POST, PATCH und DELETE Daten schreibst.",
                  "methode json created 201 404 409 schreiben update"),
    "suche": ("REST API", "Suche", "search", "Treffer aus dem JDS-Index als JSON.", "search index web statistik"),
    "mail": ("REST API", "Mail", "mail", "Mails lesen, sortieren und senden.", "email e-mail inbox senden postfach"),
    "kalender": ("REST API", "Kalender", "calendar", "Termine abrufen, anlegen, ändern und löschen.", "planner events termin"),
    "notizen": ("REST API", "Notizen", "note", "Notizen abrufen, anlegen, ändern und löschen.", "notes zettel merken"),
    "marktplatz": ("REST API", "Marktplatz", "cart", "Produkte finden und selbst anbieten.", "marketplace shop produkt"),
    "profil": ("REST API", "Profil", "user", "Daten des eigenen Kontos abrufen.", "user konto account"),
    "anmelden": ("Für deine Website", "Mit JDS anmelden", "user", "Besucher melden sich mit ihrem JDS-Konto an.",
                 "oauth oauth2 login sso pkce client secret userinfo"),
    "anmelden-server": ("Für deine Website", "Anmeldung mit Server", "globe", "Komplettes Beispiel in Python zum Übernehmen.",
                        "oauth flask python login client secret state"),
    "anmelden-app": ("Für deine Website", "Anmeldung ohne Server", "phone", "Für Apps und reine Browser-Seiten, mit PKCE.",
                     "oauth javascript spa code_verifier code_challenge login"),
    "tokens": ("Für deine Website", "Tokens", "repeat", "Zugänge erneuern, zurückgeben und mit Entzug umgehen.",
               "oauth refresh_token access_token revoke widerrufen erneuern"),
    "search-console": ("Für deine Website", "Search Console", "globe", "Deine Website in die JDS-Suche bringen.",
                       "sitemap robots noindex seo domain bestätigen index"),
    "insights": ("Für deine Website", "Insights", "chart", "Besucher zählen, ohne Cookies.",
                 "statistik analytics tracking ereignisse events script"),
    "news": ("Für deine Website", "News melden", "news", "Neue Artikel sofort in die JDS-Suche bringen.",
             "artikel blog nachrichten script tag schema"),
    "cloud": ("Für deine Website", "Cloud-Upload", "up", "Dateien hochladen und einen Link bekommen.",
              "datei file upload speicher storage"),
    "suchfeld": ("Beispiele", "Suchfeld", "search", "Die JDS-Suche in deine eigene Website einbauen.",
                 "tutorial flask javascript website formular"),
    "kontaktformular": ("Beispiele", "Kontaktformular", "mail", "Nachrichten von deiner Website in dein JDS-Postfach.",
                        "tutorial flask formular nachricht mail email spam"),
    "terminliste": ("Beispiele", "Nächste Termine", "calendar", "Kommende Termine mit einem kleinen Programm auflisten.",
                    "tutorial python cron kalender"),
    "termine-eintragen": ("Beispiele", "Termine aus einer Tabelle", "calendar", "Eine CSV-Datei in den Kalender übernehmen.",
                          "tutorial python csv excel import"),
    "mails-sortieren": ("Beispiele", "Mails sortieren", "archive", "Newsletter von selbst ins Archiv legen.",
                        "tutorial python filter automatisch regel newsletter"),
    "hilfe": ("Hilfe", "Häufige Probleme", "warn", "Fehlermeldungen und wie du sie behebst.",
              "support faq cors invalid_grant invalid_client redirect_uri fehler kontakt"),
}


def menu():
    """[(group, [page, ...])] in the order of PAGES."""
    groups = {}
    for slug, (group, name, icon, text, _words) in PAGES.items():
        groups.setdefault(group, []).append({"slug": slug, "name": name, "icon": icon, "text": text})
    return list(groups.items())


def neighbours(slug):
    """The pages before and after this one, None at both ends."""
    slugs = list(PAGES)
    at = slugs.index(slug)
    return [{"slug": other, "name": PAGES[other][1]} if other else None
            for other in (slugs[at - 1] if at else None, slugs[at + 1] if at + 1 < len(slugs) else None)]


def find(query):
    """Pages that contain every word of the query, matches in the name first."""
    words = query.lower().split()
    hits = []
    for slug, (group, name, icon, text, more) in PAGES.items():
        parts = [slug, group, name, text, more]
        for item in ENDPOINTS.get(slug, []):
            parts += [item["path"], item["title"], item["text"], *(param[0] for param in item["params"])]
        haystack = " ".join(parts).lower()
        if words and all(word in haystack for word in words):
            hits.append({"slug": slug, "name": name, "icon": icon, "text": text, "group": group})
    return sorted(hits, key=lambda hit: words[0] not in hit["name"].lower())


def _value(kind, example):
    if kind == "Ja/Nein":
        return example == "true"
    return int(example) if kind == "Zahl" else example


def samples(item, site):
    """The same call in three languages: [(language, code)]."""
    values = {name: _value(kind, example or "tom@jds-search.de") for name, kind, needed, _text, example in item["params"]
              if example or needed}
    path, method = item["path"], item["method"]
    if "{id}" in path:
        path = path.replace("{id}", str(values.pop("id")))
    url, sends = site + path, method in ("POST", "PATCH")
    full = url + (f"?{urlencode(values)}" if values and not sends else "")
    data = json.dumps(values, ensure_ascii=False)

    curl = ["curl " + (f"-X {method} " if method in ("PATCH", "DELETE") else "") + f'"{full}"']
    if item["key"]:
        curl.append('-H "Authorization: Bearer $JDS_KEY"')
    if sends:
        curl += ['-H "Content-Type: application/json"', f"-d '{data}'"]

    python = [f'    "{url}",']
    if item["key"]:
        python.append('    headers={"Authorization": f"Bearer {os.environ[\'JDS_KEY\']}"},')
    if values:
        python.append(f"    {'json' if sends else 'params'}={values if sends else data},".replace("'", '"'))
    python = "\n".join([
        *(["import os"] if item["key"] else []), "import requests", "",
        f"answer = requests.{method.lower()}(", *python, "    timeout=10,", ")",
        "answer.raise_for_status()", "print(answer.json())",
    ])

    options = [f'  method: "{method}",'] if method != "GET" else []
    headers = (['Authorization: `Bearer ${process.env.JDS_KEY}`'] if item["key"] else []) + (
        ['"Content-Type": "application/json"'] if sends else [])
    if headers:
        options.append(f"  headers: {{ {', '.join(headers)} }},")
    if sends:
        options.append(f"  body: JSON.stringify({data}),")
    call = f'"{full}"' + (", {\n" + "\n".join(options) + "\n}" if options else "")
    node = f"const answer = await fetch({call});\nif (!answer.ok) throw new Error(await answer.text());\n" \
           "console.log(await answer.json());"
    return [("curl", " \\\n  ".join(curl)), ("Python", python), ("Node.js", node)]


def right(item):
    """The right a call needs, read from the API itself so that both always agree."""
    view = resolve(item["path"].replace("{id}", "1")).func
    return getattr(view, "rights", {}).get(item["method"])


def by_right():
    """[(right, [endpoint, ...])] for the overview of all rights."""
    found = {}
    for slug, items in ENDPOINTS.items():
        for item in items:
            if right(item):
                found.setdefault(right(item), []).append({"slug": slug, "id": item["id"], "title": item["title"]})
    return list(found.items())


def reference(slug, site):
    """The endpoints of a page, ready for the template."""
    return [{
        **item, "samples": samples(item, site), "right": right(item),
        "answer": json.dumps(item["answer"], ensure_ascii=False, indent=2),
        "params": [dict(zip(("name", "type", "needed", "text", "example"), param)) for param in item["params"]],
    } for item in ENDPOINTS.get(slug, [])]
