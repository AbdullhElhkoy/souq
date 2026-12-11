"""Load or refresh the platform's own content.

    python manage.py seed_content

Idempotent: it upserts the prohibited list and the policy pages from
`market/seed_data.py`, so running it again after editing that file updates the
rows instead of duplicating them.
"""

from django.core.management.base import BaseCommand

from market.content import sync_content


class Command(BaseCommand):
    help = "Upsert the prohibited categories/keywords and the policy pages."

    def handle(self, *args, **options):
        counts = sync_content()
        self.stdout.write(
            self.style.SUCCESS(
                f"{counts['categories']} prohibited categories, "
                f"{counts['keywords']} keywords ({counts['keywords_removed']} removed), "
                f"{counts['policies']} policies."
            )
        )
