"""Role boundaries: each role sees and touches only its own business."""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from market import services
from market.models import Order, SubOrder, User
from market.tests.factories import make_city, make_product, make_store, make_user


class PermissionTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.other_buyer = make_user("+201111111115", User.Role.BUYER, "Other buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rival = make_user("+201111111116", User.Role.SELLER, "Rival", self.city)
        self.driver = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        self.other_driver = make_user("+201111111117", User.Role.DRIVER, "Other rider", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()

        self.store = make_store(self.seller, self.city, "Store A")
        self.rival_store = make_store(self.rival, self.city, "Store B")
        self.product = make_product(self.store, "Tomato", "25.00")

        self.order = services.create_order(
            buyer=self.buyer, city=self.city, lines=[{"product": self.product, "quantity": 2}]
        )
        services.mark_order_paid(self.order)
        self.sub = self.order.sub_orders.get()

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    # -- orders ------------------------------------------------------------

    def test_seller_cannot_read_another_stores_order(self):
        client = self.as_user(self.rival)
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/").status_code, 404)
        self.assertEqual(client.get("/api/orders/").json(), [])

        client = self.as_user(self.seller)
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/").status_code, 200)
        self.assertEqual(len(client.get("/api/orders/").json()), 1)

    def test_buyer_cannot_read_someone_elses_order(self):
        client = self.as_user(self.other_buyer)
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/").status_code, 404)
        self.assertEqual(client.get("/api/orders/").json(), [])
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/split/").status_code, 404)

    def test_buyer_can_read_their_own_order_and_split(self):
        client = self.as_user(self.buyer)
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/").status_code, 200)
        split = client.get(f"/api/orders/{self.order.id}/split/")
        self.assertEqual(split.status_code, 200)
        self.assertEqual(Decimal(split.json()["store_total"]), Decimal("50.00"))

    def test_seller_can_read_the_order_their_slice_is_in(self):
        client = self.as_user(self.seller)
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/split/").status_code, 200)

    def test_admin_sees_every_order(self):
        client = self.as_user(self.admin)
        self.assertEqual(client.get(f"/api/orders/{self.order.id}/").status_code, 200)
        self.assertEqual(len(client.get("/api/orders/").json()), 1)

    def test_anonymous_gets_401(self):
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)
        self.assertEqual(self.client.post("/api/orders/", {}, format="json").status_code, 401)

    # -- sub-orders --------------------------------------------------------

    def test_seller_cannot_advance_another_stores_slice(self):
        client = self.as_user(self.rival)
        self.assertEqual(
            client.post(
                f"/api/sub-orders/{self.sub.id}/advance/", {"status": "accepted"}, format="json"
            ).status_code,
            404,
        )
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, SubOrder.Status.PAID)

    def test_seller_cannot_reject_another_stores_slice(self):
        client = self.as_user(self.rival)
        response = client.post(f"/api/sub-orders/{self.sub.id}/reject/", {}, format="json")
        self.assertEqual(response.status_code, 404)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.status, SubOrder.Status.PAID)

    def test_seller_advances_their_own_slice(self):
        client = self.as_user(self.seller)
        response = client.post(
            f"/api/sub-orders/{self.sub.id}/advance/", {"status": "accepted"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["sub_order"]["status"], "accepted")

    def test_seller_cannot_push_a_slice_past_ready(self):
        services.advance_sub_order(self.sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(self.sub, SubOrder.Status.READY)
        client = self.as_user(self.seller)
        response = client.post(
            f"/api/sub-orders/{self.sub.id}/advance/", {"status": "with_driver"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_buyer_cannot_advance_a_slice(self):
        client = self.as_user(self.buyer)
        response = client.post(
            f"/api/sub-orders/{self.sub.id}/advance/", {"status": "accepted"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    # -- driver ------------------------------------------------------------

    def test_only_the_assigned_driver_delivers(self):
        services.advance_sub_order(self.sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(self.sub, SubOrder.Status.READY)
        delivery = services.assign_driver(self.order, self.driver)

        client = self.as_user(self.other_driver)
        self.assertEqual(client.get("/api/orders/").json(), [])
        self.assertEqual(
            client.post(f"/api/deliveries/{delivery.id}/deliver/", {}, format="json").status_code,
            404,
        )

        client = self.as_user(self.driver)
        self.assertEqual(len(client.get("/api/orders/").json()), 1)
        response = client.post(f"/api/deliveries/{delivery.id}/deliver/", {}, format="json")
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(response.json()["order"]["status"], "delivered")

    def test_seller_cannot_assign_a_driver(self):
        client = self.as_user(self.seller)
        response = client.post(
            f"/api/orders/{self.order.id}/assign-driver/", {"driver": self.driver.id}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_buyer_cannot_assign_a_driver(self):
        client = self.as_user(self.buyer)
        response = client.post(
            f"/api/orders/{self.order.id}/assign-driver/", {"driver": self.driver.id}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    # -- stores and products ----------------------------------------------

    def test_buyer_cannot_open_a_store(self):
        client = self.as_user(self.buyer)
        response = client.post(
            "/api/stores/", {"city": self.city.id, "name": "Mine"}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    def test_seller_cannot_open_a_store_for_someone_else(self):
        client = self.as_user(self.seller)
        response = client.post(
            "/api/stores/",
            {"city": self.city.id, "name": "Sneaky", "owner": self.rival.id},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("owner", response.json())

    def test_seller_creates_their_own_store(self):
        client = self.as_user(self.seller)
        response = client.post(
            "/api/stores/", {"city": self.city.id, "name": "Second shop"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(response.json()["owner"], self.seller.id)

    def test_seller_cannot_add_a_product_to_another_store(self):
        client = self.as_user(self.rival)
        response = client.post(
            "/api/products/new/",
            {"store": self.store.id, "name": "Intruder", "price": "9.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_seller_product_list_only_shows_their_own(self):
        make_product(self.rival_store, "Rival rice", "30.00")
        client = self.as_user(self.seller)
        names = {p["name"] for p in client.get("/api/products/").json()}
        self.assertEqual(names, {"Tomato"})

    def test_anonymous_product_list_shows_only_available_items(self):
        hidden = make_product(self.store, "Hidden", "10.00")
        hidden.is_available = False
        hidden.save()
        names = {p["name"] for p in self.client.get("/api/products/").json()}
        self.assertEqual(names, {"Tomato"})
