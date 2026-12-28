import os
import threading
import time

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jds_search.settings")
application = get_wsgi_application()

import requests  # noqa: E402
from django.conf import settings  # noqa: E402

from search.engine import warm_up  # noqa: E402  (needs the loaded apps)


def keep_awake():
    while True:
        time.sleep(600)
        try:
            requests.get(settings.KEEP_AWAKE_URL + "/robots.txt", timeout=30)
        except requests.RequestException:
            pass  # next try in ten minutes


loading = threading.Thread(target=warm_up, daemon=True)
loading.start()
if os.environ.get("RENDER"):
    # gunicorn copies this process for the visitors (preload_app), so the search data must be here by then.
    # Render sends visitors to the old version until this one is ready.
    loading.join(timeout=60)
if settings.KEEP_AWAKE_URL:
    threading.Thread(target=keep_awake, daemon=True).start()
