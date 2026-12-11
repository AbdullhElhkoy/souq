"""The seller side of the API: dashboard numbers, their slices, their products."""

from decimal import Decimal

from django.test import TestCase
from django.utils import timezone
from rest_framework.test import APIClient

from market import services
from market.models import Product, SubOrder, User
from market.tests.factories import make_city, make_product, make_store, make_user


class SellerApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rival = make_user("+201111111116", User.Role.SELLER, "Rival", self.city)
        self.driver = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()

        self.store = make_store(self.seller, self.city, "Store A")
        self.rival_store = make_store(self.rival, self.city, "Store B")
        self.tomato = make_product(self.store, "Tomato", "25.00")
        self.rival_product = make_product(self.rival_store, "Rice", "30.00")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def paid_order(self, quantity=2, notes=""):
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.tomato, "quantity": quantity}],
            notes=notes,
        )
        services.mark_order_paid(order)
        return order

    # -- dashboard ---------------------------------------------------------

    def test_dashboard_for_a_seller_with_nothing_yet(self):
        response = self.as_user(self.seller).get("/api/seller/dashboard/")
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["store"]["name"], "Store A")
        self.assertEqual(body["store"]["is_open"], True)
        self.assertEqual(Decimal(body["wallet_balance"]), Decimal("0.00"))
        self.assertEqual(body["today"]["orders"], 0)
        self.assertEqual(Decimal(body["today"]["revenue"]), Decimal("0.00"))

    def test_dashboard_counts_live_and_delivered_orders(self):
        live = self.paid_order(quantity=2)                 # 50 EGP, waiting for accept
        done = self.paid_order(quantity=4)                 # 100 EGP, delivered
        sub = done.sub_orders.get()
        services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(sub, SubOrder.Status.READY)
        delivery = services.assign_driver(done, self.driver)
        services.mark_delivery_delivered(delivery)

        body = self.as_user(self.seller).get("/api/seller/dashboard/").json()
        self.assertEqual(body["today"]["orders"], 2)
        self.assertEqual(body["today"]["live"], 1)
        self.assertEqual(body["today"]["awaiting_accept"], 1)
        self.assertEqual(body["today"]["delivered"], 1)
        self.assertEqual(Decimal(body["today"]["revenue"]), Decimal("100.00"))
        self.assertEqual(Decimal(body["today"]["pending_revenue"]), Decimal("50.00"))
        self.assertEqual(Decimal(body["wallet_balance"]), Decimal("100.00"))

    def test_dashboard_without_a_store_is_empty_not_an_error(self):
        seller = make_user("+201111111130", User.Role.SELLER, "New seller", self.city)
        response = self.as_user(seller).get("/api/seller/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json()["store"])

    def test_dashboard_is_sellers_only(self):
        self.assertEqual(
            self.as_user(self.buyer).get("/api/seller/dashboard/").status_code, 403
        )
        self.assertEqual(
            self.as_user(self.driver).get("/api/seller/dashboard/").status_code, 403
        )
        self.assertEqual(
            self.as_user(self.admin).get("/api/seller/dashboard/").status_code, 200
        )

    # -- sub-order list ----------------------------------------------------

    def test_seller_lists_only_their_own_slices(self):
        mine = self.paid_order(quantity=1)
        services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.rival_product, "quantity": 1}],
        )

        rows = self.as_user(self.seller).get("/api/sub-orders/").json()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["id"], mine.sub_orders.get().id)

        self.assertEqual(
            self.as_user(self.rival).get("/api/sub-orders/").json()[0]["store"],
            self.rival_store.id,
        )
        self.assertEqual(len(self.as_user(self.admin).get("/api/sub-orders/").json()), 2)
        self.assertEqual(
            len(self.as_user(self.buyer).get("/api/sub-orders/").json()), 2
        )

    def test_sub_order_list_carries_the_note_and_the_buyer(self):
        self.paid_order(quantity=1, notes="من غير بصل")
        row = self.as_user(self.seller).get("/api/sub-orders/").json()[0]
        self.assertEqual(row["order_notes"], "من غير بصل")
        self.assertEqual(row["buyer_name"], "Buyer")
        self.assertEqual(row["buyer_phone"], "+201111111111")
        self.assertIsNotNone(row["accept_deadline"])
        self.assertEqual(len(row["items"]), 1)

    def test_sub_order_list_filters_by_status_and_store(self):
        waiting = self.paid_order(quantity=1)
        self.paid_order(quantity=2)

        paid_only = self.as_user(self.seller).get("/api/sub-orders/?status=paid").json()
        self.assertEqual(len(paid_only), 2)

        services.advance_sub_order(
            waiting.sub_orders.get(), SubOrder.Status.ACCEPTED
        )
        accepted = self.as_user(self.seller).get("/api/sub-orders/?status=accepted").json()
        self.assertEqual(len(accepted), 1)
        self.assertEqual(accepted[0]["id"], waiting.sub_orders.get().id)

        by_store = self.as_user(self.admin).get(
            f"/api/sub-orders/?store={self.store.id}"
        ).json()
        self.assertEqual(len(by_store), 2)

    # -- accept and reject through the API --------------------------------

    def test_seller_accepts_then_rejects_nothing_twice(self):
        order = self.paid_order()
        sub_id = order.sub_orders.get().id

        accepted = self.as_user(self.seller).post(
            f"/api/sub-orders/{sub_id}/advance/", {"status": "accepted"}, format="json"
        )
        self.assertEqual(accepted.status_code, 200, accepted.content)
        self.assertEqual(accepted.json()["sub_order"]["status"], "accepted")

        rejected = self.as_user(self.seller).post(
            f"/api/sub-orders/{sub_id}/reject/", {"reason": "خلص"}, format="json"
        )
        self.assertEqual(rejected.status_code, 200, rejected.content)
        self.assertEqual(rejected.json()["sub_order"]["status"], "refunded")

    # -- products ----------------------------------------------------------

    def test_seller_edits_price_and_availability(self):
        response = self.as_user(self.seller).patch(
            f"/api/products/{self.tomato.id}/",
            {"price": "31.50", "is_available": False},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Decimal(response.json()["price"]), Decimal("31.50"))
        self.assertFalse(response.json()["is_available"])
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.price, Decimal("31.50"))

    def test_seller_cannot_edit_another_stores_product(self):
        response = self.as_user(self.rival).patch(
            f"/api/products/{self.tomato.id}/", {"price": "1.00"}, format="json"
        )
        self.assertEqual(response.status_code, 404)
        self.tomato.refresh_from_db()
        self.assertEqual(self.tomato.price, Decimal("25.00"))

    def test_buyer_cannot_touch_products(self):
        response = self.as_user(self.buyer).patch(
            f"/api/products/{self.tomato.id}/", {"price": "1.00"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_seller_adds_a_product_to_their_own_store(self):
        response = self.as_user(self.seller).post(
            "/api/products/new/",
            {"store": self.store.id, "name": "خيار", "price": "22.00", "unit": "kilo"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertTrue(Product.objects.filter(name="خيار").exists())

    # -- store -------------------------------------------------------------

    def test_seller_closes_their_store(self):
        response = self.as_user(self.seller).patch(
            f"/api/stores/{self.store.id}/", {"is_open": False}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertFalse(response.json()["is_open"])
        self.store.refresh_from_db()
        self.assertFalse(self.store.is_open)

    def test_seller_cannot_close_another_store(self):
        response = self.as_user(self.rival).patch(
            f"/api/stores/{self.store.id}/", {"is_open": False}, format="json"
        )
        self.assertEqual(response.status_code, 404)

    def test_admin_can_edit_any_store(self):
        response = self.as_user(self.admin).patch(
            f"/api/stores/{self.store.id}/", {"is_open": False}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)

    def test_expired_accept_deadline_is_visible_to_the_seller(self):
        order = self.paid_order()
        sub = order.sub_orders.get()
        SubOrder.objects.filter(pk=sub.pk).update(
            accept_deadline=timezone.now() + timezone.timedelta(minutes=3)
        )
        row = self.as_user(self.seller).get("/api/sub-orders/").json()[0]
        self.assertIsNotNone(row["accept_deadline"])
