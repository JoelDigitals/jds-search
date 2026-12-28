"""Search data kept in memory, so that a search does not load everything from the database again.

Every server process has its own copy. Changes made in the same process show up at once,
changes from elsewhere after the lifetime of the entry.
"""
import logging
import sys
import threading
import time
import traceback

from django.conf import settings
from django.db import connections
from django.db.models.signals import post_delete, post_save

logger = logging.getLogger(__name__)

BUSINESS_KEYS = ("businesses", "vocabulary", "start")
DEPENDENT_KEYS = {
    "search.SearchIndex": ("vocabulary", "start"),  # and "web", see engine.page_changed
    "search.AdCampaign": ("ads",),
    "search.DomainVerification": ("console",),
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
LOCK_WAIT = 5  # seconds to wait for another thread that is loading the same data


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
    locked = build_lock.acquire(timeout=LOCK_WAIT)
    try:
        entry = _entries.get(key)
        if entry and time.monotonic() < entry[0]:
            return entry[1]
        if not locked:
            # The other thread may hang for good: do not wait for it, and show in the log where it is.
            if entry:
                return entry[1]
            logger.error("Loading the search data %s takes too long.\n%s", key, _stacks())
        return _store(key, ttl, build)
    finally:
        if locked:
            build_lock.release()


def _stacks():
    names = {thread.ident: thread.name for thread in threading.enumerate()}
    return "\n".join(
        f"{names.get(ident, ident)}:\n" + "".join(traceback.format_stack(frame)[-12:])
        for ident, frame in sys._current_frames().items()
    )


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


def has(key):
    return key in _entries


def modify(key, change):
    """Replaces the value by change(value), for data that takes too long to load again after every change."""
    with _lock:
        # Whoever is loading right now may have missed the change: then the result is used only once.
        _versions[key] = _versions.get(key, 0) + 1
        if key in _entries:
            expires, value = _entries[key]
            _entries[key] = (expires, change(value))


def _changed(sender, update_fields=None, **kwargs):
    # Every login saves the user, but only the date.
    if update_fields and set(update_fields) == {"last_login"}:
        return
    keys = DEPENDENT_KEYS.get(sender._meta.label)
    if keys:
        clear(*keys)


post_save.connect(_changed, dispatch_uid="search_snapshot_save")
post_delete.connect(_changed, dispatch_uid="search_snapshot_delete")
