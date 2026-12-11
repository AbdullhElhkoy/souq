"""Create a tiny demo dataset so the API has something to answer with.

    python manage.py seed_demo
"""

from datetime import timedelta
from decimal import Decimal

from django.core.management.base import BaseCommand
from django.utils import timezone

from market.models import Address, City, Product, Store, Subscription, User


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

        driver, created = User.objects.get_or_create(
            phone="+201000000001",
            defaults={"full_name": "Demo Rider", "role": User.Role.DRIVER, "city": city},
        )
        if created:
            driver.set_unusable_password()
            driver.save()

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
                defaults={"city": city, "address_text": "شارع الجيش، شبين الكوم"},
            )
            for product_name, price, unit in products:
                Product.objects.get_or_create(
                    store=store,
                    name=product_name,
                    defaults={"price": Decimal(price), "unit": unit},
                )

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
        self.stdout.write("Driver : +201000000001")
        self.stdout.write("City   : shebin-el-kom (id %s)" % city.id)
