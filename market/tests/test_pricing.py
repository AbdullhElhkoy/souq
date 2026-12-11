"""The cart maths: goods + 5 EGP platform fee + 30 EGP delivery, 3 stores max."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase

from market import services
from market.models import Order, User
from market.tests.factories import make_address, make_city, make_product, make_store, make_user


class PricingTests(TestCase):
    def setUp(self):
        self.city = make_city()
        self.other_city = make_city(slug="cairo", name="Cairo")
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller_a = make_user("+201111111112", User.Role.SELLER, "Seller A", self.city)
        self.seller_b = make_user("+201111111113", User.Role.SELLER, "Seller B", self.city)
        self.store_a = make_store(self.seller_a, self.city, "Store A")
        self.store_b = make_store(self.seller_b, self.city, "Store B")
        self.tomato = make_product(self.store_a, "Tomato", "25.00")
        self.potato = make_product(self.store_a, "Potato", "10.00")
        self.rice = make_product(self.store_b, "Rice", "30.00")

    def test_order_total_is_goods_plus_fee_plus_delivery(self):
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[
                {"product": self.tomato, "quantity": 2},   # 50
                {"product": self.potato, "quantity": 3},   # 30
                {"product": self.rice, "quantity": 4},     # 120
            ],
            address=make_address(self.buyer, self.city),
        )

        self.assertEqual(order.goods_total, Decimal("200.00"))
        self.assertEqual(order.platform_fee, Decimal("5.00"))
        self.assertEqual(order.delivery_fee, Decimal("30.00"))
        self.assertEqual(order.total, Decimal("235.00"))
        self.assertEqual(order.status, Order.Status.NEW)

        self.assertEqual(order.sub_orders.count(), 2)
        sub_a = order.sub_orders.get(store=self.store_a)
        sub_b = order.sub_orders.get(store=self.store_b)
        self.assertEqual(sub_a.goods_total, Decimal("80.00"))
        self.assertEqual(sub_b.goods_total, Decimal("120.00"))
        self.assertEqual(sub_a.items.count(), 2)
        self.assertEqual(sub_b.items.count(), 1)

        self.assertEqual(
            sum(s.goods_total for s in order.sub_orders.all()) + order.platform_fee + order.delivery_fee,
            order.total,
        )

    def test_line_totals_are_snapshots(self):
        order = services.create_order(
            buyer=self.buyer, city=self.city, lines=[{"product": self.tomato, "quantity": 2}]
        )
        item = order.sub_orders.get().items.get()
        self.assertEqual(item.unit_price, Decimal("25.00"))
        self.assertEqual(item.line_total, Decimal("50.00"))

        self.tomato.price = Decimal("99.00")
        self.tomato.save()
        item.refresh_from_db()
        self.assertEqual(item.unit_price, Decimal("25.00"), "a price change must not rewrite history")
        order.refresh_from_db()
        self.assertEqual(order.total, Decimal("85.00"))

    def test_four_stores_is_rejected(self):
        stores = [
            make_store(make_user(f"+20100000000{i}", User.Role.SELLER), self.city, f"S{i}")
            for i in range(4)
        ]
        lines = [
            {"product": make_product(s, f"item {i}", "10.00"), "quantity": 1}
            for i, s in enumerate(stores)
        ]
        with self.assertRaises(ValidationError) as ctx:
            services.create_order(buyer=self.buyer, city=self.city, lines=lines)
        self.assertIn("at most 3 stores", str(ctx.exception))
        self.assertEqual(Order.objects.count(), 0)

    def test_three_stores_is_allowed(self):
        stores = [
            make_store(make_user(f"+20100000010{i}", User.Role.SELLER), self.city, f"T{i}")
            for i in range(3)
        ]
        lines = [
            {"product": make_product(s, f"item {i}", "10.00"), "quantity": 1}
            for i, s in enumerate(stores)
        ]
        order = services.create_order(buyer=self.buyer, city=self.city, lines=lines)
        self.assertEqual(order.sub_orders.count(), 3)
        self.assertEqual(order.total, Decimal("65.00"))  # 30 goods + 5 + 30

    def test_product_from_another_city_is_rejected(self):
        far_seller = make_user("+201111111199", User.Role.SELLER, "Far", self.other_city)
        far_store = make_store(far_seller, self.other_city, "Far Store")
        far_product = make_product(far_store, "Mango", "40.00")
        with self.assertRaises(ValidationError):
            services.create_order(
                buyer=self.buyer, city=self.city, lines=[{"product": far_product, "quantity": 1}]
            )

    def test_unavailable_product_is_rejected(self):
        self.tomato.is_available = False
        self.tomato.save()
        with self.assertRaises(ValidationError):
            services.create_order(
                buyer=self.buyer, city=self.city, lines=[{"product": self.tomato, "quantity": 1}]
            )

    def test_zero_quantity_is_rejected(self):
        with self.assertRaises(ValidationError):
            services.create_order(
                buyer=self.buyer, city=self.city, lines=[{"product": self.tomato, "quantity": 0}]
            )

    def test_empty_cart_is_rejected(self):
        with self.assertRaises(ValidationError):
            services.create_order(buyer=self.buyer, city=self.city, lines=[])

    def test_driver_cannot_place_an_order(self):
        driver = make_user("+201111111188", User.Role.DRIVER, "Driver", self.city)
        with self.assertRaises(ValidationError):
            services.create_order(
                buyer=driver, city=self.city, lines=[{"product": self.tomato, "quantity": 1}]
            )
