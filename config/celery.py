"""The Celery app for سوق.

The worker and the beat scheduler both start from here:

    celery -A config worker -l info
    celery -A config beat -l info

Everything the worker runs is a thin wrapper over `market/services.py`, so the
rules stay in one place and the tasks stay boring.
"""

import os

from celery import Celery

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("souq")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()
