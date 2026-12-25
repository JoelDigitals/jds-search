import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()


@register.filter
def highlight(text, query):
    """Escape text and wrap matching query words in <mark>."""
    if text is None:
        return ""

    text = str(text)
    query = (query or "").strip()
    if not query:
        return mark_safe(escape(text))

    words = [
        word for word in re.findall(r"[A-Za-zÄÖÜäöüß0-9]{2,}", query)
    ]
    if not words:
        return mark_safe(escape(text))

    pattern = "|".join(re.escape(word) for word in sorted(set(words), key=len, reverse=True))
    parts = re.split(f"({pattern})", text, flags=re.IGNORECASE)
    rendered = []
    for part in parts:
        if part and re.fullmatch(pattern, part, flags=re.IGNORECASE):
            rendered.append(f"<mark>{escape(part)}</mark>")
        else:
            rendered.append(escape(part))
    return mark_safe("".join(rendered))
