import hashlib
import os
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


class VersionedStaticFilesStorage(StaticFilesStorage):
    """Adds ?v=<version>, so browsers may keep files and still get the new ones after a deploy."""

    def url(self, name):
        url = super().url(name)
        if settings.DEBUG and not url.endswith("/"):
            # While developing: a new version with every change, or browsers mix new scripts with old styles.
            path = finders.find(name)
            return f"{url}?v={os.stat(path).st_mtime_ns // 1_000_000:x}" if path else url
        return f"{url}?v={file_version(name)}" if settings.STATIC_VERSION and not url.endswith("/") else url
