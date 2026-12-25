import math

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Avg, Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse

from core.seo import DEMO_PREFIX, breadcrumbs, business_schema
from core.utils import decimal_param
from .models import DAY_LABELS, DAY_SHORT, BusinessProfile, BusinessReview, BusinessService

FIELD_LABELS = {
    "business_name": "Name", "slogan": "Slogan", "website": "Website", "phone": "Telefon", "email": "E-Mail",
    "logo_url": "Logo", "inquiry_url": "Anfrage-Link", "tags": "Tags", "service_area": "Einzugsgebiet",
}


def _distance_km(lat1, lon1, lat2, lon2):
    radius = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return radius * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def present_home(request):
    query = request.GET.get("q", "").strip()
    active_cat = request.GET.get("cat", "").strip()
    sort = request.GET.get("sort", "rating")
    if sort not in ("rating", "newest", "name"):
        sort = "rating"
    open_only = request.GET.get("open") == "1"

    profiles_qs = (
        BusinessProfile.objects.filter(is_published=True)
        .select_related("user")
        .annotate(
            avg_rating=Avg("reviews__rating"),
            review_total=Count("reviews", distinct=True),
            service_count=Count("services", distinct=True),
        )
    )
    if query:
        profiles_qs = profiles_qs.filter(
            Q(business_name__icontains=query)
            | Q(slogan__icontains=query)
            | Q(description__icontains=query)
            | Q(category__icontains=query)
            | Q(tags__icontains=query)
            | Q(address__icontains=query)
            | Q(services__name__icontains=query)
        ).distinct()
    if active_cat:
        profiles_qs = profiles_qs.filter(category=active_cat)

    if sort == "newest":
        profiles_qs = profiles_qs.order_by("-created_at")
    elif sort == "name":
        profiles_qs = profiles_qs.order_by("business_name")
    else:
        profiles_qs = profiles_qs.order_by("-avg_rating", "-review_total", "business_name")

    profiles = list(profiles_qs[:120])
    for profile in profiles:
        profile.open_now = profile.is_open_now()
        profile.today_hours = profile.today_hours()
        profile.tag_list = (
            [tag.strip() for tag in profile.tags.replace(",", " ").split() if tag.strip()]
            if profile.tags
            else []
        )
    if open_only:
        profiles = [profile for profile in profiles if profile.open_now]
    profiles = profiles[:60]

    category_rows = (
        BusinessProfile.objects.filter(is_published=True)
        .exclude(category="")
        .values("category")
        .annotate(n=Count("id"))
        .order_by("-n")[:14]
    )
    categories = [
        {"name": row["category"], "count": row["n"], "active": row["category"] == active_cat}
        for row in category_rows
    ]

    return render(request, "present/present_home.html", {
        "profiles": profiles,
        "categories": categories,
        "query": query,
        "active_cat": active_cat,
        "sort": sort,
        "open_only": open_only,
    })


CATEGORIES = [
    "Restaurant", "Café", "Bäckerei", "Arzt", "Apotheke", "Handwerker",
    "Anwalt", "Friseur", "Fitness", "Physiotherapie", "Hotel", "Shop",
    "Buchhandlung", "Fotograf", "Berater", "Agentur", "Software",
    "Marketing", "Reisebüro", "Sonstiges",
]


def _parse_services(text):
    """One service per line: name | price | description (price and description are optional)."""
    services = []
    for line in text.splitlines()[:60]:
        name, *rest = [part.strip() for part in line.split("|", 2)]
        if not name:
            continue
        price = decimal_param(rest[0].replace("€", "")) if rest else None
        if price is not None and not 0 <= price < 100000000:
            price = None
        services.append((name[:300], price, rest[1] if len(rest) > 1 else ""))
    return services


@login_required
def my_profile(request):
    profile = BusinessProfile.objects.filter(user=request.user).first() or BusinessProfile(
        user=request.user, is_published=True
    )
    errors = []
    services_text = "\n".join(
        " | ".join([s.name, f"{s.price:.2f}".replace(".", ",") if s.price is not None else "", s.description])
        .rstrip(" |")
        for s in (profile.services.all() if profile.pk else [])
    )

    if request.method == "POST":
        for field in (
            "business_name", "slogan", "description", "logo_url", "website", "phone", "email", "address",
            "service_area", "special_hours", "category", "inquiry_url", "tags",
        ):
            setattr(profile, field, request.POST.get(field, "").strip())
        profile.is_published = request.POST.get("is_published") == "on"

        for field in ("latitude", "longitude"):
            value = decimal_param(request.POST.get(field))
            limit = 90 if field == "latitude" else 180
            setattr(profile, field, float(value) if value is not None and abs(value) <= limit else None)

        lines = []
        for index, short in enumerate(DAY_SHORT):
            value = " ".join(request.POST.get(f"hours_{index}", "").split())
            if value:
                lines.append(f"{short}: {value}")
        profile.opening_hours = "\n".join(lines)
        services_text = request.POST.get("services", "")

        try:
            profile.full_clean(exclude=["user"])
        except ValidationError as exc:
            for field, texts in exc.message_dict.items():
                errors.append(f"{FIELD_LABELS.get(field, field)}: {' '.join(texts)}")
        else:
            with transaction.atomic():
                profile.save()
                wanted = _parse_services(services_text)
                images = {s.name: s.image_url for s in profile.services.all()}
                profile.services.all().delete()
                for name, price, description in wanted:
                    BusinessService.objects.create(
                        profile=profile, name=name, price=price, description=description,
                        image_url=images.get(name, ""),
                    )
            messages.success(request, "Profil gespeichert.")
            return redirect("present_profile", username=request.user.username)

    hours = [
        {"index": index, "label": DAY_LABELS[index], "value": profile._day_hours(index) or ""}
        for index in range(7)
    ]
    return render(request, "present/my_profile.html", {
        "profile": profile, "categories": CATEGORIES, "hours": hours,
        "services_text": services_text, "errors": errors,
    })


