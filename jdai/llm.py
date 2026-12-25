"""Client for open-source models behind an OpenAI-compatible API (Ollama, vLLM, Groq, ...)."""
import json
import logging
from urllib.parse import urlparse

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

STATUS_KEY = "jdai:status"
PAUSE_KEY = "jdai:pause:"


class AIError(Exception):
    """Message is safe to show to users."""


class AIUnavailable(AIError):
    """No model is reachable or installed."""


def _names(text):
    return [name.strip() for name in text.split(",") if name.strip()]


def providers():
    """Configured model servers in the order in which they are tried."""
    chain = []
    if not settings.AI_ENABLED:
        return chain
    if settings.GROQ_API_KEY:
        # Groq counts its free limits per model, so further models are real reserves.
        chain += [{
            "id": f"groq:{model}", "name": "Groq", "url": settings.GROQ_BASE_URL, "key": settings.GROQ_API_KEY,
            "model": model, "options": {"reasoning_effort": "low"}, "probe": False,
        } for model in _names(settings.GROQ_MODELS)]
    if settings.OPENROUTER_API_KEY:
        # Only free variants: a paid model in the list would cost money.
        models = [m for m in _names(settings.OPENROUTER_MODELS) if m.endswith(":free") or m == "openrouter/free"]
        if models:
            chain.append({
                "id": "openrouter", "name": "OpenRouter", "url": settings.OPENROUTER_BASE_URL,
                "key": settings.OPENROUTER_API_KEY, "model": models[0],
                "options": {"models": models[:3]}, "probe": False,
            })
    local = urlparse(settings.AI_BASE_URL).hostname in ("localhost", "127.0.0.1", "::1")
    own = {
        "id": "own", "name": "eigener Server" if local else urlparse(settings.AI_BASE_URL).hostname,
        "url": settings.AI_BASE_URL, "key": settings.AI_API_KEY, "model": settings.AI_MODEL,
        "options": {"reasoning_effort": settings.AI_REASONING_EFFORT} if settings.AI_REASONING_EFFORT else {},
        "probe": True,
    }
    return chain + [own] if local else [own] + chain


def _headers(provider):
    headers = {"Content-Type": "application/json"}
    if provider["key"]:
        headers["Authorization"] = f"Bearer {provider['key']}"
    return headers


def _probe(provider):
    """Asks the server in AI_BASE_URL which models it has."""
    try:
        response = requests.get(f"{provider['url']}/models", headers=_headers(provider), timeout=(1.5, 5))
    except requests.RequestException:
        return {"ok": False, "model": "", "reason": f"Kein KI-Server unter {provider['url']} erreichbar."}
    if response.status_code in (401, 403):
        return {"ok": False, "model": "", "reason": "Der KI-Anbieter lehnt den API-Key ab (AI_API_KEY)."}

    try:
        response.raise_for_status()
        ids = [item["id"] for item in response.json().get("data") or []]
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        # Some servers do not offer a model list; trust the configured name.
        return {"ok": True, "model": provider["model"], "reason": ""}

    if provider["model"] in ids:
        return {"ok": True, "model": provider["model"], "reason": ""}
    # A keyless server is local: use whatever chat model is installed there.
    usable = [name for name in ids if "embed" not in name.lower()]
    if usable and not provider["key"]:
        return {"ok": True, "model": usable[0], "reason": ""}
    return {"ok": False, "model": "", "reason": f"Das Modell „{provider['model']}“ ist nicht installiert."}


def _state(provider):
    paused = cache.get(PAUSE_KEY + provider["id"])
    if paused:
        return {"ok": False, "model": "", "reason": paused}
    if not provider["probe"]:
        return {"ok": True, "model": provider["model"], "reason": ""}
    result = cache.get(STATUS_KEY)
    if result is None:
        result = _probe(provider)
        cache.set(STATUS_KEY, result, 60 if result["ok"] else 8)
    return result


def _pause(provider, reason, seconds):
    """Skips a provider for a while, so users do not wait for it on every question."""
    cache.set(PAUSE_KEY + provider["id"], reason, seconds)


def status():
    """State of the provider that would answer now."""
    reasons = []
    for provider in providers():
        state = _state(provider)
        if state["ok"]:
            return {**state, "provider": provider["name"]}
        reasons.append(f"{provider['name']}: {state['reason']}")
    return {
        "ok": False, "model": "", "provider": "",
        "reason": " ".join(reasons) or "Die KI ist ausgeschaltet (AI_ENABLED).",
    }


