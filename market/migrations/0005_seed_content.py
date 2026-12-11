"""Seed the prohibited list and the policy pages.

The content lives in `market/seed_data.py`; this migration is what puts it into
a fresh database. `python manage.py seed_content` re-runs the same upsert after
the list changes, so this migration does not have to be edited every time.
"""

from django.db import migrations


def seed_content(apps, schema_editor):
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
            if not normalized:
                continue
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
            },
        )


def unseed_content(apps, schema_editor):
    ProhibitedCategory = apps.get_model("market", "ProhibitedCategory")
    Policy = apps.get_model("market", "Policy")
    ProhibitedCategory.objects.all().delete()
    Policy.objects.all().delete()


class Migration(migrations.Migration):
    dependencies = [
        ("market", "0004_policy_prohibitedcategory_product_category_and_more"),
    ]

    operations = [
        migrations.RunPython(seed_content, unseed_content),
    ]
