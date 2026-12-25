import os
import threading

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "jds_search.settings")
application = get_wsgi_application()

from search.engine import warm_up  # noqa: E402  (needs the loaded apps)

threading.Thread(target=warm_up, daemon=True).start()
