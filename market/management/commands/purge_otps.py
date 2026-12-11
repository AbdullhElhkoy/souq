"""Delete old login codes. Run it from cron once a day.

    python manage.py purge_otps            # older than 1 day
    python manage.py purge_otps --days 7
"""

from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.models import PhoneOTP


class Command(BaseCommand):
    help = "Delete phone OTP rows older than N days (default 1)."

    def add_arguments(self, parser):
        parser.add_argument("--days", type=int, default=1)

    def handle(self, *args, **options):
        cutoff = timezone.now() - timedelta(days=options["days"])
        deleted, _ = PhoneOTP.objects.filter(created_at__lt=cutoff).delete()
        self.stdout.write(self.style.SUCCESS(f"Deleted {deleted} old OTP row(s)."))
