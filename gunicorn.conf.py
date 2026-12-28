"""Read by gunicorn on its own when it starts in this folder (Render: gunicorn jds_search.wsgi:application).

Without threads, one slow search would keep every other visitor waiting.
"""
worker_class = "gthread"
threads = 8
preload_app = True  # see jds_search/wsgi.py
timeout = 180
keepalive = 75  # the proxy of Render reuses its connections
