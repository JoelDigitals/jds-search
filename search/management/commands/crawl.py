from django.core.management.base import BaseCommand

from search.crawler import crawl


class Command(BaseCommand):
    help = "Liest Websites mit allen Metadaten in den Suchindex ein"

    def add_arguments(self, parser):
        parser.add_argument("url", nargs="+", help="Start-URLs")
        parser.add_argument("--depth", type=int, default=1, help="Crawl-Tiefe (default: 1)")
        parser.add_argument("--delay", type=float, default=1.5, help="Sekunden zwischen Requests")
        parser.add_argument("--max", type=int, default=50, help="Max Seiten (default: 50)")
        parser.add_argument("--same-site", action="store_true", help="Nur Links derselben Website folgen")

    def handle(self, *args, **options):
        starts = [url if url.startswith("http") else "https://" + url for url in options["url"]]
        entries = crawl(starts, options["depth"], options["max"], options["delay"], options["same_site"],
                        self.stdout.write)
        self.stdout.write(self.style.SUCCESS(f"Fertig: {len(entries)} Seiten indexiert"))