def profile_view(request, username):
    profile = get_object_or_404(BusinessProfile, user__username=username)
    is_owner = request.user == profile.user
    if not profile.is_published and not is_owner:
        raise Http404
    services = list(profile.services.all())
    reviews = list(profile.reviews.select_related("author").all())

    if request.method == "POST" and request.user.is_authenticated:
        try:
            rating = int(request.POST.get("rating", 0))
        except (TypeError, ValueError):
            rating = 0
        comment = request.POST.get("comment", "").strip()
        if is_owner:
            messages.error(request, "Du kannst dein eigenes Unternehmen nicht bewerten.")
        elif not 1 <= rating <= 5:
            messages.error(request, "Bitte wähle eine Bewertung von 1 bis 5 Sternen.")
        else:
            # One review per person: a second one replaces the first.
            own = BusinessReview.objects.filter(profile=profile, author=request.user).first()
            review = own or BusinessReview(profile=profile, author=request.user)
            review.rating, review.comment = rating, comment
            review.save()
            messages.success(request, "Danke für deine Bewertung!")
        return redirect("present_profile", username=username)

    tag_list = (
        [tag.strip() for tag in profile.tags.replace(",", " ").split() if tag.strip()]
        if profile.tags
        else []
    )

    rating_avg = round(sum(review.rating for review in reviews) / len(reviews), 1) if reviews else 0
    rating_breakdown = []
    for star in range(5, 0, -1):
        count = sum(1 for review in reviews if review.rating == star)
        pct = round(count * 100 / len(reviews)) if reviews else 0
        rating_breakdown.append({"star": star, "count": count, "pct": pct})

    similar = []
    if profile.category:
        similar_qs = (
            BusinessProfile.objects.filter(is_published=True, category=profile.category)
            .exclude(pk=profile.pk)
            .select_related("user")
            .annotate(
                avg_rating=Avg("reviews__rating"),
                review_total=Count("reviews", distinct=True),
                service_count=Count("services", distinct=True),
            )[:40]
        )
        for other in similar_qs:
            distance = None
            if (
                profile.latitude is not None
                and profile.longitude is not None
                and other.latitude is not None
                and other.longitude is not None
            ):
                distance = _distance_km(
                    profile.latitude, profile.longitude, other.latitude, other.longitude
                )
            other.distance_km = distance
            other.distance_text = f"{distance:.1f} km".replace(".", ",") if distance is not None else ""
            other.open_now = other.is_open_now()
            other.today_hours = other.today_hours()
            other.profile_url = reverse("present_profile", args=[other.user.username])
            other.rating_avg = round(other.avg_rating, 1) if other.avg_rating else 0
            similar.append(other)

    similar.sort(
        key=lambda item: (
            item.distance_km is None,
            item.distance_km if item.distance_km is not None else 0,
            -(item.rating_avg or 0),
        )
    )
    similar = similar[:4]

    map_lat = f"{profile.latitude:.6f}" if profile.latitude is not None else ""
    map_lng = f"{profile.longitude:.6f}" if profile.longitude is not None else ""

    return render(
        request,
        "present/profile_detail.html",
        {
            "profile": profile,
            "is_owner": is_owner,
            "schema": "" if username.startswith(DEMO_PREFIX) else (
                business_schema(request, profile, reviews)
                + breadcrumbs(request, ("Unternehmen", reverse("present_home")), (profile.business_name, request.path))
            ),
            "services": services,
            "reviews": reviews,
            "tag_list": tag_list,
            "rating_avg": rating_avg,
            "review_total": len(reviews),
            "rating_breakdown": rating_breakdown,
            "open_now": profile.is_open_now(),
            "today_hours": profile.today_hours(),
            "weekly_hours": profile.weekly_hours(),
            "service_count": len(services),
            "similar": similar,
            "created_year": profile.created_at.year,
            "map_lat": map_lat,
            "map_lng": map_lng,
        },
    )
