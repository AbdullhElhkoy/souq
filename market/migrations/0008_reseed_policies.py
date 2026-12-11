"""Re-seed the policy pages and the prohibited list.

The text lives in `market/seed_data.py`; this migration pushes a newer draft of
it into databases that were created before the change.
"""

from django.db import migrations


def reseed(apps, schema_editor):
    from market.prohibited import normalize_text
    from market.seed_data import POLICIES, PROHIBITED_CATEGORIES

    ProhibitedCategory = apps.get_model("market", "ProhibitedCategory")
    ProhibitedKeyword = apps.get_model("market", "ProhibitedKeyword")
    Policy = apps.get_model("market", "Policy")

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
        for term in spec["keywords"]:
            normalized = normalize_text(term)
            if normalized:
                ProhibitedKeyword.objects.update_or_create(
                    category=category,
                    term_normalized=normalized,
                    defaults={"term": term, "is_active": True},
                )

    for spec in POLICIES:
        Policy.objects.update_or_create(
            slug=spec["slug"],
            defaults={
                "title_ar": spec["title_ar"],
                "title_en": spec.get("title_en", ""),
                "body_ar": spec["body_ar"],
                "audience": spec["audience"],
                "is_active": True,
                "version": 2,
                "is_draft": True,
            },
        )


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0007_policy_is_draft_store_commercial_register_no_and_more"),
    ]

    operations = [migrations.RunPython(reseed, migrations.RunPython.noop)]
