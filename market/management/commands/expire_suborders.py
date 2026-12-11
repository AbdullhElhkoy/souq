"""Reject store slices that were never accepted before their deadline.

Run it from cron / Task Scheduler every few minutes:

    python manage.py expire_suborders
"""

from django.core.management.base import BaseCommand

from market.services import expire_stale_sub_orders


class Command(BaseCommand):
    help = "Refund sub-orders whose store did not accept in time."

    def handle(self, *args, **options):
        count = expire_stale_sub_orders()
        self.stdout.write(self.style.SUCCESS(f"Expired {count} sub-order(s)."))
