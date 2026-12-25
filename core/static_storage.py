from django.conf import settings
from django.contrib.staticfiles.storage import StaticFilesStorage


class VersionedStaticFilesStorage(StaticFilesStorage):
    """Adds ?v=<version>, so browsers may keep files and still get the new ones after a deploy."""

    def url(self, name):
        url = super().url(name)
        version = settings.STATIC_VERSION
        return f"{url}?v={version}" if version and not url.endswith("/") else url
