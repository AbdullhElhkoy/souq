"""Create a tiny demo dataset so the API has something to answer with.

    python manage.py seed_demo
"""

import base64
from datetime import timedelta
from decimal import Decimal

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from django.utils import timezone

from market import services
from market.models import (
    Address,
    City,
    Policy,
    Product,
    Store,
    Subscription,
    User,
    VerificationCheck,
    VerificationStatus,
)

#: a 1x1 grey JPEG, so a seeded rider has a photo the buyer can open
demo_photo_bytes = base64.b64decode(
    "/9j/4AAQSkZJRgABAQEAYABgAAD/2wBDAAgGBgcGBQgHBwcJCQgKDBQNDAsLDBkSEw8UHRofHh0a"
    "HBwgJC4nICIsIxwcKDcpLDAxNDQ0Hyc5PTgyPC4zNDL/wAALCAABAAEBAREA/8QAFAABAAAAAAAA"
    "AAAAAAAAAAAACf/EABQQAQAAAAAAAAAAAAAAAAAAAAD/2gAIAQEAAD8AKp//2Q=="
)


def dress_rider(driver, vehicle, plate):
    """A rider card the platform can verify: name, vehicle, plate and a photo."""
    profile = services.driver_profile_for(driver)
    changed = False
    if not profile.vehicle:
        profile.vehicle = vehicle
        changed = True
    if not profile.vehicle_plate:
        profile.vehicle_plate = plate
        changed = True
    if changed:
        profile.save()
    if not profile.photo:
        profile.photo.save("demo-rider.jpg", ContentFile(demo_photo_bytes), save=True)
    return profile


class Command(BaseCommand):
    help = "Seed one city, two sellers, two stores, a few products, a buyer, a driver."

    def handle(self, *args, **options):
        city, _ = City.objects.get_or_create(
            slug="shebin-el-kom",
            defaults={"name": "Shebin El Kom", "name_ar": "شبين الكوم", "latitude": "30.550000", "longitude": "31.010000"},
        )

        buyer, created = User.objects.get_or_create(
            phone="+201000000100",
            defaults={"full_name": "Abd Elkholy", "role": User.Role.BUYER, "city": city},
        )
        if created:
            buyer.set_unusable_password()
            buyer.save()

        drivers = []
        for phone, name, vehicle, plate in (
            ("+201000000001", "Demo Rider", "موتوسيكل", "س ص ع 1234"),
            ("+201000000004", "Second Rider", "دراجة", "ط ي ك 5678"),
        ):
            driver, created = User.objects.get_or_create(
                phone=phone,
                defaults={"full_name": name, "role": User.Role.DRIVER, "city": city},
            )
            if created:
                driver.set_unusable_password()
                driver.save()
            dress_rider(driver, vehicle, plate)
            drivers.append(driver)

        sellers = []
        for index, name in enumerate(["خضار الأمانة", "بقالة النور"], start=2):
            seller, created = User.objects.get_or_create(
                phone=f"+20100000000{index}",
                defaults={"full_name": name, "role": User.Role.SELLER, "city": city},
            )
            if created:
                seller.set_unusable_password()
                seller.save()
            sellers.append(seller)

        store_specs = [
            (sellers[0], "خضار الأمانة", [("طماطم", "25.00", "kilo"), ("بطاطس", "18.00", "kilo"), ("خيار", "22.00", "kilo")]),
            (sellers[1], "بقالة النور", [("أرز 1كجم", "32.00", "piece"), ("زيت 1لتر", "68.00", "piece"), ("سكر 1كجم", "34.00", "piece")]),
        ]
        for owner, store_name, products in store_specs:
            store, _ = Store.objects.get_or_create(
                owner=owner,
                name=store_name,
                defaults={
                    "city": city,
                    "address_text": "شارع الجيش، شبين الكوم",
                    "phone": "+201000000002",
                    "email": "store@souq.example",
                    "commercial_register_no": "CR-DEMO-0001",
                    "tax_card_no": "TAX-DEMO-0001",
                },
            )
            # the demo stores are already through review: terms accepted, checks on file
            seller_policy = Policy.objects.filter(slug="terms-sellers").first()
            if seller_policy is not None:
                services.accept_policy(owner, seller_policy)
            for kind, reference in (
                (VerificationCheck.Kind.COMMERCIAL_REGISTER, "CR-DEMO-0001"),
                (VerificationCheck.Kind.SHOP_VISIT, "VISIT-DEMO-0001"),
            ):
                if not store.checks.filter(kind=kind).exists():
                    services.record_verification_check(
                        kind, reference, store=store, checked_at=timezone.localdate()
                    )
            if store.verification_status != VerificationStatus.VERIFIED:
                services.set_store_verification(store, VerificationStatus.VERIFIED)

            for product_name, price, unit in products:
                Product.objects.get_or_create(
                    store=store,
                    name=product_name,
                    defaults={"price": Decimal(price), "unit": unit},
                )

        rider_policy = Policy.objects.filter(slug="terms-riders").first()
        for driver in drivers:
            if rider_policy is not None:
                services.accept_policy(driver, rider_policy)
            if not driver.verification_checks.filter(
                kind=VerificationCheck.Kind.POLICE_CLEARANCE
            ).exists():
                services.record_verification_check(
                    VerificationCheck.Kind.POLICE_CLEARANCE,
                    f"PC-DEMO-{driver.id:04d}",
                    driver=driver,
                    checked_at=timezone.localdate(),
                    expires_at=timezone.localdate() + timedelta(days=365),
                )
            services.set_driver_verification(driver, VerificationStatus.VERIFIED)

        Address.objects.get_or_create(
            user=buyer,
            line1="١٢ شارع الجمهورية",
            defaults={"label": "Home", "details": "الدور الثالث", "city": city, "is_default": True},
        )

        now = timezone.now()
        Subscription.objects.get_or_create(
            user=sellers[0],
            plan=Subscription.Plan.STORE_MONTHLY,
            defaults={"amount": Decimal("150.00"), "starts_at": now, "ends_at": now + timedelta(days=30)},
        )

        self.stdout.write(self.style.SUCCESS("Demo data ready."))
        self.stdout.write("Buyer  : +201000000100")
        self.stdout.write("Seller : +201000000002 / +201000000003")
        self.stdout.write("Driver : +201000000001 / +201000000004")
        self.stdout.write("City   : shebin-el-kom (id %s)" % city.id)
