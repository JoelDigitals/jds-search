from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Liest viele Websites ein (wie crawl, mit kommagetrennten Start-URLs)"

    def add_arguments(self, parser):
        parser.add_argument("--seed", type=str, help="Seed-URLs (kommagetrennt)")
        parser.add_argument("--depth", type=int, default=1)
        parser.add_argument("--delay", type=float, default=1.0)
        parser.add_argument("--max", type=int, default=500)

    def handle(self, *args, **options):
        seeds = [url.strip() for url in (options["seed"] or "").split(",") if url.strip()]
        if not seeds:
            raise CommandError("Beispiel: bulk_crawl --seed URL1,URL2 --depth 2 --max 500")
        call_command("crawl", *seeds, depth=options["depth"], delay=options["delay"], max=options["max"],
                     stdout=self.stdout)
