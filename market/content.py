"""Loading the platform's own content: prohibited goods and policy pages.

`sync_content()` is idempotent: it upserts by slug, so it can run on a fresh
database (the data migration does exactly that) and again after the lists in
`market/seed_data.py` change.
"""

from .models import Policy, ProhibitedCategory, ProhibitedKeyword
from .prohibited import normalize_text
from .seed_data import POLICIES, PROHIBITED_CATEGORIES


def sync_content() -> dict:
    """Upsert the prohibited list and the policy pages. Returns a small report."""
    counts = {
        "categories": 0,
        "keywords": 0,
        "policies": 0,
        "keywords_removed": 0,
    }

    for spec in PROHIBITED_CATEGORIES:
        category, _ = ProhibitedCategory.objects.update_or_create(
            slug=spec["slug"],
            defaults={
                "name": spec["name"],
                "name_ar": spec["name_ar"],
                "note": spec.get("note", ""),
                "is_active": True,
            },
        )
        counts["categories"] += 1
        wanted = set()
        for term in spec["keywords"]:
            normalized = normalize_text(term)
            if not normalized:
                continue
            wanted.add(normalized)
            ProhibitedKeyword.objects.update_or_create(
                category=category,
                term_normalized=normalized,
                defaults={"term": term, "is_active": True},
            )
            counts["keywords"] += 1
        # keywords dropped from the list stop matching
        stale = category.keywords.exclude(term_normalized__in=wanted)
        counts["keywords_removed"] += stale.count()
        stale.delete()

    for spec in POLICIES:
        Policy.objects.update_or_create(
            slug=spec["slug"],
            defaults={
                "title_ar": spec["title_ar"],
                "title_en": spec.get("title_en", ""),
                "body_ar": spec["body_ar"],
                "audience": spec["audience"],
                "is_active": True,
            },
        )
        counts["policies"] += 1

    return counts
