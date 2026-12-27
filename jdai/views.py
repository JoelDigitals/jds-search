import hashlib
import json
import logging

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import JsonResponse, StreamingHttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_POST

from core.utils import MAX_ID, int_param
from . import llm, prompts
from .models import ChatMessage, ChatSession

logger = logging.getLogger(__name__)

MAX_MESSAGE = 6000


def _line(**data):
    return json.dumps(data, ensure_ascii=False) + "\n"


def _error(message, status=400):
    return JsonResponse({"error": message}, status=status, json_dumps_params={"ensure_ascii": False})


def _stream(generator):
    response = StreamingHttpResponse(generator, content_type="application/x-ndjson; charset=utf-8")
    response["Cache-Control"] = "no-store"
    response["X-Accel-Buffering"] = "no"
    return response


def _rate_limited(request, task=""):
    if request.user.is_authenticated:
        who, limit = f"u{request.user.pk}", settings.AI_RATE_LIMIT_USER
    else:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        address = forwarded.split(",")[0].strip() or request.META.get("REMOTE_ADDR", "")
        who, limit = hashlib.sha256(address.encode()).hexdigest()[:24], settings.AI_RATE_LIMIT_ANON
    key = f"jdai:rate:{who}"
    if task == "search":
        # Every search asks for an answer, so it must not use up the limit of the chat.
        key, limit = f"{key}:search", limit * 3
    if cache.add(key, 1, 3600):
        return False
    try:
        return cache.incr(key) > limit
    except ValueError:
        return False


def _answer(messages, sources=(), on_finish=None, **options):
    """NDJSON lines: sources, then t (text pieces), then done or error."""
    parts = []
    finished = False
    try:
        if sources:
            yield _line(sources=sources)
        for piece in llm.stream_chat(messages, **options):
            parts.append(piece)
            yield _line(t=piece)
        finished = True
    except llm.AIError as exc:
        yield _line(error=str(exc), unavailable=isinstance(exc, llm.AIUnavailable))
    except Exception:
        logger.exception("JDAI answer failed")
        yield _line(error="Unerwarteter Fehler bei der KI-Antwort.")
    finally:
        # Also runs when the user presses stop, so partial answers are kept.
        if on_finish and parts:
            on_finish("".join(parts), finished)
    if finished:
        yield _line(done=True)


def chat_home(request):
    sessions, active, history = [], None, []
    if request.user.is_authenticated:
        sessions = ChatSession.objects.filter(user=request.user)
        session_id = int_param(request.GET.get("session_id"), 0, 1, MAX_ID)
        if session_id:
            active = sessions.filter(pk=session_id).first()
        if active:
            history = list(active.messages.values("role", "content"))

    return render(request, "jdai/chat.html", {
        "sessions": sessions,
        "active_session": active,
        "history": history,
        "prefill": request.GET.get("q", "")[:MAX_MESSAGE],
        "examples": [
            "Welche Restaurants gibt es in Berlin?",
            "Schreib mir eine kurze Absage für einen Termin",
            "Erkläre mir Python-Listen mit einem Beispiel",
            "Was kann ich mit JDS alles machen?",
        ],
    })


def status_view(request):
    state = llm.status()
    data = {"ok": state["ok"], "model": state["model"], "provider": state["provider"]}
    if request.user.is_staff:
        data["reason"] = state["reason"]
    return JsonResponse(data)


@login_required
def new_chat(request):
    return redirect("jdai_home")


def _client_history(raw):
    """Anonymous chats are not stored; the browser sends the previous turns along."""
    try:
        items = json.loads(raw or "[]")
    except ValueError:
        return []
    if not isinstance(items, list):
        return []
    return [
        {"role": item["role"], "content": str(item.get("content", ""))}
        for item in items[-10:]
        if isinstance(item, dict) and item.get("role") in ("user", "assistant") and item.get("content")
    ]


