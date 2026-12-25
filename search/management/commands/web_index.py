from django.core.management.base import BaseCommand, CommandError
from urllib.parse import urlparse

from search.models import SearchIndex
from search.web_search import is_configured, provider_name, search_web


class Command(BaseCommand):
    help = "Importiert Metadaten lizenzierter Live-Websuche in den lokalen Suchindex."

    def add_arguments(self, parser):
        parser.add_argument("query", type=str, help="Suchbegriff")
        parser.add_argument("--max", type=int, default=20, help="Maximale Trefferzahl (max. 20 pro Anfrage)")

    def handle(self, *args, **options):
        if not is_configured():
            raise CommandError(
                "Keine Live-Websuche konfiguriert. Setze BRAVE_SEARCH_API_KEY "
                "(oder EXA_API_KEY mit WEB_SEARCH_PROVIDER=exa). "
                "Google-Scraping wird bewusst nicht unterstützt."
            )

        query = options["query"].strip()
        max_results = min(max(options["max"], 1), 20)
        results = search_web(query, max_results)
        if not results:
            raise CommandError(
                "Der Web-Anbieter lieferte keine Treffer. Prüfe Schlüssel, Kontingent und Anfrage."
            )

        indexed = 0
        for item in results:
            url = (item.get("url") or "").strip()
            if not url:
                continue
            domain = item.get("domain") or urlparse(url).netloc.lower()
            SearchIndex.objects.update_or_create(
                url=url,
                defaults={
                    "title": item.get("title") or domain,
                    "description": item.get("description") or "",
                    "content": item.get("description") or "",
                    "category": "Web",
                    "domain": domain,
                },
            )
            indexed += 1

        self.stdout.write(self.style.SUCCESS(
            f"{indexed} Web-Treffer über {provider_name()} in den Index übernommen."
        ))
