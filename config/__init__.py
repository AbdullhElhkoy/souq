"""The Django project, with the Celery app loaded so `@shared_task` finds it."""

from .celery import app as celery_app

__all__ = ("celery_app",)
