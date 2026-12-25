from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.utils.text import slugify

from marketplace.models import Category, Product
from present.models import BusinessProfile, BusinessReview, BusinessService


BUSINESSES = [
    {
        "username": "demo_cafe_morgenrot",
        "business_name": "Café Morgenrot",
        "slogan": "Frühstück, Kaffee und hausgemachter Kuchen im Prenzlauer Berg",
        "description": "Kleines Familiencafé mit wechselndem Frühstücksangebot, veganen Optionen und selbst gebackenem Kuchen. Hunde sind willkommen, WLAN ist kostenlos.",
        "category": "Restaurant",
        "tags": "café, frühstück, kaffee, vegan, kuchen",
        "address": "Kastanienallee 12, 10435 Berlin",
        "latitude": 52.537900,
        "longitude": 13.424400,
        "phone": "030 12345601",
        "email": "hallo@cafe-morgenrot.example",
        "service_area": "Berlin Prenzlauer Berg",
        "opening_hours": "Mo: 08:00-18:00 Uhr\nDi: 08:00-18:00 Uhr\nMi: 08:00-18:00 Uhr\nDo: 08:00-18:00 Uhr\nFr: 08:00-18:00 Uhr\nSa: 09:00-19:00 Uhr\nSo: 09:00-17:00 Uhr",
        "services": [
            {"name": "Frühstück für zwei", "description": "Brotkorb, Aufschnitt, Käse, Marmelade und zwei Heißgetränke.", "price": 24.90},
            {"name": "Vegane Kuchenauswahl", "description": "Täglich wechselnd, ohne tierische Zutaten.", "price": 4.50},
        ],
        "reviews": [(5, "Super freundlich und das Frühstück war reichlich."), (4, "Leckerer Kaffee, samstags etwas voll.")],
    },
    {
        "username": "demo_baeckerei_krume",
        "business_name": "Bäckerei Krume & Kruste",
        "slogan": "Handwerksbäckerei mit Sauerteig und täglich frischem Brot",
        "description": "Traditionelle Bäckerei in Kreuzberg. Wir backen täglich Brot, Brötchen und süße Stücke mit regionalen Zutaten.",
        "category": "Bäckerei",
        "tags": "bäckerei, brot, brötchen, sauerteig, frühstück",
        "address": "Bergmannstraße 45, 10961 Berlin",
        "latitude": 52.488900,
        "longitude": 13.392500,
        "phone": "030 12345602",
        "email": "info@krume-kruste.example",
        "service_area": "Berlin Kreuzberg",
        "opening_hours": "Mo: 06:30-18:00 Uhr\nDi: 06:30-18:00 Uhr\nMi: 06:30-18:00 Uhr\nDo: 06:30-18:00 Uhr\nFr: 06:30-18:00 Uhr\nSa: 07:00-14:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Sauerteigbrot", "description": "Langsam geführt, 1 kg.", "price": 6.50},
            {"name": "Frühstücksbox", "description": "Brötchen, Butter, Marmelade und Kaffee.", "price": 6.90},
        ],
        "reviews": [(5, "Bestes Sauerteigbrot im Kiez."), (5, "Sehr nettes Team, immer frisch.")],
    },
    {
        "username": "demo_bella_italia",
        "business_name": "Pizzeria Bella Italia",
        "slogan": "Steinofenpizza und italienische Klassiker in Berlin-Mitte",
        "description": "Familiengeführte Pizzeria mit Steinofen, hausgemachter Pasta und einer Auswahl an italienischen Weinen. Auch zum Mitnehmen.",
        "category": "Restaurant",
        "tags": "pizza, italienisch, pasta, restaurant, mitnehmen",
        "address": "Torstraße 88, 10119 Berlin",
        "latitude": 52.529600,
        "longitude": 13.402100,
        "phone": "030 12345603",
        "email": "ciao@bella-italia.example",
        "service_area": "Berlin Mitte",
        "opening_hours": "Mo: 12:00-22:00 Uhr\nDi: 12:00-22:00 Uhr\nMi: 12:00-22:00 Uhr\nDo: 12:00-22:00 Uhr\nFr: 12:00-23:00 Uhr\nSa: 12:00-23:00 Uhr\nSo: 12:00-21:00 Uhr",
        "services": [
            {"name": "Pizza Margherita", "description": "Tomaten, Mozzarella, Basilikum.", "price": 9.50},
            {"name": "Pasta Carbonara", "description": "Klassisch mit Guanciale und Pecorino.", "price": 13.90},
        ],
        "reviews": [(5, "Knuspriger Boden und sehr guter Service."), (4, "Gute Pizza, abends besser reservieren.")],
    },
    {
        "username": "demo_kopfkino",
        "business_name": "Friseur Salon Kopfkino",
        "slogan": "Schnitt, Farbe und Styling in Charlottenburg",
        "description": "Moderner Friseursalon mit Beratung, natürlichen Farben und Terminen auch am Samstag. Wir arbeiten mit ausgewählten Pflegeprodukten.",
        "category": "Friseur",
        "tags": "friseur, haarschnitt, farbe, styling, termin",
        "address": "Kantstraße 120, 10627 Berlin",
        "latitude": 52.506900,
        "longitude": 13.306800,
        "phone": "030 12345604",
        "email": "termin@kopfkino.example",
        "service_area": "Berlin Charlottenburg",
        "opening_hours": "Mo: geschlossen\nDi: 09:00-19:00 Uhr\nMi: 09:00-19:00 Uhr\nDo: 09:00-20:00 Uhr\nFr: 09:00-20:00 Uhr\nSa: 08:00-15:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Damenhaarschnitt", "description": "Beratung, Waschen, Schnitt und Föhn.", "price": 49.00},
            {"name": "Coloration", "description": "Inklusive Beratung und Pflege.", "price": 79.00},
        ],
        "reviews": [(5, "Endlich ein Salon, der genau versteht, was ich will."), (4, "Gute Beratung, faire Preise.")],
    },
    {
        "username": "demo_meisterwerk",
        "business_name": "Autowerkstatt Meisterwerk",
        "slogan": "KFZ-Werkstatt mit Hol- und Bringservice in Neukölln",
        "description": "Meisterwerkstatt für Inspektion, Reparatur und Reifenservice. Wir betreuen alle gängigen Marken und bieten einen Hol- und Bringservice im Berliner Süden.",
        "category": "Handwerker",
        "tags": "werkstatt, auto, kfz, inspektion, reifen, notdienst",
        "address": "Karl-Marx-Straße 210, 12055 Berlin",
        "latitude": 52.475800,
        "longitude": 13.441200,
        "phone": "030 12345605",
        "email": "service@meisterwerk.example",
        "service_area": "Berlin Neukölln, Tempelhof, Kreuzberg",
        "opening_hours": "Mo: 07:30-17:00 Uhr\nDi: 07:30-17:00 Uhr\nMi: 07:30-17:00 Uhr\nDo: 07:30-17:00 Uhr\nFr: 07:30-16:00 Uhr\nSa: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Inspektion", "description": "Nach Herstellervorgabe inklusive Flüssigkeitscheck.", "price": 149.00},
            {"name": "Reifenwechsel", "description": "Montage und Auswuchten pro Satz.", "price": 45.00},
        ],
        "reviews": [(5, "Schnell, transparent und freundlich."), (5, "Hol- und Bringservice hat super geklappt.")],
    },
    {
        "username": "demo_praxis_weber",
        "business_name": "Praxis Dr. Weber",
        "slogan": "Allgemeinmedizin mit Terminvergabe und Akutsprechstunde",
        "description": "Hausarztpraxis in Schöneberg mit allgemeinmedizinischer Versorgung, Vorsorgeuntersuchungen und Impfberatung. Akutpatienten können vormittags ohne Termin kommen.",
        "category": "Arzt",
        "tags": "arzt, hausarzt, allgemeinmedizin, impfung, vorsorge, termin",
        "address": "Hauptstraße 77, 10827 Berlin",
        "latitude": 52.482100,
        "longitude": 13.355600,
        "phone": "030 12345606",
        "email": "praxis@dr-weber.example",
        "service_area": "Berlin Schöneberg",
        "opening_hours": "Mo: 08:00-12:00 Uhr\nDi: 08:00-12:00 Uhr\nMi: 08:00-12:00 Uhr\nDo: 08:00-12:00 Uhr\nFr: 08:00-12:00 Uhr\nSa: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Vorsorge-Check-up", "description": "Allgemeiner Gesundheitscheck inklusive Blutbild.", "price": None},
            {"name": "Impfberatung", "description": "Beratung und Auffrischungsimpfungen.", "price": None},
        ],
        "reviews": [(5, "Nimmt sich Zeit und erklärt verständlich."), (4, "Gute Praxis, Wartezeit ist okay.")],
    },
    {
        "username": "demo_stadtblick",
        "business_name": "Hotel Stadtblick",
        "slogan": "Zentrales Hotel mit Frühstück und Hafenblick in Hamburg",
        "description": "Modernes Innenstadthotel mit 48 Zimmern, Frühstücksbuffet und kurzen Wegen zur Speicherstadt. Tagungsraum und Fahrradverleih vorhanden.",
        "category": "Hotel",
        "tags": "hotel, übernachten, frühstück, tagung, hamburg",
        "address": "Am Sandtorkai 18, 20457 Hamburg",
        "latitude": 53.543600,
        "longitude": 9.999000,
        "phone": "040 12345607",
        "email": "reservierung@stadtblick.example",
        "service_area": "Hamburg",
        "opening_hours": "Mo: 00:00-24:00 Uhr\nDi: 00:00-24:00 Uhr\nMi: 00:00-24:00 Uhr\nDo: 00:00-24:00 Uhr\nFr: 00:00-24:00 Uhr\nSa: 00:00-24:00 Uhr\nSo: 00:00-24:00 Uhr",
        "services": [
            {"name": "Doppelzimmer", "description": "Inklusive Frühstücksbuffet und WLAN.", "price": 129.00},
            {"name": "Tagungsraum", "description": "Für bis zu 20 Personen, inklusive Technik.", "price": 250.00},
        ],
        "reviews": [(5, "Perfekte Lage und sehr gutes Frühstück."), (4, "Saubere Zimmer, freundliches Personal.")],
    },
    {
        "username": "demo_atempause",
        "business_name": "Yoga Studio Atempause",
        "slogan": "Yoga, Pilates und Rückenkurse in München-Schwabing",
        "description": "Ruhiges Studio mit kleinen Kursgruppen, Vinyasa Yoga, Pilates und Rückenfit. Schnupperstunde jederzeit möglich.",
        "category": "Fitness",
        "tags": "yoga, pilates, fitness, rücken, kurse, münchen",
        "address": "Leopoldstraße 65, 80802 München",
        "latitude": 48.160200,
        "longitude": 11.586300,
        "phone": "089 12345608",
        "email": "hallo@atempause.example",
        "service_area": "München Schwabing",
        "opening_hours": "Mo: 07:00-21:00 Uhr\nDi: 07:00-21:00 Uhr\nMi: 07:00-21:00 Uhr\nDo: 07:00-21:00 Uhr\nFr: 07:00-20:00 Uhr\nSa: 09:00-14:00 Uhr\nSo: 10:00-13:00 Uhr",
        "services": [
            {"name": "Vinyasa Yoga", "description": "60 Minuten, alle Levels.", "price": 18.00},
            {"name": "Rückenfit", "description": "45 Minuten Kräftigung und Mobilität.", "price": 15.00},
        ],
        "reviews": [(5, "Kleine Gruppen und sehr angenehme Atmosphäre."), (5, "Die Rückenkurse sind Gold wert.")],
    },
    {
        "username": "demo_berger_partner",
        "business_name": "Rechtsanwälte Berger & Partner",
        "slogan": "Beratung zu Arbeitsrecht, Mietrecht und Vertragsrecht",
        "description": "Kanzlei mit Schwerpunkt Arbeits- und Mietrecht. Wir beraten Privatpersonen und kleine Unternehmen, bundesweit auch per Video.",
        "category": "Anwalt",
        "tags": "anwalt, arbeitsrecht, mietrecht, vertrag, beratung",
        "address": "Bockenheimer Landstraße 24, 60323 Frankfurt am Main",
        "latitude": 50.115500,
        "longitude": 8.670000,
        "phone": "069 12345609",
        "email": "kanzlei@berger-partner.example",
        "service_area": "Frankfurt, bundesweit per Video",
        "opening_hours": "Mo: 09:00-18:00 Uhr\nDi: 09:00-18:00 Uhr\nMi: 09:00-18:00 Uhr\nDo: 09:00-18:00 Uhr\nFr: 09:00-15:00 Uhr\nSa: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Erstberatung Arbeitsrecht", "description": "45 Minuten, vor Ort oder per Video.", "price": 120.00},
            {"name": "Mietrechtsberatung", "description": "Prüfung von Vertrag und Nebenkosten.", "price": 150.00},
        ],
        "reviews": [(5, "Sehr klare Einschätzung und schnelle Rückmeldung."), (4, "Kompetent und gut erreichbar.")],
    },
    {
        "username": "demo_technord",
        "business_name": "TechNord Software GmbH",
        "slogan": "Webanwendungen, Automatisierung und Cloud für den Mittelstand",
        "description": "Softwareagentur aus Hamburg. Wir entwickeln Webanwendungen, APIs und Automatisierungen und betreuen Cloud-Infrastruktur für kleine und mittlere Unternehmen.",
        "category": "Software",
        "tags": "software, webentwicklung, api, cloud, automatisierung, agentur",
        "address": "Osterstraße 55, 20259 Hamburg",
        "latitude": 53.576400,
        "longitude": 9.963100,
        "phone": "040 12345610",
        "email": "kontakt@technord.example",
        "service_area": "Hamburg, bundesweit remote",
        "opening_hours": "Mo: 09:00-17:00 Uhr\nDi: 09:00-17:00 Uhr\nMi: 09:00-17:00 Uhr\nDo: 09:00-17:00 Uhr\nFr: 09:00-16:00 Uhr\nSa: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Webanwendung", "description": "Individuelle Entwicklung inklusive Konzept.", "price": None},
            {"name": "Cloud-Betreuung", "description": "Monitoring, Backups und Sicherheitsupdates.", "price": None},
        ],
        "reviews": [(5, "Schnelle Umsetzung und gute Kommunikation."), (5, "Hat unsere Prozesse deutlich vereinfacht.")],
    },
    {
        "username": "demo_flora",
        "business_name": "Blumenwerkstatt Flora",
        "slogan": "Blumensträuße, Pflanzen und Lieferung am selben Tag",
        "description": "Blumenladen im Bergmannkiez mit saisonalen Sträußen, Zimmerpflanzen und Lieferung im Berliner Stadtgebiet. Auf Wunsch mit handgeschriebener Karte.",
        "category": "Shop",
        "tags": "blumen, pflanzen, strauß, lieferung, geschenk",
        "address": "Gneisenaustraße 32, 10961 Berlin",
        "latitude": 52.491200,
        "longitude": 13.395800,
        "phone": "030 12345611",
        "email": "blumen@flora.example",
        "service_area": "Berlin",
        "opening_hours": "Mo: 10:00-19:00 Uhr\nDi: 10:00-19:00 Uhr\nMi: 10:00-19:00 Uhr\nDo: 10:00-19:00 Uhr\nFr: 10:00-19:00 Uhr\nSa: 09:00-16:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Saisonstrauß", "description": "Nach Verfügbarkeit, inklusive Grußkarte.", "price": 25.00},
            {"name": "Lieferung am selben Tag", "description": "Innerhalb Berlins bei Bestellung bis 14 Uhr.", "price": 8.00},
        ],
        "reviews": [(5, "Wunderschöner Strauß und pünktliche Lieferung."), (4, "Tolle Auswahl, etwas teuer.")],
    },
    {
        "username": "demo_elektro_schmidt",
        "business_name": "Elektro Schmidt",
        "slogan": "Elektroinstallation, Notdienst und Smart-Home",
        "description": "Elektrofachbetrieb für Installationen, Reparaturen und Smart-Home-Lösungen. Notdienst auch abends und am Wochenende im Berliner Stadtgebiet.",
        "category": "Handwerker",
        "tags": "elektriker, handwerk, notdienst, smart home, installation, 24h",
        "address": "Residenzstraße 44, 13409 Berlin",
        "latitude": 52.568000,
        "longitude": 13.369000,
        "phone": "030 12345612",
        "email": "info@elektro-schmidt.example",
        "service_area": "Berlin und Umgebung",
        "opening_hours": "Mo: 07:00-18:00 Uhr\nDi: 07:00-18:00 Uhr\nMi: 07:00-18:00 Uhr\nDo: 07:00-18:00 Uhr\nFr: 07:00-16:00 Uhr\nSa: 09:00-13:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Elektroinstallation", "description": "Planung und Montage neuer Leitungen.", "price": None},
            {"name": "Notdienst", "description": "Störungssuche und Reparatur, auch abends.", "price": 89.00},
        ],
        "reviews": [(5, "Kam schnell und hat das Problem sofort gefunden."), (5, "Faire Rechnung und saubere Arbeit.")],
    },
    {
        "username": "demo_kapitelweise",
        "business_name": "Buchhandlung Kapitelweise",
        "slogan": "Unabhängige Buchhandlung mit Lesungen und persönlicher Beratung",
        "description": "Kleine Buchhandlung in Kreuzberg mit belletristischer Auswahl, Kinderbüchern, Lesungen und einem wöchentlichen Literaturtreff. Wir bestellen nahezu jedes Buch und beraten gern persönlich.",
        "category": "Buchhandlung",
        "tags": "buchhandlung, bücher, lesung, literatur, beratung, geschenk",
        "address": "Oranienstraße 25, 10999 Berlin",
        "latitude": 52.502500,
        "longitude": 13.421000,
        "phone": "030 12345613",
        "email": "hallo@kapitelweise.example",
        "service_area": "Berlin Kreuzberg",
        "opening_hours": "Mo-Fr: 09:00-19:00 Uhr\nSa: 10:00-16:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Buchempfehlung", "description": "Persönliche Beratung und Bestellung fast aller Titel.", "price": None},
            {"name": "Geschenkverpackung", "description": "Inklusive handgeschriebener Karte.", "price": 3.50},
        ],
        "reviews": [(5, "Immer eine gute Empfehlung und sehr freundlich."), (4, "Tolle Auswahl, kleine Ladenfläche.")],
    },
    {
        "username": "demo_apotheke_markt",
        "business_name": "Apotheke am Markt",
        "slogan": "Beratung, Medikamente und Reiseapotheke im Kiez",
        "description": "Ihre Apotheke am Marktplatz mit persönlicher Beratung, Medikamentenbestellung und Reiseapotheken-Service. Wir liefern im Umkreis von fünf Kilometern.",
        "category": "Apotheke",
        "tags": "apotheke, medikamente, gesundheit, beratung, reiseapotheke, lieferung",
        "address": "Marktstraße 8, 10317 Berlin",
        "latitude": 52.515000,
        "longitude": 13.478000,
        "phone": "030 12345614",
        "email": "team@apotheke-markt.example",
        "service_area": "Berlin Lichtenberg",
        "opening_hours": "Mo-Fr: 08:00-20:00 Uhr\nSa: 09:00-18:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Medikamentenberatung", "description": "Individuelle Beratung zu Wechselwirkungen und Einnahme.", "price": None},
            {"name": "Reiseapotheke", "description": "Zusammengestellt für Ihr Reiseziel.", "price": 29.00},
        ],
        "reviews": [(5, "Sehr gute Beratung und schnelle Bestellung."), (4, "Freundliches Team, gute Erreichbarkeit.")],
    },
    {
        "username": "demo_velofit",
        "business_name": "Fahrradwerkstatt Velofit",
        "slogan": "Reparatur, Inspektion und Reifenservice für alle Räder",
        "description": "Werkstatt für Stadt-, Trekking- und E-Bikes. Wir reparieren, warten und stellen Räder neu ein. Ersatzteile für gängige Marken sind vorrätig.",
        "category": "Handwerker",
        "tags": "fahrrad, werkstatt, reparatur, inspektion, reifen, e-bike",
        "address": "Weserstraße 42, 12045 Berlin",
        "latitude": 52.486000,
        "longitude": 13.431000,
        "phone": "030 12345615",
        "email": "service@velofit.example",
        "service_area": "Berlin Neukölln und Kreuzberg",
        "opening_hours": "Mo-Fr: 10:00-19:00 Uhr\nSa: 10:00-14:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Reifenwechsel", "description": "Inklusive Montage und Kontrolle der Bremsen.", "price": 35.00},
            {"name": "Inspektion", "description": "Bremsen, Schaltung, Kette und Reifen.", "price": 69.00},
        ],
        "reviews": [(5, "Schnelle Reparatur und fairer Preis."), (5, "Mein E-Bike läuft wieder wie neu.")],
    },
    {
        "username": "demo_hafenkueche",
        "business_name": "Hafenküche",
        "slogan": "Fisch, Meeresfrüchte und Hafenblick in Hamburg",
        "description": "Restaurant direkt an der Elbe mit wechselnden Fischgerichten, vegetarischen Optionen und einer großen Terrasse. Reservierung empfohlen.",
        "category": "Restaurant",
        "tags": "restaurant, fisch, meeresfrüchte, hamburg, terrasse, reservierung",
        "address": "Große Elbstraße 27, 22767 Hamburg",
        "latitude": 53.545000,
        "longitude": 9.937000,
        "phone": "040 12345616",
        "email": "reservierung@hafenkueche.example",
        "service_area": "Hamburg Altona",
        "opening_hours": "Mo-So: 12:00-22:00 Uhr",
        "services": [
            {"name": "Fischbrötchen", "description": "Mit Matjes, Remoulade und Zwiebeln.", "price": 8.50},
            {"name": "Tagesgericht", "description": "Wechselnd, mit Beilage und Salat.", "price": 17.90},
        ],
        "reviews": [(5, "Frischer Fisch und ein toller Blick auf den Hafen."), (4, "Sehr schön, abends besser reservieren.")],
    },
    {
        "username": "demo_zeitlos",
        "business_name": "Café Zeitlos",
        "slogan": "Frühstück, Kuchen und guter Kaffee in Köln",
        "description": "Café mit hausgemachten Kuchen, wechselndem Frühstück und ruhigem Innenhof. Vegane und glutenfreie Optionen sind gekennzeichnet.",
        "category": "Restaurant",
        "tags": "café, kaffee, frühstück, kuchen, vegan, köln",
        "address": "Aachener Straße 120, 50931 Köln",
        "latitude": 50.937000,
        "longitude": 6.925000,
        "phone": "0221 12345617",
        "email": "hallo@cafe-zeitlos.example",
        "service_area": "Köln Lindenthal",
        "opening_hours": "Mo-Fr: 08:00-18:00 Uhr\nSa-So: 09:00-17:00 Uhr",
        "services": [
            {"name": "Frühstück für zwei", "description": "Brot, Aufschnitt, Käse, Marmelade und zwei Getränke.", "price": 23.90},
            {"name": "Hausgemachter Kuchen", "description": "Täglich wechselnd, auch vegan.", "price": 4.20},
        ],
        "reviews": [(5, "Der Innenhof ist ein kleiner Geheimtipp."), (4, "Leckerer Kuchen, freundlicher Service.")],
    },
    {
        "username": "demo_bewegungsraum",
        "business_name": "Physiotherapie Bewegungsraum",
        "slogan": "Physiotherapie, manuelle Therapie und Rückentraining",
        "description": "Praxis für Physiotherapie mit Schwerpunkt Rücken, Gelenke und Rehabilitation. Termine nach ärztlicher Verordnung, einzelne Behandlungen auch privat.",
        "category": "Physiotherapie",
        "tags": "physiotherapie, therapie, rücken, rehabilitation, manuelle therapie, stuttgart",
        "address": "Rotebühlstraße 88, 70178 Stuttgart",
        "latitude": 48.774000,
        "longitude": 9.171000,
        "phone": "0711 12345618",
        "email": "termin@bewegungsraum.example",
        "service_area": "Stuttgart Mitte",
        "opening_hours": "Mo-Fr: 07:00-20:00 Uhr\nSa: 09:00-13:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Manuelle Therapie", "description": "45 Minuten, nach ärztlicher Verordnung.", "price": None},
            {"name": "Rückentraining", "description": "Kleingruppe mit maximal vier Personen.", "price": 25.00},
        ],
        "reviews": [(5, "Sehr gezielte Behandlung und gute Erklärungen."), (5, "Nach drei Terminen waren die Schmerzen deutlich besser.")],
    },
    {
        "username": "demo_lichtblick",
        "business_name": "Fotostudio Lichtblick",
        "slogan": "Porträt-, Bewerbungs- und Familienfotos in Leipzig",
        "description": "Fotostudio mit natürlichem Licht für Porträts, Bewerbungsfotos und Familienaufnahmen. Auswahl und Retusche sind im Preis enthalten.",
        "category": "Fotograf",
        "tags": "fotograf, fotostudio, portrait, bewerbung, familie, leipzig",
        "address": "Karl-Liebknecht-Straße 55, 04275 Leipzig",
        "latitude": 51.323000,
        "longitude": 12.374000,
        "phone": "0341 12345619",
        "email": "studio@lichtblick.example",
        "service_area": "Leipzig",
        "opening_hours": "Di-Fr: 10:00-18:00 Uhr\nSa: 10:00-14:00 Uhr\nMo: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Porträtfoto", "description": "30 Minuten Shooting inklusive zwei Retuschen.", "price": 89.00},
            {"name": "Bewerbungsfoto", "description": "Professionelles Licht und Auswahl vor Ort.", "price": 59.00},
        ],
        "reviews": [(5, "Entspannte Atmosphäre und sehr natürliche Fotos."), (4, "Gute Beratung, Termin pünktlich.")],
    },
    {
        "username": "demo_elbblick",
        "business_name": "Hotel Elbblick",
        "slogan": "Zentral übernachten mit Elbblick in Dresden",
        "description": "Hotel an der Elbe mit modernen Zimmern, Frühstücksbuffet und kurzen Wegen zur Altstadt. Rezeption rund um die Uhr besetzt.",
        "category": "Hotel",
        "tags": "hotel, übernachtung, zimmer, frühstück, dresden, elbe",
        "address": "Terrassenufer 12, 01067 Dresden",
        "latitude": 51.054000,
        "longitude": 13.741000,
        "phone": "0351 12345620",
        "email": "reservierung@elbblick.example",
        "service_area": "Dresden",
        "opening_hours": "Mo-So: 00:00-24:00 Uhr",
        "services": [
            {"name": "Doppelzimmer", "description": "Inklusive Frühstück und WLAN.", "price": 119.00},
            {"name": "Frühstücksbuffet", "description": "Regionale Produkte, auch vegan.", "price": 16.00},
        ],
        "reviews": [(5, "Perfekte Lage und sehr ruhige Zimmer."), (4, "Freundliche Rezeption, Frühstück gut.")],
    },
    {
        "username": "demo_nordlicht",
        "business_name": "Werbeagentur Nordlicht",
        "slogan": "Branding, Social Media und Kampagnen für den Mittelstand",
        "description": "Agentur für Markenentwicklung, Social Media und digitale Kampagnen. Wir arbeiten mit kleinen und mittleren Unternehmen an klaren Markenauftritten.",
        "category": "Marketing",
        "tags": "marketing, werbung, branding, social media, agentur, hamburg",
        "address": "Schanzenstraße 36, 20357 Hamburg",
        "latitude": 53.562000,
        "longitude": 9.964000,
        "phone": "040 12345621",
        "email": "kontakt@nordlicht.example",
        "service_area": "Hamburg, bundesweit remote",
        "opening_hours": "Mo-Fr: 09:00-18:00 Uhr\nSa: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Branding", "description": "Markenpositionierung, Logo und Leitfaden.", "price": None},
            {"name": "Social Media", "description": "Redaktionsplan und monatliche Betreuung.", "price": 890.00},
        ],
        "reviews": [(5, "Hat unserem Auftritt ein klares Profil gegeben."), (5, "Schnelle Kommunikation und gute Ideen.")],
    },
    {
        "username": "demo_klar_partner",
        "business_name": "Steuerberatung Klar & Partner",
        "slogan": "Steuern, Buchhaltung und Finanzen für Selbstständige",
        "description": "Kanzlei für Steuererklärungen, laufende Buchhaltung und Finanzplanung. Wir betreuen Selbstständige, Freiberufler und kleine Unternehmen.",
        "category": "Berater",
        "tags": "steuerberater, steuern, buchhaltung, finanzen, beratung, münchen",
        "address": "Lindwurmstraße 45, 80337 München",
        "latitude": 48.128000,
        "longitude": 11.554000,
        "phone": "089 12345622",
        "email": "kanzlei@klar-partner.example",
        "service_area": "München, bundesweit remote",
        "opening_hours": "Mo-Do: 09:00-17:00 Uhr\nFr: 09:00-14:00 Uhr\nSa: geschlossen\nSo: geschlossen",
        "services": [
            {"name": "Steuererklärung", "description": "Einkommensteuer inklusive Belege und Elster.", "price": 149.00},
            {"name": "Buchhaltung", "description": "Monatliche Buchhaltung und Auswertung.", "price": None},
        ],
        "reviews": [(5, "Sehr strukturiert und immer erreichbar."), (4, "Gute Beratung, faire Preise.")],
    },
    {
        "username": "demo_bistro_olive",
        "business_name": "Bistro Olive",
        "slogan": "Mezze, Mittagstisch und Wein in Dresden-Neustadt",
        "description": "Kleines Bistro mit mediterranen Mezze, wechselndem Mittagstisch und einer Auswahl an Naturweinen. Auch vegetarisch und vegan.",
        "category": "Restaurant",
        "tags": "restaurant, bistro, mezze, mittagstisch, vegan, dresden",
        "address": "Louisenstraße 30, 01099 Dresden",
        "latitude": 51.063000,
        "longitude": 13.752000,
        "phone": "0351 12345623",
        "email": "hallo@bistro-olive.example",
        "service_area": "Dresden Neustadt",
        "opening_hours": "Mo-Sa: 11:00-23:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Mezze-Platte", "description": "Hummus, Falafel, Salate und Fladenbrot.", "price": 15.90},
            {"name": "Mittagstisch", "description": "Wechselnd, inklusive Getränk.", "price": 10.90},
        ],
        "reviews": [(5, "Die Mezze-Platte ist großartig und reichlich."), (4, "Gemütlich, abends etwas laut.")],
    },
    {
        "username": "demo_autohaus_nordstern",
        "business_name": "Autohaus Nordstern",
        "slogan": "Inspektion, Reifenservice und Fahrzeugberatung in Hamburg",
        "description": "Autohaus mit Werkstatt, Reifenservice und Beratung zu Neu- und Gebrauchtwagen. Hol- und Bringservice im Hamburger Osten.",
        "category": "Handwerker",
        "tags": "autohaus, werkstatt, inspektion, reifen, kfz, hamburg",
        "address": "Billstraße 90, 20539 Hamburg",
        "latitude": 53.535000,
        "longitude": 10.040000,
        "phone": "040 12345624",
        "email": "service@nordstern.example",
        "service_area": "Hamburg und Umgebung",
        "opening_hours": "Mo-Fr: 08:00-18:00 Uhr\nSa: 09:00-13:00 Uhr\nSo: geschlossen",
        "services": [
            {"name": "Inspektion", "description": "Nach Herstellervorgabe inklusive Check.", "price": 159.00},
            {"name": "Reifenservice", "description": "Wechsel, Einlagerung und Auswuchten.", "price": 49.00},
        ],
        "reviews": [(5, "Schnelle Terminvergabe und transparente Preise."), (4, "Gute Werkstatt, Holservice hat geklappt.")],
    },
]


