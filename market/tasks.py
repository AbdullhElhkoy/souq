"""سوق background jobs.

Each task is a thin wrapper: the rule lives in `market/services.py` and the same
function is what the management commands call, so a job that runs on a timer and
a job somebody runs by hand can never drift apart.

Run them with:

    celery -A config worker -l info     # the worker
    celery -A config beat -l info       # the scheduler that fires them
"""

import logging
from datetime import timedelta

from celery import shared_task
from django.utils import timezone

from . import services
from .models import PhoneOTP

log = logging.getLogger("market")


@shared_task(name="market.dispatch_riders")
def dispatch_riders():
    """Move timed-out offers on and start trips that have no rider."""
    expired = services.expire_delivery_offers()
    started = services.dispatch_ready_orders()
    log.info("dispatch_riders: %s, started %s", expired, started["started"])
    return {
        "expired": expired["expired"],
        "passed_on": expired["offered"],
        "waiting": expired["waiting"],
        "started": started["started"],
    }


@shared_task(name="market.expire_sub_orders")
def expire_sub_orders():
    """Refund the slices a store never accepted in time."""
    count = services.expire_stale_sub_orders()
    log.info("expire_sub_orders: refunded %s slice(s)", count)
    return {"expired": count}


@shared_task(name="market.purge_otps")
def purge_otps(days: int = 1):
    """Delete login codes older than `days`. The hashes are useless by then."""
    cutoff = timezone.now() - timedelta(days=days)
    deleted, _ = PhoneOTP.objects.filter(created_at__lt=cutoff).delete()
    log.info("purge_otps: deleted %s row(s)", deleted)
    return {"deleted": deleted}


@shared_task(name="market.purge_verification_documents")
def purge_verification_documents():
    """Delete the papers a week after the account was verified."""
    result = services.purge_verification_documents()
    log.info("purge_verification_documents: %s", result)
    return result


@shared_task(name="market.prepare_settlements")
def prepare_settlements():
    """Open a pending settlement for every wallet that is owed money.

    It does not pay anybody: a pending settlement is the payout list a human
    works through (or a later bank integration pays). Marking one paid without
    moving money would be a lie in the ledger, so that step stays manual.
    """
    result = services.prepare_settlements()
    log.info("prepare_settlements: %s", result)
    return result