class ThinkFilter:
    """Removes <think>...</think> blocks from streamed text, even when tags are split."""

    OPEN, CLOSE = "<think>", "</think>"

    def __init__(self):
        self.buffer = ""
        self.thinking = False

    def feed(self, text):
        self.buffer += text
        out = ""
        while self.buffer:
            tag = self.CLOSE if self.thinking else self.OPEN
            index = self.buffer.find(tag)
            if index >= 0:
                if not self.thinking:
                    out += self.buffer[:index]
                self.buffer = self.buffer[index + len(tag):]
                self.thinking = not self.thinking
                continue
            keep = next(
                (n for n in range(len(tag) - 1, 0, -1) if self.buffer.endswith(tag[:n])), 0
            )
            if not self.thinking:
                out += self.buffer[: len(self.buffer) - keep]
            self.buffer = self.buffer[len(self.buffer) - keep:]
            break
        return out

    def flush(self):
        rest = "" if self.thinking else self.buffer
        self.buffer = ""
        return rest


def _open_stream(provider, payload):
    try:
        return requests.post(
            f"{provider['url']}/chat/completions",
            json=payload,
            headers=_headers(provider),
            stream=True,
            timeout=(5, settings.AI_TIMEOUT),
        )
    except requests.Timeout as exc:
        raise AIError("Das KI-Modell braucht zu lange. Bitte versuche es noch einmal.") from exc
    except requests.RequestException as exc:
        cache.delete(STATUS_KEY)
        _pause(provider, "nicht erreichbar", 8 if provider["probe"] else 60)
        raise AIUnavailable("Der KI-Server ist nicht erreichbar.") from exc


def _check(provider, response):
    code = response.status_code
    if code == 200:
        return
    logger.warning("%s answered %s: %s", provider["id"], code, response.text[:300])
    if code in (402, 429):
        wait = response.headers.get("Retry-After", "")
        _pause(provider, "Limit erreicht", min(max(int(wait), 5), 3600) if wait.isdecimal() else 60)
        raise AIError("Das Limit des KI-Anbieters ist erreicht. Bitte warte kurz.")
    if code in (401, 403, 404):
        cache.delete(STATUS_KEY)
        _pause(provider, f"lehnt Schlüssel oder Modell ab (HTTP {code})", 300)
        raise AIUnavailable("Das KI-Modell ist nicht verfügbar.")
    raise AIError("Das KI-Modell meldet einen Fehler. Bitte versuche es noch einmal.")


def stream_from(provider, model, messages, max_tokens, temperature):
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        # Hosted models think before they answer, and that counts towards the limit.
        "max_tokens": max_tokens + (0 if provider["probe"] else 1000),
    }
    response = _open_stream(provider, {**payload, **provider["options"]})
    if response.status_code == 400 and provider["options"]:
        response.close()
        response = _open_stream(provider, payload)

    with response:
        _check(provider, response)
        think = ThinkFilter()
        started = False
        try:
            for raw in response.iter_lines():
                line = raw.decode("utf-8", "replace").strip()
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                try:
                    event = json.loads(data)
                except ValueError:
                    continue
                if event.get("error"):
                    logger.warning("%s stream error: %s", provider["id"], str(event["error"])[:300])
                    raise AIError("Das KI-Modell hat die Antwort abgebrochen.")
                choices = event.get("choices") or [{}]
                text = think.feed((choices[0].get("delta") or {}).get("content") or "")
                if not started:
                    text = text.lstrip()
                if text:
                    started = True
                    yield text
        except requests.RequestException as exc:
            raise AIError("Die Verbindung zum KI-Modell ist abgebrochen.") from exc

        rest = think.flush()
        if rest.strip():
            started = True
            yield rest
        if not started:
            raise AIError("Das KI-Modell hat keine Antwort geliefert. Bitte versuche es noch einmal.")


def stream_chat(messages, max_tokens=None, temperature=0.5):
    """Yields text pieces of the answer. Moves on to the next provider until one starts to answer."""
    problem = None
    for provider in providers():
        state = _state(provider)
        if not state["ok"]:
            # The reason names servers and settings, so it goes to the log and not to users.
            logger.warning("JDAI skips %s: %s", provider["id"], state["reason"])
            continue
        started = False
        try:
            for piece in stream_from(
                provider, state["model"], messages, max_tokens or settings.AI_MAX_TOKENS, temperature
            ):
                started = True
                yield piece
            return
        except AIError as exc:
            if started:
                raise
            # "Limit reached" helps users more than "not connected".
            if problem is None or isinstance(problem, AIUnavailable):
                problem = exc
    raise problem or AIUnavailable("Das KI-Modell ist gerade nicht verbunden.")
