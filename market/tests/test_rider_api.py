"""The rider side of the API: their trips, their money, nobody else's."""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from market import services
from market.models import Delivery, SubOrder, Transaction, User
from market.tests.factories import make_address, make_city, make_product, make_store, make_user


class RiderApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rider = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        self.other_rider = make_user("+201111111117", User.Role.DRIVER, "Other rider", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()

        self.store = make_store(self.seller, self.city, "Store A")
        self.store.address_text = "شارع الجيش"
        self.store.save()
        self.tomato = make_product(self.store, "Tomato", "25.00")
        self.address = make_address(self.buyer, self.city, "١٢ شارع الجمهورية")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def ready_order(self, quantity=2, notes=""):
        """A paid order whose only slice is ready, so a rider can take it."""
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.tomato, "quantity": quantity}],
            address=self.address,
            notes=notes,
        )
        services.mark_order_paid(order)
        services.advance_sub_order(order.sub_orders.get(), SubOrder.Status.ACCEPTED)
        services.advance_sub_order(order.sub_orders.get(), SubOrder.Status.READY)
        return order

    def assigned_delivery(self, quantity=2, notes="", driver=None):
        order = self.ready_order(quantity=quantity, notes=notes)
        return services.assign_driver(order, driver or self.rider)

    # -- dashboard ---------------------------------------------------------

    def test_dashboard_lists_live_trips_with_what_a_rider_needs(self):
        delivery = self.assigned_delivery(quantity=2, notes="الدور التالت")

        body = self.as_user(self.rider).get("/api/rider/dashboard/").json()
        self.assertEqual(len(body["live"]), 1)
        trip = body["live"][0]
        self.assertEqual(trip["id"], delivery.id)
        self.assertEqual(trip["status"], "assigned")
        self.assertEqual(Decimal(trip["fee"]), Decimal("30.00"))
        self.assertEqual(trip["items_count"], 2)
        self.assertEqual(trip["buyer_address"], "١٢ شارع الجمهورية")
        self.assertEqual(trip["notes"], "الدور التالت")
        self.assertEqual(trip["stores"][0]["name"], "Store A")
        self.assertEqual(trip["stores"][0]["address"], "شارع الجيش")
        self.assertEqual(body["today"]["live"], 1)
        self.assertEqual(Decimal(body["today"]["earnings"]), Decimal("0.00"))

    def test_dashboard_shows_earnings_after_delivery(self):
        delivery = self.assigned_delivery()
        services.mark_delivery_picked_up(delivery)
        services.mark_delivery_delivered(delivery)

        body = self.as_user(self.rider).get("/api/rider/dashboard/").json()
        self.assertEqual(body["live"], [])
        self.assertEqual(body["today"]["deliveries"], 1)
        self.assertEqual(Decimal(body["today"]["earnings"]), Decimal("30.00"))
        self.assertEqual(Decimal(body["wallet_balance"]), Decimal("30.00"))
        self.assertEqual(len(body["history"]), 1)
        self.assertEqual(body["history"][0]["status"], "delivered")

    def test_a_rider_never_sees_another_riders_trip(self):
        self.assigned_delivery(driver=self.rider)

        body = self.as_user(self.other_rider).get("/api/rider/dashboard/").json()
        self.assertEqual(body["live"], [])
        self.assertEqual(body["history"], [])
        self.assertEqual(Decimal(body["wallet_balance"]), Decimal("0.00"))

    def test_dashboard_is_riders_only(self):
        for user in (self.buyer, self.seller):
            self.assertEqual(
                self.as_user(user).get("/api/rider/dashboard/").status_code, 403
            )
        self.assertEqual(
            self.as_user(self.admin).get("/api/rider/dashboard/").status_code, 200
        )

    # -- the two actions ---------------------------------------------------

    def test_pickup_then_deliver_moves_the_money(self):
        delivery = self.assigned_delivery(quantity=4)

        picked = self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/pickup/")
        self.assertEqual(picked.status_code, 200, picked.content)
        self.assertEqual(picked.json()["delivery"]["status"], "picked_up")
        self.assertIsNotNone(picked.json()["delivery"]["picked_up_at"])
        self.assertEqual(picked.json()["order"]["status"], "with_driver")

        delivered = self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/deliver/")
        self.assertEqual(delivered.status_code, 200, delivered.content)
        self.assertEqual(delivered.json()["order"]["status"], "delivered")

        self.assertEqual(services.wallet_for(self.rider).balance, Decimal("30.00"))
        self.assertEqual(services.wallet_for(self.seller).balance, Decimal("100.00"))
        self.assertEqual(services.platform_wallet().balance, Decimal("5.00"))

    def test_pickup_twice_is_refused(self):
        delivery = self.assigned_delivery()
        self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/pickup/")
        again = self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/pickup/")
        self.assertEqual(again.status_code, 400)

    def test_another_rider_cannot_touch_the_trip(self):
        delivery = self.assigned_delivery(driver=self.rider)
        client = self.as_user(self.other_rider)
        self.assertEqual(client.get(f"/api/deliveries/{delivery.id}/").status_code, 404)
        self.assertEqual(
            client.post(f"/api/deliveries/{delivery.id}/pickup/").status_code, 404
        )
        self.assertEqual(
            client.post(f"/api/deliveries/{delivery.id}/deliver/").status_code, 404
        )
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.ASSIGNED)

    def test_rider_cannot_pick_up_an_unassigned_delivery(self):
        delivery = Delivery.objects.create(
            order=self.ready_order(), fee=Decimal("30.00")
        )
        response = self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/pickup/")
        self.assertEqual(response.status_code, 404)

    def test_a_delivered_trip_cannot_be_delivered_again(self):
        delivery = self.assigned_delivery()
        services.mark_delivery_picked_up(delivery)
        self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/deliver/")
        again = self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/deliver/")
        self.assertEqual(again.status_code, 400)
        self.assertEqual(services.wallet_for(self.rider).balance, Decimal("30.00"))
        self.assertEqual(
            Transaction.objects.filter(wallet__user=self.rider).count(), 1
        )

    def test_delivery_detail_is_the_rider_view(self):
        delivery = self.assigned_delivery()
        body = self.as_user(self.rider).get(f"/api/deliveries/{delivery.id}/").json()
        self.assertEqual(body["order_id"], delivery.order_id)
        self.assertEqual(body["stores"][0]["name"], "Store A")
        self.assertEqual(body["items_count"], 2)
