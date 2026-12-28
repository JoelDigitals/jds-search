import hashlib
from functools import lru_cache

from django.conf import settings
from django.contrib.staticfiles import finders
from django.contrib.staticfiles.storage import StaticFilesStorage


@lru_cache(maxsize=None)
def file_version(name):
    """Changes only with the file itself, so a deploy does not make browsers load everything again."""
    path = finders.find(name)
    if not path:
        return settings.STATIC_VERSION
    with open(path, "rb") as file:
        return hashlib.sha256(file.read()).hexdigest()[:10]


def add_headers(headers, path, url):
    """Browsers show the stored file at once and look for a new one afterwards."""
    headers["Cache-Control"] = f"public, max-age={settings.WHITENOISE_MAX_AGE}, stale-while-revalidate=2592000"


class VersionedStaticFilesStorage(StaticFilesStorage):
    """Adds ?v=<version>, so browsers may keep files and still get the new ones after a deploy."""

    def url(self, name):
        url = super().url(name)
        return f"{url}?v={file_version(name)}" if settings.STATIC_VERSION and not url.endswith("/") else url
