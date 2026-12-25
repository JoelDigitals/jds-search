import re

from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from .models import Note

COLORS = ["#ffffff", "#ffe58a", "#b9efc6", "#bfe3fb", "#e2cdf5", "#ffd6a5", "#ffc9c5"]


@login_required
def notes_home(request):
    archived = request.GET.get("archive") == "1"
    query = request.GET.get("q", "").strip()
    notes = Note.objects.filter(user=request.user, is_archived=archived)
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    return render(request, "notes/notes.html", {
        "notes": notes, "archived": archived, "query": query, "colors": COLORS,
    })


@login_required
@require_POST
def note_create(request):
    title, content = request.POST.get("title", "").strip()[:300], request.POST.get("content", "").strip()
    if title or content:
        Note.objects.create(user=request.user, title=title, content=content)
    return redirect("notes_home")


@login_required
@require_POST
def note_update(request, pk):
    note = get_object_or_404(Note, pk=pk, user=request.user)
    if "title" in request.POST:
        note.title = request.POST["title"][:300]
    if "content" in request.POST:
        note.content = request.POST["content"]
    if re.fullmatch(r"#[0-9a-fA-F]{6}", request.POST.get("color", "")):
        note.color = request.POST["color"]
    note.save()
    return JsonResponse({"ok": True})


@login_required
@require_POST
def note_delete(request, pk):
    get_object_or_404(Note, pk=pk, user=request.user).delete()
    return redirect(request.POST.get("next") == "archive" and "/notes/?archive=1" or "notes_home")


@login_required
@require_POST
def note_pin(request, pk):
    note = get_object_or_404(Note, pk=pk, user=request.user)
    note.is_pinned = not note.is_pinned
    note.save()
    return redirect("notes_home")


@login_required
@require_POST
def note_archive(request, pk):
    note = get_object_or_404(Note, pk=pk, user=request.user)
    note.is_archived = not note.is_archived
    note.save()
    return redirect("notes_home")
