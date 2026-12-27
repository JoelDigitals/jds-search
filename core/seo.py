"""Everything Google needs to find and understand public JDS pages."""
import json

from django.conf import settings
from django.urls import reverse
from django.utils.safestring import mark_safe

# Personal pages and tools; everything else is meant to be found.
PRIVATE_PREFIXES = (
    "/login/", "/password/", "/register/", "/logout/", "/oauth/", "/profile/", "/developer/", "/mail/", "/planner/", "/notes/",
    "/marketplace/cart/", "/marketplace/create/", "/present/my/", "/insights/", "/console/", "/search/history/",
    "/search/verify/", "/search/ads/", "/search/wallet/", "/search/admin/", "/search/dns-guide/",
)
# Invented sample businesses must not end up in Google.
DEMO_PREFIX = "demo_"


def site_url(request):
    """One fixed address, so Google does not see subdomains and onrender.com as duplicates."""
    if settings.DEBUG:
        return f"{request.scheme}://{request.get_host()}"
    return f"https://{settings.BASE_DOMAIN}"


def is_indexable(request):
    match = request.resolver_match
    if match and (match.kwargs.get("username") or "").startswith(DEMO_PREFIX):
        return False
    # The explanation is for everyone; the domains of a user are not.
    if request.path == "/insights/":
        return not request.GET and not request.user.is_authenticated
    # Google does not want search results and filter pages in its index.
    return not request.GET and not request.path.startswith(PRIVATE_PREFIXES)


def json_ld(data):
    text = json.dumps({"@context": "https://schema.org", **data}, ensure_ascii=False)
    for char in "<>&":
        text = text.replace(char, f"\\u{ord(char):04x}")
    return mark_safe(f'<script type="application/ld+json">{text}</script>')


# Shown on the start page and, word for word, given to search engines and AI systems.
FAQ = [
    ("Was ist JDS Search?",
     "JDS Search ist eine deutschsprachige Suche für Webseiten, Unternehmen, Produkte und News. Dazu gehören ein "
     "KI-Assistent, Karten, Mail, Kalender, Notizen und ein Marktplatz. Entwickelt wird JDS Search von Joel Digitals."),
    ("Wie kommt mein Unternehmen in die Suche?",
     "Lege ein Konto an und erstelle unter Present ein Profil mit Kategorie, Adresse und Öffnungszeiten. Sobald du es "
     "veröffentlichst, erscheint es in der Suche und auf der Karte."),
    ("Was kann der KI-Assistent JDAI?",
     "JDAI beantwortet Fragen, schreibt Texte und fasst Suchergebnisse zusammen. Er arbeitet mit Open-Source-Modellen."),
    ("Kann ich die Besucher meiner Website auswerten?",
     "Ja, mit Insights. Du siehst Besucher, Quellen und Seiten, ohne Cookies und ohne gespeicherte IP-Adressen. Eine "
     "Prüfung zeigt, was bei Suchmaschinen und KI-Assistenten fehlt."),
]


def website_schema(request):
    site = site_url(request)
    owner = {"@id": f"{site}/#organization"}
    return json_ld({"@graph": [
        {"@type": "WebSite", "@id": f"{site}/#website", "name": "JDS Search", "url": f"{site}/", "inLanguage": "de",
         "publisher": owner},
        {"@type": "Organization", **owner, "name": "Joel Digitals", "url": "https://joel-digitals.de/",
         "logo": f"{site}/static/icon-192.png", "email": "info@joel-digitals.com"},
        {"@type": "FAQPage", "@id": f"{site}/#faq", "mainEntity": [
            {"@type": "Question", "name": question, "acceptedAnswer": {"@type": "Answer", "text": answer}}
            for question, answer in FAQ
        ]},
    ]})


def breadcrumbs(request, *steps):
    """steps: (name, path), from the overview to the current page."""
    site = site_url(request)
    return json_ld({"@type": "BreadcrumbList", "itemListElement": [
        {"@type": "ListItem", "position": number, "name": name, "item": site + path}
        for number, (name, path) in enumerate(steps, 1)
    ]})


def business_schema(request, profile, reviews):
    data = {
        "@type": "LocalBusiness",
        "name": profile.business_name,
        "url": site_url(request) + reverse("present_profile", args=[profile.user.username]),
        "description": profile.description or profile.slogan,
        "image": profile.logo_url,
        "telephone": profile.phone,
        "email": profile.email,
        "address": profile.address,
        "sameAs": profile.website,
    }
    data = {key: value for key, value in data.items() if value}
    if profile.latitude is not None and profile.longitude is not None:
        data["geo"] = {
            "@type": "GeoCoordinates", "latitude": profile.latitude, "longitude": profile.longitude,
        }
    if reviews:
        data["aggregateRating"] = {
            "@type": "AggregateRating",
            "ratingValue": round(sum(review.rating for review in reviews) / len(reviews), 1),
            "reviewCount": len(reviews),
        }
    return json_ld(data)


def product_schema(request, product):
    data = {
        "@type": "Product",
        "name": product.name,
        "description": product.description,
        "image": product.image_url,
        "offers": {
            "@type": "Offer", "price": str(product.price), "priceCurrency": "EUR",
            "availability": "https://schema.org/InStock",
            "url": site_url(request) + reverse("product_detail", args=[product.pk]),
        },
    }
    return json_ld({key: value for key, value in data.items() if value})