PRODUCTS = [
    {"seller": "demo_baeckerei_krume", "category": "Lebensmittel", "name": "Sauerteigbrot", "description": "Langsam geführtes Sauerteigbrot, 1 kg.", "price": 6.50},
    {"seller": "demo_cafe_morgenrot", "category": "Lebensmittel", "name": "Kaffeebohnen Morgenrot", "description": "Frisch geröstete Bohnen, 500 g.", "price": 12.90},
    {"seller": "demo_bella_italia", "category": "Lebensmittel", "name": "Pizza Margherita", "description": "Steinofenpizza zum Mitnehmen.", "price": 9.50},
    {"seller": "demo_flora", "category": "Haus & Garten", "name": "Saisonstrauß", "description": "Handgebundener Strauß mit Grußkarte.", "price": 25.00},
    {"seller": "demo_atempause", "category": "Sport", "name": "Yoga 10er-Karte", "description": "Zehn Einheiten Vinyasa Yoga, flexibel einlösbar.", "price": 150.00},
    {"seller": "demo_velofit", "category": "Sport", "name": "Fahrrad-Inspektion", "description": "Bremsen, Schaltung, Kette und Reifen.", "price": 69.00},
    {"seller": "demo_lichtblick", "category": "Dienstleistungen", "name": "Porträt-Shooting", "description": "30 Minuten inklusive zwei Retuschen.", "price": 89.00},
    {"seller": "demo_kapitelweise", "category": "Bücher", "name": "Krimi-Paket", "description": "Drei ausgewählte Krimis für das Wochenende.", "price": 24.00},
]


