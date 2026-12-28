from django.http import Http404
from django.shortcuts import render
from django.db.models import Q, Count
from django.utils import timezone
from datetime import timedelta
from search.models import SearchIndex, SearchQuery
from core import oauth
from core.seo import site_url
from core.utils import int_param
from . import docs
from .decorators import api_auth, json_response


def api_docs(request):
    """Start page of the developer portal, also shows the hits of its search."""
    query = request.GET.get("q", "").strip()[:100]
    first = docs.reference("suche", site_url(request))[0]
    return render(request, "api/home.html", {
        "menu": docs.menu(), "query": query, "hits": docs.find(query) if query else [], "first": first,
    })


def docs_page(request, slug):
    if slug not in docs.PAGES:
        raise Http404
    _group, name, _icon, text, _words = docs.PAGES[slug]
    before, after = docs.neighbours(slug)
    context = {
        "menu": docs.menu(), "here": slug, "name": name, "text": text, "limit": docs.RATE_LIMIT_TEXT,
        "before": before, "after": after, "oauth": oauth.endpoints(request),
    }
    if slug in docs.ENDPOINTS:
        return render(request, "api/reference.html", {**context, "endpoints": docs.reference(slug, site_url(request))})
    if slug == "rechte":
        context["rights"] = docs.by_right()
    if slug == "erste-schritte":
        context["first"] = docs.reference("profil", site_url(request))[0]
    return render(request, f"api/guides/{slug}.html", context)


@api_auth(require_key=False)
def search_api(request):
    query = request.GET.get("q", "")
    page = int_param(request.GET.get("page"), 1, 1, 10000)
    limit = min(int_param(request.GET.get("limit"), 10, 1), 50)
    offset = (page - 1) * limit

    results = []
    total = 0
    if query:
        qs = SearchIndex.objects.filter(
            Q(title__icontains=query) | Q(description__icontains=query) | Q(content__icontains=query)
        )
        total = qs.count()
        results = list(qs[offset:offset + limit].values("id", "url", "title", "description", "category", "indexed_at"))

    SearchQuery.objects.create(
        query=query,
        results_count=total,
    )

    return json_response({
        "query": query,
        "page": page,
        "total": total,
        "results": results,
    })


@api_auth(require_key=False)
def search_stats_api(request):
    stats = {
        "total_indexed": SearchIndex.objects.count(),
        "today_indexed": SearchIndex.objects.filter(indexed_at__gte=timezone.now() - timedelta(days=1)).count(),
        "categories": list(
            SearchIndex.objects.values("category").annotate(count=Count("id")).order_by("-count")[:20]
        ),
        "searches_total": SearchQuery.objects.count(),
    }
    return json_response(stats)


@api_auth(require_key=True)
def user_profile_api(request):
    from mail_app.delivery import address_for
    user = request.api_key.user
    return json_response({
        "username": user.username,
        "email": address_for(user),
        "date_joined": user.date_joined.isoformat(),
        "api_keys": list(user.api_keys.filter(is_active=True).values("name", "prefix", "rights", "request_count", "last_used")),
    })
