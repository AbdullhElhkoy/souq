"""Money flow: buyer pays the platform, then the split lands in each wallet."""

from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from django.utils import timezone

from market import services
from market.models import Delivery, Order, Payment, Rating, SubOrder, Transaction, User
from market.tests.factories import make_city, make_product, make_store, make_user


class LedgerTests(TestCase):
    """Cart: 80 EGP from Store A + 120 EGP from Store B = 200 goods.
    Buyer pays 235 (200 + 5 platform fee + 30 delivery).
    Expected split: A 80, B 120, rider 30, platform 5.
    """

    def setUp(self):
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller_a = make_user("+201111111112", User.Role.SELLER, "Seller A", self.city)
        self.seller_b = make_user("+201111111113", User.Role.SELLER, "Seller B", self.city)
        self.driver = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        self.store_a = make_store(self.seller_a, self.city, "Store A")
        self.store_b = make_store(self.seller_b, self.city, "Store B")
        self.order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[
                {"product": make_product(self.store_a, "Tomato", "25.00"), "quantity": 2},
                {"product": make_product(self.store_a, "Potato", "10.00"), "quantity": 3},
                {"product": make_product(self.store_b, "Rice", "30.00"), "quantity": 4},
            ],
        )

    def sub(self, store):
        return self.order.sub_orders.get(store=store)

    def run_to_delivered(self):
        services.mark_order_paid(self.order)
        for store in (self.store_a, self.store_b):
            services.advance_sub_order(self.sub(store), SubOrder.Status.ACCEPTED)
            services.advance_sub_order(self.sub(store), SubOrder.Status.READY)
        delivery = services.assign_driver(self.order, self.driver)
        services.mark_delivery_delivered(delivery)
        self.order.refresh_from_db()
        return delivery

    def balance(self, user):
        return services.wallet_for(user).balance

    # -- happy path ---------------------------------------------------------

    def test_payment_lands_in_the_platform_account(self):
        services.mark_order_paid(self.order)
        self.order.refresh_from_db()

        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(services.platform_wallet().balance, Decimal("235.00"))
        self.assertTrue(self.order.payments.filter(status=Payment.Status.PAID).exists())
        self.assertEqual(self.sub(self.store_a).status, SubOrder.Status.PAID)
        self.assertIsNotNone(self.order.paid_at)

    def test_split_after_delivery_credits_every_party(self):
        self.run_to_delivered()

        self.assertEqual(self.order.status, Order.Status.DELIVERED)
        self.assertEqual(self.balance(self.seller_a), Decimal("80.00"))
        self.assertEqual(self.balance(self.seller_b), Decimal("120.00"))
        self.assertEqual(self.balance(self.driver), Decimal("30.00"))
        self.assertEqual(self.balance(services.platform_user()), Decimal("5.00"))

        split = services.order_split(self.order)
        self.assertEqual(split["store_total"], Decimal("200.00"))
        self.assertEqual(split["rider_total"], Decimal("30.00"))
        self.assertEqual(split["platform_total"], Decimal("5.00"))
        self.assertEqual(split["total"], self.order.total)

    def test_every_movement_is_a_ledger_row(self):
        self.run_to_delivered()
        kinds = set(Transaction.objects.values_list("kind", flat=True))
        self.assertEqual(
            kinds,
            {
                Transaction.Kind.ORDER_PAYMENT,
                Transaction.Kind.STORE_EARNING,
                Transaction.Kind.RIDER_EARNING,
            },
        )
        # every pound inside the system came from the buyer, and the ledger adds up
        net = sum(
            (t.amount if t.direction == Transaction.Direction.CREDIT else -t.amount)
            for t in Transaction.objects.all()
        )
        self.assertEqual(net, self.order.total)
        held = sum(
            (t.amount if t.direction == Transaction.Direction.CREDIT else -t.amount)
            for t in Transaction.objects.filter(wallet__user=services.platform_user())
        )
        self.assertEqual(held, self.order.platform_fee)

    def test_releasing_twice_does_not_double_pay(self):
        self.run_to_delivered()
        delivery = Delivery.objects.get(order=self.order)
        services.release_store_earning(self.sub(self.store_a))
        services.release_rider_earning(delivery)
        self.assertEqual(self.balance(self.seller_a), Decimal("80.00"))
        self.assertEqual(self.balance(self.driver), Decimal("30.00"))

    def test_order_closes_after_rating(self):
        self.run_to_delivered()
        Rating.objects.create(
            order=self.order, rater=self.buyer, ratee=self.seller_a, store=self.store_a, score=5
        )
        services.close_order_after_rating(self.order)
        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.CLOSED_AFTER_RATING)
        self.assertTrue(all(s.status == SubOrder.Status.CLOSED_AFTER_RATING for s in self.order.sub_orders.all()))

    def test_cannot_close_without_a_rating(self):
        self.run_to_delivered()
        with self.assertRaises(ValidationError):
            services.close_order_after_rating(self.order)

    # -- rejection ---------------------------------------------------------

    def test_one_store_rejecting_refunds_that_slice_only(self):
        services.mark_order_paid(self.order)
        services.reject_sub_order(self.sub(self.store_b), "out of stock")
        self.order.refresh_from_db()

        refunded = self.sub(self.store_b)
        self.assertEqual(refunded.status, SubOrder.Status.REFUNDED)
        self.assertEqual(refunded.refunded_amount, Decimal("120.00"))
        self.assertEqual(self.order.refunded_total, Decimal("120.00"))
        self.assertEqual(self.order.net_total, Decimal("115.00"))
        self.assertEqual(self.order.status, Order.Status.PAID, "the rest of the order carries on")
        self.assertEqual(self.sub(self.store_a).status, SubOrder.Status.PAID)

        # the surviving store and the rider still get paid, platform keeps its fee
        services.advance_sub_order(self.sub(self.store_a), SubOrder.Status.ACCEPTED)
        services.advance_sub_order(self.sub(self.store_a), SubOrder.Status.READY)
        delivery = services.assign_driver(self.order, self.driver)
        services.mark_delivery_delivered(delivery)

        self.assertEqual(self.balance(self.seller_a), Decimal("80.00"))
        self.assertEqual(self.balance(self.seller_b), Decimal("0.00"))
        self.assertEqual(self.balance(self.driver), Decimal("30.00"))
        self.assertEqual(self.balance(services.platform_user()), Decimal("5.00"))

        split = services.order_split(self.order)
        self.assertEqual(split["store_total"], Decimal("80.00"))
        self.assertEqual(split["total"], self.order.net_total)

    def test_all_stores_rejecting_cancels_and_refunds_everything(self):
        services.mark_order_paid(self.order)
        services.reject_sub_order(self.sub(self.store_a), "closed")
        services.reject_sub_order(self.sub(self.store_b), "closed")
        self.order.refresh_from_db()

        self.assertEqual(self.order.status, Order.Status.CANCELLED)
        self.assertEqual(self.order.refunded_total, Decimal("235.00"))
        self.assertEqual(self.order.net_total, Decimal("0.00"))
        self.assertEqual(self.balance(services.platform_user()), Decimal("0.00"))
        split = services.order_split(self.order)
        self.assertEqual(split["total"], Decimal("0.00"))

    def test_rejection_after_delivery_is_refused(self):
        self.run_to_delivered()
        with self.assertRaises(ValidationError):
            services.reject_sub_order(self.sub(self.store_a), "too late")

    def test_rejecting_before_payment_moves_no_money(self):
        services.reject_sub_order(self.sub(self.store_b), "closed")
        self.order.refresh_from_db()
        self.assertEqual(self.order.refunded_total, Decimal("0.00"))
        self.assertEqual(self.sub(self.store_b).refunded_amount, Decimal("0.00"))
        self.assertFalse(Transaction.objects.exists())

    # -- timeouts and state machine ---------------------------------------

    def test_store_that_times_out_is_refunded(self):
        services.mark_order_paid(self.order)
        SubOrder.objects.filter(pk=self.sub(self.store_b).pk).update(
            accept_deadline=timezone.now() - timedelta(minutes=1)
        )
        expired = services.expire_stale_sub_orders()
        self.assertEqual(expired, 1)
        self.order.refresh_from_db()
        self.assertEqual(self.sub(self.store_b).status, SubOrder.Status.REFUNDED)
        self.assertEqual(self.order.refunded_total, Decimal("120.00"))
        self.assertEqual(self.sub(self.store_a).status, SubOrder.Status.PAID)

    def test_cannot_skip_a_state(self):
        services.mark_order_paid(self.order)
        with self.assertRaises(ValidationError):
            services.set_sub_order_status(self.sub(self.store_a), SubOrder.Status.READY)
        with self.assertRaises(ValidationError):
            services.set_sub_order_status(self.sub(self.store_a), SubOrder.Status.DELIVERED)

    def test_cannot_accept_before_payment(self):
        with self.assertRaises(ValidationError):
            services.set_sub_order_status(self.sub(self.store_a), SubOrder.Status.ACCEPTED)

    def test_cannot_pay_twice(self):
        services.mark_order_paid(self.order)
        with self.assertRaises(ValidationError):
            services.mark_order_paid(self.order)
        self.assertEqual(services.platform_wallet().balance, Decimal("235.00"))

    def test_driver_cannot_be_assigned_until_stores_are_ready(self):
        services.mark_order_paid(self.order)
        services.advance_sub_order(self.sub(self.store_a), SubOrder.Status.ACCEPTED)
        with self.assertRaises(ValidationError):
            services.assign_driver(self.order, self.driver)

    def test_settlement_clears_the_wallet(self):
        self.run_to_delivered()
        settlement = services.settle_wallet(self.seller_a)
        self.assertEqual(settlement.amount, Decimal("80.00"))
        self.assertEqual(self.balance(self.seller_a), Decimal("0.00"))
        with self.assertRaises(ValidationError):
            services.settle_wallet(self.seller_a)