class Command(BaseCommand):
    help = "Legt Demo-Business-Profile mit Standorten, Öffnungszeiten und Bewertungen an."

    def handle(self, *args, **options):
        reviewers = []
        for index in range(1, 4):
            user, created = User.objects.get_or_create(
                username=f"demo_reviewer_{index}",
                defaults={"email": f"reviewer{index}@example.com"},
            )
            if created:
                user.set_unusable_password()
                user.save()
            reviewers.append(user)

        created_count = 0
        for raw in BUSINESSES:
            data = dict(raw)
            username = data.pop("username")
            services = data.pop("services", [])
            reviews = data.pop("reviews", [])
            user, user_created = User.objects.get_or_create(
                username=username,
                defaults={"email": data.get("email", "")},
            )
            if user_created:
                user.set_unusable_password()
                user.save()

            profile, profile_created = BusinessProfile.objects.get_or_create(
                user=user,
                defaults={**data, "is_published": True},
            )
            if profile_created:
                created_count += 1

            for service in services:
                BusinessService.objects.get_or_create(
                    profile=profile,
                    name=service["name"],
                    defaults={
                        "description": service.get("description", ""),
                        "price": service.get("price"),
                    },
                )

            if not profile.reviews.exists():
                for index, (rating, comment) in enumerate(reviews):
                    BusinessReview.objects.create(
                        profile=profile,
                        author=reviewers[index % len(reviewers)],
                        rating=rating,
                        comment=comment,
                    )

        product_count = 0
        for raw in PRODUCTS:
            seller = User.objects.filter(username=raw["seller"]).first()
            if not seller:
                continue
            category, _ = Category.objects.get_or_create(
                name=raw["category"],
                defaults={"slug": slugify(raw["category"])},
            )
            _, created = Product.objects.update_or_create(
                seller=seller,
                name=raw["name"],
                defaults={
                    "category": category,
                    "description": raw["description"],
                    "price": raw["price"],
                    "is_active": True,
                },
            )
            if created:
                product_count += 1

        self.stdout.write(self.style.SUCCESS(
            f"{created_count} neue Business-Profile angelegt "
            f"({BusinessProfile.objects.filter(is_published=True).count()} veröffentlicht, "
            f"{product_count} neue Produkte)."
        ))