@require_POST
def chat_send(request):
    message = request.POST.get("message", "").strip()
    if not message:
        return _error("Bitte gib eine Nachricht ein.")
    if len(message) > MAX_MESSAGE:
        return _error(f"Die Nachricht ist zu lang (maximal {MAX_MESSAGE} Zeichen).")
    if _rate_limited(request):
        return _error("Zu viele Anfragen. Bitte versuche es später noch einmal.", 429)

    session = None
    if request.user.is_authenticated:
        session_id = int_param(request.POST.get("session_id"), 0, 1, MAX_ID)
        if session_id:
            session = get_object_or_404(ChatSession, pk=session_id, user=request.user)
        else:
            title = " ".join(message.split())
            session = ChatSession.objects.create(
                user=request.user, title=title[:57] + "..." if len(title) > 60 else title
            )
        ChatMessage.objects.create(session=session, role="user", content=message)
        latest = session.messages.order_by("-created_at", "-pk").values("role", "content")[:12]
        history = list(latest)[::-1]
    else:
        history = _client_history(request.POST.get("history")) + [{"role": "user", "content": message}]

    hits = prompts.find_sources(message)

    def save(text, finished):
        # The chat may have been deleted while the answer was still running.
        if session and ChatSession.objects.filter(pk=session.pk).exists():
            ChatMessage.objects.create(session=session, role="assistant", content=text)
            session.save(update_fields=["updated_at"])

    def generate():
        if session:
            yield _line(session={"id": session.pk, "title": session.title})
        yield from _answer(
            prompts.chat_messages(history, hits), prompts.public_sources(hits), on_finish=save
        )

    return _stream(generate())


@login_required
@require_POST
def delete_chat(request, session_id):
    get_object_or_404(ChatSession, pk=session_id, user=request.user).delete()
    return redirect("jdai_home")


def _search_answer(query, context, about=""):
    """about: the search a follow-up question belongs to; its hits are used again."""
    from search import engine

    key = "jdai:search:" + hashlib.sha256(query.lower().encode()).hexdigest()
    cached = cache.get(key)
    if cached:
        return iter([_line(sources=cached["sources"]), _line(t=cached["text"]), _line(done=True)])

    found = prompts.unpack_search(about or query, context)
    if found is None:
        hits = sorted(engine.collect_hits(query), key=lambda hit: hit["score"], reverse=True)[:8]
        found = {"text": prompts.describe_hits(hits), "sources": prompts.public_sources(hits)}
    sources = found["sources"]

    def remember(text, finished):
        if finished and not about:  # hits of another search must not end up in the stored answer
            cache.set(key, {"text": text, "sources": sources}, 1800)

    return _answer(
        prompts.search_messages(query, found["text"]), sources, on_finish=remember, temperature=0.2, max_tokens=500
    )


@require_POST
def assist(request, task):
    """One-off AI helpers used by the other JDS apps."""
    text = request.POST.get("text", "").strip()
    if not text:
        return _error("Bitte gib zuerst einen Text ein.")
    if len(text) > MAX_MESSAGE:
        return _error(f"Der Text ist zu lang (maximal {MAX_MESSAGE} Zeichen).")
    if task in ("mail", "note", "product") and not request.user.is_authenticated:
        return _error("Bitte melde dich an.", 401)
    if task not in ("mail", "note", "product", "translate", "search"):
        return _error("Unbekannte Aufgabe.", 404)

    source, target = request.POST.get("source", "auto"), request.POST.get("target", "en")
    if task == "translate" and target not in prompts.LANGUAGES:
        return _error("Diese Sprache wird nicht unterstützt.")
    if _rate_limited(request, task):
        return _error("Zu viele Anfragen. Bitte versuche es später noch einmal.", 429)

    if task == "search":
        return _stream(_search_answer(
            text[:300], request.POST.get("context", ""), request.POST.get("about", "")[:300]))
    if task == "translate":
        return _stream(_answer(
            prompts.translate_messages(text, source, target), temperature=0.2, max_tokens=2500
        ))
    if task == "mail":
        name = request.user.get_full_name() or request.user.username
        return _stream(_answer(prompts.mail_messages(text, name)))
    if task == "note":
        return _stream(_answer(prompts.note_messages(text), temperature=0.2, max_tokens=2500))
    return _stream(_answer(prompts.product_messages(text), max_tokens=400))
