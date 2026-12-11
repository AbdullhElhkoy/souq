"""Delete verification documents a week after the account was verified.

    python manage.py purge_verification_documents

Nothing runs this automatically. Schedule it, for example daily:

    15 3 * * *  cd /srv/souq && .venv/bin/python manage.py purge_verification_documents

Idempotent: the row keeps the metadata (type, reference, checked date, expiry,
who reviewed it) and only the file is removed. A second run finds nothing to do.
"""

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.services import purge_verification_documents


class Command(BaseCommand):
    help = "Hard-delete verification document files whose account was verified a week ago."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="say what would be deleted without touching anything",
        )

    def handle(self, *args, **options):
        if options["dry_run"]:
            from datetime import timedelta

            from django.conf import settings

            from market.models import VerificationDocument

            cutoff = timezone.now() - timedelta(
                days=int(getattr(settings, "VERIFICATION_DOCUMENT_RETENTION_DAYS", 7))
            )
            pending = VerificationDocument.objects.exclude(file="")
            count = 0
            for document in pending.select_related("user"):
                if document.user.role == "seller":
                    store = document.user.stores.first()
                    verified_at = store.verified_at if store else None
                else:
                    profile = getattr(document.user, "driver_profile", None)
                    verified_at = profile.verified_at if profile else None
                if verified_at and verified_at <= cutoff:
                    count += 1
                    self.stdout.write(f"would delete {document.pk} ({document.original_name})")
            self.stdout.write(f"{count} document(s) would be deleted.")
            return

        result = purge_verification_documents()
        self.stdout.write(
            self.style.SUCCESS(
                f"{result['deleted']} document file(s) deleted, "
                f"{result['kept']} kept."
            )
        )
        for failure in result["failed"]:
            self.stderr.write(f"could not delete {failure}")
