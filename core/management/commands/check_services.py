from django.conf import settings
from django.core.management.base import BaseCommand

from core import joel_digitals
from jdai import llm
from search import web_search


class Command(BaseCommand):
    help = "Prüft mit je einer echten Anfrage, ob KI-Anbieter und Websuche funktionieren."

    def good(self, name, text):
        self.stdout.write(self.style.SUCCESS(f"  OK      {name}: ") + text)

    def bad(self, name, text):
        self.stdout.write(self.style.ERROR(f"  FEHLER  {name}: ") + text)

    def missing(self, name, text):
        self.stdout.write(self.style.WARNING(f"  FEHLT   {name}: ") + text)

    def handle(self, *args, **options):
        self.stdout.write("KI-Modelle")
        if not settings.GROQ_API_KEY:
            self.missing("Groq", "GROQ_API_KEY setzen, Schlüssel: https://console.groq.com/keys")
        if not settings.OPENROUTER_API_KEY:
            self.missing("OpenRouter", "OPENROUTER_API_KEY setzen, Schlüssel: https://openrouter.ai/settings/keys")
        for provider in llm.providers():
            name = f"{provider['name']} ({provider['model']})"
            state = llm._state(provider)
            if not state["ok"]:
                self.bad(name, state["reason"])
                continue
            question = [{"role": "user", "content": "Antworte nur mit dem Wort: Hallo"}]
            try:
                answer = "".join(llm.stream_from(provider, state["model"], question, 50, 0))
                self.good(name, answer.strip()[:60])
            except llm.AIError as exc:
                self.bad(name, str(exc))

        self.stdout.write("Websuche")
        names = web_search.configured()
        if not names:
            self.missing("Tavily", "TAVILY_API_KEY setzen, Schlüssel: https://app.tavily.com")
        else:
            results = web_search.search_web("Wetter Berlin", 3)
            if results:
                self.good(results[0]["provider"], f"{len(results)} Treffer")
            else:
                self.bad(", ".join(names), "keine Treffer; Schlüssel und Kontingent prüfen")

        self.stdout.write("Mail")
        if settings.SMTP2GO_API_KEY or settings.RESEND_API_KEY or settings.EMAIL_HOST_USER:
            self.good("Versand", "SMTP2GO" if settings.SMTP2GO_API_KEY else "Resend" if settings.RESEND_API_KEY else f"SMTP über {settings.EMAIL_HOST}")
        else:
            self.missing("Versand", "SMTP2GO_API_KEY und MAIL_SENDERS setzen, Domain und Schlüssel: https://www.smtp2go.com")
        if settings.MAIL_WEBHOOK_SECRET:
            self.good("Empfang", "Geheimnis gesetzt; Ziel bei Forward Email: /mail/webhook/?secret=...")
        else:
            self.missing("Empfang", "MAIL_WEBHOOK_SECRET setzen und als Ziel bei Forward Email eintragen")

        if settings.MAIL_ACCOUNT_KEY:
            self.good("Andere Postfächer", "Gmail über Google" if settings.GOOGLE_CLIENT_ID else "IMAP, ohne Google-Freigabe")
        else:
            self.missing("Andere Postfächer", "MAIL_ACCOUNT_KEY auf einen langen Zufallswert setzen")

        self.stdout.write("Google")
        for name, value, hint in (
            ("Google-Ergebnisse", settings.GOOGLE_CSE_ID,
             "GOOGLE_CSE_ID setzen: https://programmablesearchengine.google.com"),
            ("Search Console", settings.GOOGLE_SITE_VERIFICATION,
             "GOOGLE_SITE_VERIFICATION setzen: https://search.google.com/search-console"),
        ):
            self.good(name, "eingetragen") if value else self.missing(name, hint)

        self.stdout.write("Joel-Digitals-App")
        if not joel_digitals.configured():
            self.missing("Zugangsdaten", "JOEL_DIGITALS_CLIENT_ID und JOEL_DIGITALS_CLIENT_SECRET setzen")
        else:
            try:
                joel_digitals.create_link_code()
                self.good("Schnittstelle", "Zugangsdaten gültig")
            except joel_digitals.AppError as exc:
                self.bad("Schnittstelle", f"{exc} Stimmen die Zugangsdaten?")
