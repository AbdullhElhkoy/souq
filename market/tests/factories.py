"""Small helpers so the tests read like the business, not like fixtures.

A factory builds the normal, already-onboarded case: a store that is verified
and can trade, a rider whose clearance is on file. Tests that want the review
flow build it step by step instead (see test_verification.py).
"""

from datetime import date
from decimal import Decimal

from django.utils import timezone

from market.models import (
    Address,
    City,
    DriverProfile,
    Product,
    Store,
    User,
    VerificationCheck,
    VerificationStatus,
)


def make_city(slug="shebin", name="Shebin El Kom"):
    return City.objects.create(name=name, slug=slug)


def make_user(phone, role, name="", city=None, verified=None):
    """A user. A driver gets a profile; `verified` decides whether they may work."""
    if role == User.Role.DRIVER and not name:
        name = "Rider"
    user = User.objects.create_user(phone=phone, role=role, full_name=name, city=city)
    if role == User.Role.DRIVER:
        make_driver_profile(user, verified=True if verified is None else verified)
    return user


def make_driver_profile(user, verified=True, reason="", clearance_expires=None):
    profile, _ = DriverProfile.objects.get_or_create(user=user)
    # a rider card the buyer and the seller can see
    profile.vehicle = profile.vehicle or "موتوسيكل"
    profile.vehicle_plate = profile.vehicle_plate or "س ص ع 1234"
    profile.photo = profile.photo or "riders/fixture/photo.jpg"
    if verified:
        profile.verification_status = VerificationStatus.VERIFIED
        profile.verified_at = timezone.now()
        VerificationCheck.objects.create(
            driver=user,
            kind=VerificationCheck.Kind.POLICE_CLEARANCE,
            reference="PC-2026-0001",
            checked_at=date(2026, 1, 5),
            expires_at=clearance_expires,
        )
    else:
        profile.verification_status = VerificationStatus.REJECTED if reason else VerificationStatus.PENDING
        profile.verified_at = None
    profile.verification_reason = reason
    profile.save()
    return profile


def make_store(owner, city, name, verified=True):
    """A store, verified and trading unless the test asks for a pending one."""
    store = Store.objects.create(
        owner=owner,
        city=city,
        name=name,
        phone="+201000000002",
        email=f"store-{owner.id}@souq.example",
        address_text="١٢ شارع الجمهورية",
        commercial_register_no="CR-2026-0042",
        tax_card_no="TAX-2026-0099",
    )
    if verified:
        store.verification_status = VerificationStatus.VERIFIED
        store.verified_at = timezone.now()
        store.save(update_fields=["verification_status", "verified_at"])
        for kind, reference in (
            (VerificationCheck.Kind.COMMERCIAL_REGISTER, "CR-2026-0042"),
            (VerificationCheck.Kind.SHOP_VISIT, "VISIT-2026-0007"),
        ):
            VerificationCheck.objects.create(
                store=store, kind=kind, reference=reference, checked_at=date(2026, 1, 5)
            )
    return store


def make_product(store, name, price):
    return Product.objects.create(store=store, name=name, price=Decimal(price))


def make_address(user, city, line1="1 Main Street"):
    return Address.objects.create(user=user, city=city, line1=line1, label="Home")
