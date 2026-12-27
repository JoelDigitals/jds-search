"""Gunicorn reads this file by itself, whatever start command is set in the Render dashboard.

Without it a plain "gunicorn jds_search.wsgi" answers one request at a time and ends a request after 30 seconds.
Options of the start command take precedence; the number of processes comes from WEB_CONCURRENCY.
"""
threads = 8
timeout = 180
