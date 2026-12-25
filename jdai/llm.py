"""Client for open-source models behind an OpenAI-compatible API (Ollama, vLLM, Groq, ...)."""
import json
import logging

import requests
from django.conf import settings
from django.core.cache import cache

logger = logging.getLogger(__name__)

STATUS_KEY = "jdai:status"


class AIError(Exception):
    """Message is safe to show to users."""


class AIUnavailable(AIError):
    """No model is reachable or installed."""


def _headers():
    headers = {"Content-Type": "application/json"}
    if settings.AI_API_KEY:
        headers["Authorization"] = f"Bearer {settings.AI_API_KEY}"
    return headers


def _probe():
    if not settings.AI_ENABLED:
        return {"ok": False, "model": "", "reason": "Die KI ist ausgeschaltet (AI_ENABLED)."}
    try:
        response = requests.get(f"{settings.AI_BASE_URL}/models", headers=_headers(), timeout=(1.5, 5))
    except requests.RequestException:
        return {"ok": False, "model": "", "reason": f"Kein KI-Server unter {settings.AI_BASE_URL} erreichbar."}
    if response.status_code in (401, 403):
        return {"ok": False, "model": "", "reason": "Der KI-Anbieter lehnt den API-Key ab (AI_API_KEY)."}

    try:
        response.raise_for_status()
        ids = [item["id"] for item in response.json().get("data") or []]
    except (requests.RequestException, ValueError, KeyError, TypeError, AttributeError):
        # Some servers do not offer a model list; trust the configured name.
        return {"ok": True, "model": settings.AI_MODEL, "reason": ""}

    if settings.AI_MODEL in ids:
        return {"ok": True, "model": settings.AI_MODEL, "reason": ""}
    # A keyless server is local: use whatever chat model is installed there.
    usable = [name for name in ids if "embed" not in name.lower()]
    if usable and not settings.AI_API_KEY:
        return {"ok": True, "model": usable[0], "reason": ""}
    return {"ok": False, "model": "", "reason": f"Das Modell „{settings.AI_MODEL}“ ist nicht installiert."}


def status(refresh=False):
    result = None if refresh else cache.get(STATUS_KEY)
    if result is None:
        result = _probe()
        cache.set(STATUS_KEY, result, 60 if result["ok"] else 8)
    return result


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


def _open_stream(payload):
    try:
        return requests.post(
            f"{settings.AI_BASE_URL}/chat/completions",
            json=payload,
            headers=_headers(),
            stream=True,
            timeout=(5, settings.AI_TIMEOUT),
        )
    except requests.Timeout as exc:
        raise AIError("Das KI-Modell braucht zu lange. Bitte versuche es noch einmal.") from exc
    except requests.RequestException as exc:
        cache.delete(STATUS_KEY)
        raise AIUnavailable("Der KI-Server ist nicht erreichbar.") from exc


def stream_chat(messages, max_tokens=None, temperature=0.5):
    """Yields text pieces of the model's answer. Raises AIError on failure."""
    state = status()
    if not state["ok"]:
        # The reason names the server and settings, so only staff see it (status page).
        logger.warning("JDAI unavailable: %s", state["reason"])
        raise AIUnavailable("Das KI-Modell ist gerade nicht verbunden.")

    payload = {
        "model": state["model"],
        "messages": messages,
        "stream": True,
        "temperature": temperature,
        "max_tokens": max_tokens or settings.AI_MAX_TOKENS,
    }
    if settings.AI_REASONING_EFFORT:
        payload["reasoning_effort"] = settings.AI_REASONING_EFFORT

    response = _open_stream(payload)
    if response.status_code == 400 and "reasoning_effort" in payload:
        response.close()
        payload.pop("reasoning_effort")
        response = _open_stream(payload)

    with response:
        if response.status_code != 200:
            logger.warning("AI server answered %s: %s", response.status_code, response.text[:300])
            if response.status_code == 429:
                raise AIError("Das Limit des KI-Anbieters ist erreicht. Bitte warte kurz.")
            if response.status_code in (401, 403, 404):
                cache.delete(STATUS_KEY)
                raise AIUnavailable("Das KI-Modell ist nicht verfügbar. Bitte prüfe AI_MODEL und AI_API_KEY.")
            raise AIError("Das KI-Modell meldet einen Fehler. Bitte versuche es noch einmal.")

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
                    logger.warning("AI stream error: %s", str(event["error"])[:300])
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
