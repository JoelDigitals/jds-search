from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Veraltet: Google-Scraping ist nicht zulässig. Nutzt stattdessen web_index."

    def add_arguments(self, parser):
        parser.add_argument("query", nargs="?", type=str, help="Suchbegriff (wird nicht verwendet)")
        parser.add_argument("--max", type=int, default=10)
        parser.add_argument("--delay", type=float, default=1.5)

    def handle(self, *args, **options):
        raise CommandError(
            "Google-Scraping wurde deaktiviert: Es verstößt gegen die Google-Nutzungsbedingungen "
            "und wird durch Bot-Schutz blockiert. Die offizielle Custom-Search-JSON-API ist für "
            "neue Kunden geschlossen und endet am 01.01.2027. "
            "Google-Treffer zeigt die Suchseite, wenn GOOGLE_CSE_ID gesetzt ist. "
            "Webseiten in den eigenen Index holen: python manage.py web_index \"suchbegriff\""
        )
