"""End-to-end over HTTP: the four endpoints the first pass needs, plus the rest."""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from market.models import City, Order, Product, Store, SubOrder, User
from market.tests.factories import make_city, make_product, make_store, make_user


class ApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.driver = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)

    def test_create_store(self):
        response = self.client.post(
            "/api/stores/",
            {"owner": self.seller.id, "city": self.city.id, "name": "خضار الأمانة"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(Store.objects.count(), 1)
        self.assertEqual(response.json()["name"], "خضار الأمانة")

    def test_create_store_requires_a_seller(self):
        response = self.client.post(
            "/api/stores/",
            {"owner": self.buyer.id, "city": self.city.id, "name": "Nope"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("owner", response.json())

    def test_list_products_by_city(self):
        store = make_store(self.seller, self.city, "Store A")
        make_product(store, "Tomato", "25.00")
        make_product(store, "Potato", "10.00")
        far = make_city(slug="cairo", name="Cairo")
        far_store = make_store(make_user("+201111111199", User.Role.SELLER), far, "Far")
        make_product(far_store, "Mango", "40.00")

        by_slug = self.client.get("/api/products/", {"city": "shebin"})
        self.assertEqual(by_slug.status_code, 200)
        names = {p["name"] for p in by_slug.json()}
        self.assertEqual(names, {"Tomato", "Potato"})

        by_id = self.client.get("/api/products/", {"city": self.city.id})
        self.assertEqual({p["name"] for p in by_id.json()}, {"Tomato", "Potato"})

        filtered = self.client.get("/api/products/", {"city": "shebin", "q": "tom"})
        self.assertEqual([p["name"] for p in filtered.json()], ["Tomato"])

    def test_create_order_and_walk_it_to_delivered(self):
        store_a = make_store(self.seller, self.city, "Store A")
        seller_b = make_user("+201111111113", User.Role.SELLER, "Seller B", self.city)
        store_b = make_store(seller_b, self.city, "Store B")
        tomato = make_product(store_a, "Tomato", "25.00")
        rice = make_product(store_b, "Rice", "30.00")

        response = self.client.post(
            "/api/orders/",
            {
                "buyer": self.buyer.id,
                "city": self.city.id,
                "items": [
                    {"product": tomato.id, "quantity": 2},
                    {"product": rice.id, "quantity": 4},
                ],
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.content)
        body = response.json()
        order_id = body["id"]
        self.assertEqual(Decimal(body["total"]), Decimal("205.00"))  # 170 goods + 5 + 30
        self.assertEqual(len(body["sub_orders"]), 2)

        paid = self.client.post(f"/api/orders/{order_id}/pay/", {"method": "card"}, format="json")
        self.assertEqual(paid.status_code, 200, paid.content)
        self.assertEqual(paid.json()["status"], "paid")

        for sub in paid.json()["sub_orders"]:
            advanced = self.client.post(
                f"/api/sub-orders/{sub['id']}/advance/", {"status": "accepted"}, format="json"
            )
            self.assertEqual(advanced.status_code, 200, advanced.content)
            advanced = self.client.post(f"/api/sub-orders/{sub['id']}/advance/", format="json")
            self.assertEqual(advanced.status_code, 200, advanced.content)
            self.assertEqual(advanced.json()["sub_order"]["status"], "ready")

        assigned = self.client.post(
            f"/api/orders/{order_id}/assign-driver/", {"driver": self.driver.id}, format="json"
        )
        self.assertEqual(assigned.status_code, 200, assigned.content)
        self.assertEqual(assigned.json()["order"]["status"], "with_driver")

        delivery_id = assigned.json()["delivery"]["id"]
        delivered = self.client.post(f"/api/deliveries/{delivery_id}/deliver/", {}, format="json")
        self.assertEqual(delivered.status_code, 200, delivered.content)
        self.assertEqual(delivered.json()["order"]["status"], "delivered")

        split = self.client.get(f"/api/orders/{order_id}/split/").json()
        self.assertEqual(Decimal(split["store_total"]), Decimal("170.00"))
        self.assertEqual(Decimal(split["rider_total"]), Decimal("30.00"))
        self.assertEqual(Decimal(split["platform_total"]), Decimal("5.00"))

        rated = self.client.post(
            f"/api/orders/{order_id}/rate/",
            {"rater": self.buyer.id, "ratee": self.seller.id, "store": store_a.id, "score": 5},
            format="json",
        )
        self.assertEqual(rated.status_code, 201, rated.content)
        self.assertEqual(rated.json()["order"]["status"], "closed_after_rating")

    def test_four_stores_returns_400(self):
        items = []
        for i in range(4):
            owner = make_user(f"+20100000020{i}", User.Role.SELLER, city=self.city)
            store = make_store(owner, self.city, f"Store {i}")
            items.append({"product": make_product(store, f"item {i}", "10.00").id, "quantity": 1})
        response = self.client.post(
            "/api/orders/",
            {"buyer": self.buyer.id, "city": self.city.id, "items": items},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Order.objects.count(), 0)

    def test_reject_endpoint_refunds_the_slice(self):
        store = make_store(self.seller, self.city, "Store A")
        product = make_product(store, "Tomato", "25.00")
        order = self.client.post(
            "/api/orders/",
            {"buyer": self.buyer.id, "city": self.city.id, "items": [{"product": product.id, "quantity": 2}]},
            format="json",
        ).json()
        self.client.post(f"/api/orders/{order['id']}/pay/", {}, format="json")
        sub_id = order["sub_orders"][0]["id"]
        rejected = self.client.post(
            f"/api/sub-orders/{sub_id}/reject/", {"reason": "out of stock"}, format="json"
        )
        self.assertEqual(rejected.status_code, 200, rejected.content)
        body = rejected.json()
        self.assertEqual(body["sub_order"]["status"], "refunded")
        self.assertEqual(Decimal(body["order"]["refunded_total"]), Decimal("85.00"))
        self.assertEqual(body["order"]["status"], "cancelled")

    def test_invalid_transition_returns_400(self):
        store = make_store(self.seller, self.city, "Store A")
        product = make_product(store, "Tomato", "25.00")
        order = self.client.post(
            "/api/orders/",
            {"buyer": self.buyer.id, "city": self.city.id, "items": [{"product": product.id, "quantity": 1}]},
            format="json",
        ).json()
        sub_id = order["sub_orders"][0]["id"]
        response = self.client.post(
            f"/api/sub-orders/{sub_id}/advance/", {"status": "accepted"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("status", response.json())

    def test_api_root_lists_endpoints(self):
        response = self.client.get("/api/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("orders", response.json())

    def test_cities_endpoint(self):
        response = self.client.get("/api/cities/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()), 1)
