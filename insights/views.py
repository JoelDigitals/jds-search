from django.shortcuts import render
from django.db.models import Count
from search.models import SearchIndex, SearchQuery
from mail_app.models import Email
from planner.models import Event
from marketplace.models import Product
from jdai.models import ChatSession
from datetime import timedelta
from django.utils import timezone


def insights_home(request):
    today = timezone.localdate()
    days = ["Mo", "Di", "Mi", "Do", "Fr", "Sa", "So"]
    stats = {
        "pages": SearchIndex.objects.count(),
        "categories": SearchIndex.objects.values("category").annotate(n=Count("id")).order_by("-n")[:10],
        "mails": Email.objects.count(),
        "events": Event.objects.count(),
        "products": Product.objects.count(),
        "chats": ChatSession.objects.count(),
        "searches_today": SearchQuery.objects.filter(searched_at__date=today).count(),
        "searches_total": SearchQuery.objects.count(),
    }

    labels = []
    counts = []
    for i in range(6, -1, -1):
        d = today - timedelta(days=i)
        labels.append(f"{days[d.weekday()]} {d.day}.")
        counts.append(SearchQuery.objects.filter(searched_at__date=d).count())

    return render(request, "insights/insights.html", {
        "stats": stats,
        "chart": [
            {"label": label, "count": count, "height": round(count / max(max(counts), 1) * 100)}
            for label, count in zip(labels, counts)
        ],
    })
