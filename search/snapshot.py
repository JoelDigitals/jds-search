"""Search data kept in memory, so that a search does not load everything from the database again.

Every server process has its own copy. Changes made in the same process show up at once,
changes from elsewhere after the lifetime of the entry.
"""
import logging
import threading
import time

from django.conf import settings
from django.db import connections
from django.db.models.signals import post_delete, post_save

logger = logging.getLogger(__name__)

BUSINESS_KEYS = ("businesses", "vocabulary", "start")
DEPENDENT_KEYS = {
    "search.SearchIndex": ("web", "vocabulary", "start"),
    "search.AdCampaign": ("ads",),
    "present.BusinessProfile": BUSINESS_KEYS,
    "present.BusinessService": BUSINESS_KEYS,
    "present.BusinessReview": BUSINESS_KEYS,
    "marketplace.Product": ("products", "start"),
    "marketplace.Category": ("products",),
    "auth.User": BUSINESS_KEYS + ("products",),
}

_entries = {}  # key: (expires, value)
_versions = {}  # key: number of invalidations
_refreshing = set()
_build_locks = {}
_lock = threading.Lock()


def get(key, ttl, build, stale=0):
    """The value of build(), at most ttl seconds old.

    Up to stale seconds longer, the old value is still returned while a thread fetches the new one.
    """
    if not settings.SEARCH_SNAPSHOTS:
        return build()
    entry = _entries.get(key)
    if entry and time.monotonic() < entry[0]:
        return entry[1]
    if entry and time.monotonic() < entry[0] + stale:
        _refresh_later(key, ttl, build)
        return entry[1]
    with _lock:
        build_lock = _build_locks.setdefault(key, threading.Lock())
    with build_lock:
        entry = _entries.get(key)
        if entry and time.monotonic() < entry[0]:
            return entry[1]
        return _store(key, ttl, build)


def _store(key, ttl, build):
    version = _versions.get(key, 0)
    value = build()
    with _lock:
        # Something changed while loading: use the value once, but do not keep it.
        if _versions.get(key, 0) == version:
            _entries[key] = (time.monotonic() + ttl, value)
    return value


def _refresh_later(key, ttl, build):
    with _lock:
        if key in _refreshing:
            return
        _refreshing.add(key)

    def run():
        try:
            _store(key, ttl, build)
        except Exception:
            logger.exception("Refreshing the search data %s failed", key)
        finally:
            connections.close_all()
            with _lock:
                _refreshing.discard(key)

    threading.Thread(target=run, daemon=True).start()


def clear(*keys):
    with _lock:
        for key in keys or list(_entries):
            _versions[key] = _versions.get(key, 0) + 1
            _entries.pop(key, None)


def _changed(sender, update_fields=None, **kwargs):
    # Every login saves the user, but only the date.
    if update_fields and set(update_fields) == {"last_login"}:
        return
    keys = DEPENDENT_KEYS.get(sender._meta.label)
    if keys:
        clear(*keys)


post_save.connect(_changed, dispatch_uid="search_snapshot_save")
post_delete.connect(_changed, dispatch_uid="search_snapshot_delete")
