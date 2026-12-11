"""Payments through a gateway: the fake one here, Paymob in production.

The whole flow runs with no account and no network: create an intent, take a
signed callback through the real webhook, and pay through the one locked path.
A callback with a bad signature never reaches the ledger, and a repeated one
pays nothing twice.
"""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from market import services
from market.models import (
    Order,
    Payment,
    PaymentWebhookEvent,
    SubOrder,
    Transaction,
    User,
    Wallet,
)
from market.payments import (
    FakeProvider,
    InvalidSignature,
    ProviderNotConfigured,
    fake_sign,
    get_provider,
)
from market.tests.factories import make_city, make_product, make_store, make_user


class PaymentFlowTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()
        self.store = make_store(self.seller, self.city, "Store A")
        self.product = make_product(self.store, "Tomato", "25.00")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def new_order(self, quantity=2):
        return services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.product, "quantity": quantity}],
        )

    def simulate(self, order, outcome="success", event_id=""):
        return self.as_user(self.buyer).post(
            f"/api/payments/fake/simulate/{order.id}/",
            {"outcome": outcome, "event_id": event_id},
            format="json",
        )

    # -- the intent ---------------------------------------------------------

    def test_an_intent_gives_a_reference_and_a_checkout_url(self):
        order = self.new_order()
        response = self.as_user(self.buyer).post(
            f"/api/orders/{order.id}/pay/intent/", {}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["provider"], "fake")
        self.assertTrue(response.data["reference"])
        self.assertIn("/api/payments/fake/checkout/", response.data["checkout_url"])
        self.assertEqual(response.data["amount"], "85.00")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)  # an intent is not a payment

    def test_only_the_buyer_opens_an_intent(self):
        order = self.new_order()
        response = self.as_user(self.seller).post(
            f"/api/orders/{order.id}/pay/intent/", {}, format="json"
        )
        self.assertEqual(response.status_code, 403)

    # -- a good callback ----------------------------------------------------

    def test_a_signed_callback_pays_the_order_once(self):
        order = self.new_order()
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")

        response = self.simulate(order)
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["status"], "paid")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        platform = services.platform_wallet()
        self.assertEqual(platform.balance, order.total)
        self.assertTrue(
            Transaction.objects.filter(reference=f"order:{order.id}:payment").exists()
        )

    # -- the signature ------------------------------------------------------

    def test_an_unsigned_callback_is_refused(self):
        order = self.new_order()
        provider = FakeProvider()
        body, _ = provider.build_callback(order)
        response = APIClient().post(
            "/api/payments/webhook/fake/", data=body, content_type="application/json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("signature", response.data)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertEqual(PaymentWebhookEvent.objects.count(), 0)

    def test_a_wrongly_signed_callback_is_refused(self):
        order = self.new_order()
        provider = FakeProvider()
        body, _ = provider.build_callback(order)
        response = APIClient().post(
            "/api/payments/webhook/fake/",
            data=body,
            content_type="application/json",
            HTTP_X_SOUQ_SIGNATURE="sha256=deadbeef",
        )
        self.assertEqual(response.status_code, 400)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

    def test_the_provider_itself_rejects_a_bad_signature(self):
        order = self.new_order()
        body, _ = FakeProvider().build_callback(order)
        with self.assertRaises(InvalidSignature):
            FakeProvider().verify_and_parse(body, {"X-Souq-Signature": "sha256=nope"})

    # -- the duplicate ------------------------------------------------------

    def test_a_repeated_callback_does_not_pay_twice(self):
        order = self.new_order()
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")

        first = self.simulate(order, event_id="evt-1")
        second = self.simulate(order, event_id="evt-1")
        self.assertEqual(first.data["status"], "paid")
        self.assertEqual(second.data["status"], "duplicate")

        platform = services.platform_wallet()
        self.assertEqual(platform.balance, order.total)
        self.assertEqual(
            Transaction.objects.filter(reference=f"order:{order.id}:payment").count(), 1
        )

    def test_a_second_callback_with_a_new_id_is_still_only_one_payment(self):
        """Even with a fresh event id, a paid order cannot be paid again."""
        order = self.new_order()
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")
        self.simulate(order, event_id="evt-1")
        second = self.simulate(order, event_id="evt-2")
        self.assertEqual(second.data["status"], "already_paid")
        self.assertEqual(services.platform_wallet().balance, order.total)

    # -- a failed payment ---------------------------------------------------

    def test_a_failed_callback_leaves_the_order_unpaid(self):
        order = self.new_order()
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")
        response = self.simulate(order, outcome="failure")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "failed")

        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)
        self.assertEqual(services.platform_wallet().balance, Decimal("0.00"))
        payment = order.payments.latest("id")
        self.assertEqual(payment.status, Payment.Status.FAILED)

    def test_a_failure_then_a_success_still_pays(self):
        order = self.new_order()
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")
        self.simulate(order, outcome="failure")
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")
        response = self.simulate(order)
        self.assertEqual(response.data["status"], "paid")
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)

    # -- refunds ------------------------------------------------------------

    def delivered_order(self):
        order = self.new_order()
        self.as_user(self.buyer).post(f"/api/orders/{order.id}/pay/intent/", {}, format="json")
        self.simulate(order)
        order.refresh_from_db()
        sub = order.sub_orders.get()
        services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(sub, SubOrder.Status.READY)
        rider = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        delivery = services.assign_driver(order, rider)
        services.mark_delivery_picked_up(delivery)
        services.mark_delivery_delivered(delivery)
        order.refresh_from_db()
        return order, rider

    def test_a_refund_reverses_the_split(self):
        order, rider = self.delivered_order()
        store_wallet = services.wallet_for(self.seller)
        rider_wallet = services.wallet_for(rider)
        platform = services.platform_wallet()
        store_before = store_wallet.balance
        rider_before = rider_wallet.balance
        platform_before = platform.balance

        response = self.as_user(self.admin).post(
            f"/api/orders/{order.id}/refund/", {"reason": "طلب رجع"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["provider"], "fake")

        order.refresh_from_db()
        self.assertEqual(order.refunded_total, order.total)
        self.assertFalse(order.payments.filter(status=Payment.Status.PAID).exists())
        self.assertTrue(order.payments.filter(status=Payment.Status.REFUNDED).exists())

        store_wallet.refresh_from_db()
        rider_wallet.refresh_from_db()
        platform.refresh_from_db()
        self.assertEqual(store_wallet.balance, store_before - order.goods_total)
        self.assertEqual(rider_wallet.balance, rider_before - order.delivery_fee)
        self.assertEqual(
            platform.balance, platform_before - order.total + order.goods_total + order.delivery_fee
        )

    def test_a_refund_is_not_given_twice(self):
        order, _ = self.delivered_order()
        self.as_user(self.admin).post(f"/api/orders/{order.id}/refund/", {}, format="json")
        second = self.as_user(self.admin).post(f"/api/orders/{order.id}/refund/", {}, format="json")
        self.assertEqual(second.status_code, 400)

    def test_only_the_platform_refunds(self):
        order, _ = self.delivered_order()
        for user in (self.buyer, self.seller):
            response = self.as_user(user).post(f"/api/orders/{order.id}/refund/", {}, format="json")
            self.assertEqual(response.status_code, 403)

    def test_an_unpaid_order_cannot_be_refunded(self):
        order = self.new_order()
        response = self.as_user(self.admin).post(f"/api/orders/{order.id}/refund/", {}, format="json")
        self.assertEqual(response.status_code, 400)
        self.assertIn("order", response.data)


class ProviderSelectionTests(TestCase):
    def test_the_fake_provider_is_the_default(self):
        self.assertEqual(get_provider().name, "fake")

    @override_settings(PAYMENT_PROVIDER="manual")
    def test_the_manual_provider_is_available(self):
        self.assertEqual(get_provider().name, "manual")

    @override_settings(PAYMENT_PROVIDER="nope")
    def test_an_unknown_provider_fails_loudly(self):
        with self.assertRaises(ProviderNotConfigured):
            get_provider()

    @override_settings(PAYMENT_PROVIDER="paymob")
    def test_paymob_refuses_to_work_without_keys(self):
        provider = get_provider()
        self.assertEqual(provider.name, "paymob")
        city = make_city()
        buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", city)
        seller = make_user("+201111111112", User.Role.SELLER, "Seller", city)
        store = make_store(seller, city, "Store A")
        product = make_product(store, "Tomato", "25.00")
        order = services.create_order(
            buyer=buyer, city=city, lines=[{"product": product, "quantity": 1}]
        )
        with self.assertRaises(ProviderNotConfigured) as caught:
            provider.create_intent(order, "card")
        message = str(caught.exception)
        self.assertIn("PAYMOB_API_KEY", message)
        self.assertIn("PAYMOB_HMAC_SECRET", message)

    @override_settings(PAYMENT_PROVIDER="paymob")
    def test_paymob_never_reaches_the_network_without_keys(self):
        """No key, no call: the webhook check refuses before parsing anything."""
        with self.assertRaises(ProviderNotConfigured):
            get_provider().verify_and_parse(b"{}", {})
