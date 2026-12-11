"""Money safety: no double payment, no lost update, no double ledger row,
no negative wallet.

These use real transactions and real threads (TransactionTestCase), because the
guarantees live in the database, not in Python.
"""

import threading
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import OperationalError, connections
from django.test import TestCase, TransactionTestCase, override_settings

from market import services
from market.models import Order, Payment, Transaction, User, Wallet
from market.tests.factories import make_city, make_product, make_store, make_user


def _retry_on_lock(fn, attempts=5):
    """SQLite serialises writers and raises 'database is locked'; a real server
    retries too, so the test retries instead of failing on the lock itself."""
    for attempt in range(attempts):
        try:
            return fn()
        except OperationalError:
            if attempt == attempts - 1:
                raise
            connections.close_all()


class DoublePaymentTests(TransactionTestCase):
    reset_sequences = True

    def setUp(self):
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.store = make_store(self.seller, self.city, "Store A")
        self.product = make_product(self.store, "Tomato", "25.00")
        self.order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.product, "quantity": 4}],
        )

    def test_a_stale_order_object_cannot_pay_twice(self):
        """The deterministic shape of the double-payment bug.

        Two payment callbacks each hold their own Order instance loaded before
        either wrote. The second one is stale by the time it runs. Old code
        trusted that instance and credited the platform again; the new code
        re-reads the row under a lock and refuses.
        """
        stale = Order.objects.get(pk=self.order.pk)
        services.mark_order_paid(self.order)          # first callback wins
        with self.assertRaises(ValidationError):
            services.mark_order_paid(stale)           # second one is out of date

        self.order.refresh_from_db()
        self.assertEqual(
            self.order.payments.filter(status=Payment.Status.PAID).count(), 1
        )
        self.assertEqual(
            Transaction.objects.filter(kind=Transaction.Kind.ORDER_PAYMENT).count(), 1
        )
        self.assertEqual(services.platform_wallet().balance, Decimal("135.00"))

    def test_two_payments_at_once_credit_the_platform_once(self):
        results = []
        barrier = threading.Barrier(2)

        def pay():
            try:
                barrier.wait(timeout=10)
                _retry_on_lock(lambda: services.mark_order_paid(self.order))
                results.append("paid")
            except Exception as exc:  # noqa: BLE001 - record what happened
                results.append(type(exc).__name__)
            finally:
                connections.close_all()

        threads = [threading.Thread(target=pay) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        self.order.refresh_from_db()
        self.assertEqual(self.order.status, Order.Status.PAID)
        self.assertEqual(
            self.order.payments.filter(status=Payment.Status.PAID).count(), 1
        )
        self.assertEqual(
            Transaction.objects.filter(kind=Transaction.Kind.ORDER_PAYMENT).count(), 1
        )
        self.assertEqual(services.platform_wallet().balance, Decimal("135.00"))

    def test_duplicate_ledger_reference_cannot_be_written(self):
        wallet = services.platform_wallet()
        wallet.credit(
            Decimal("10.00"), Transaction.Kind.ADJUSTMENT, reference="dup:1"
        )
        with self.assertRaises(Exception) as ctx:
            wallet.credit(
                Decimal("10.00"), Transaction.Kind.ADJUSTMENT, reference="dup:1"
            )
        self.assertIn("UNIQUE", str(ctx.exception).upper())
        self.assertEqual(services.platform_wallet().balance, Decimal("10.00"))


class WalletConcurrencyTests(TransactionTestCase):
    def test_two_stale_wallet_instances_do_not_lose_an_update(self):
        """The deterministic shape of the lost-update bug.

        Two code paths each loaded the wallet before either wrote. Old code read
        the balance off its own copy and wrote it back, so the second write
        overwrote the first; the new code moves the balance with an F()
        expression inside a row lock.
        """
        rider = make_user("+201111111118", User.Role.DRIVER, "Rider two")
        wallet = services.wallet_for(rider)
        first = Wallet.objects.get(pk=wallet.pk)
        second = Wallet.objects.get(pk=wallet.pk)

        first.credit(Decimal("30.00"), Transaction.Kind.ADJUSTMENT, reference="one")
        second.credit(Decimal("30.00"), Transaction.Kind.ADJUSTMENT, reference="two")

        wallet.refresh_from_db()
        self.assertEqual(wallet.balance, Decimal("60.00"))
        self.assertEqual(wallet.transactions.count(), 2)

    reset_sequences = True

    def test_two_credits_to_the_same_wallet_do_not_lose_an_update(self):
        rider = make_user("+201111111114", User.Role.DRIVER, "Rider")
        wallet = services.wallet_for(rider)
        barrier = threading.Barrier(2)

        def credit(amount, tag):
            try:
                barrier.wait(timeout=10)
                _retry_on_lock(
                    lambda: Wallet.objects.get(pk=wallet.pk).credit(
                        Decimal(amount),
                        Transaction.Kind.ADJUSTMENT,
                        reference=f"conc:{tag}",
                    )
                )
            except Exception:  # noqa: BLE001
                pass
            finally:
                connections.close_all()

        threads = [
            threading.Thread(target=credit, args=("30.00", "a")),
            threading.Thread(target=credit, args=("30.00", "b")),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=30)

        wallet.refresh_from_db()
        self.assertEqual(wallet.balance, Decimal("60.00"))
        self.assertEqual(wallet.transactions.count(), 2)


class WalletSafetyTests(TestCase):
    def setUp(self):
        self.user = make_user("+201111111114", User.Role.DRIVER, "Rider")
        self.wallet = services.wallet_for(self.user)

    def test_debit_below_zero_is_refused(self):
        self.wallet.credit(
            Decimal("10.00"), Transaction.Kind.ADJUSTMENT, reference="seed"
        )
        with self.assertRaises(ValidationError) as ctx:
            self.wallet.debit(
                Decimal("11.00"), Transaction.Kind.PAYOUT, reference="too-much"
            )
        self.assertIn("cannot be debited", str(ctx.exception))
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, Decimal("10.00"))
        self.assertEqual(self.wallet.transactions.count(), 1)

    def test_a_debit_of_exactly_the_balance_is_allowed(self):
        self.wallet.credit(
            Decimal("10.00"), Transaction.Kind.ADJUSTMENT, reference="seed"
        )
        self.wallet.debit(
            Decimal("10.00"), Transaction.Kind.PAYOUT, reference="all-of-it"
        )
        self.wallet.refresh_from_db()
        self.assertEqual(self.wallet.balance, Decimal("0.00"))

    def test_the_ledger_row_records_the_balance_after(self):
        self.wallet.credit(
            Decimal("30.00"), Transaction.Kind.RIDER_EARNING, reference="one"
        )
        self.wallet.credit(
            Decimal("30.00"), Transaction.Kind.RIDER_EARNING, reference="two"
        )
        balances = list(
            self.wallet.transactions.order_by("id").values_list(
                "balance_after", flat=True
            )
        )
        self.assertEqual(balances, [Decimal("30.00"), Decimal("60.00")])


class PaymentMethodTests(TestCase):
    def setUp(self):
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.store = make_store(self.seller, self.city, "Store A")
        self.product = make_product(self.store, "Tomato", "25.00")

    def _order(self, **kwargs):
        return services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.product, "quantity": 2}],
            **kwargs,
        )

    def test_online_is_the_default(self):
        order = self._order()
        self.assertEqual(order.payments.first().method, Payment.Method.CARD)
        services.mark_order_paid(order)
        self.assertEqual(
            order.payments.filter(status=Payment.Status.PAID).first().method,
            Payment.Method.CARD,
        )

    def test_cash_is_refused_by_default(self):
        order = self._order()
        with self.assertRaises(ValidationError) as ctx:
            services.mark_order_paid(order, method=Payment.Method.CASH)
        self.assertIn("not accepted", str(ctx.exception))
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.NEW)

    def test_cash_cannot_even_be_asked_for_at_order_time(self):
        with self.assertRaises(ValidationError):
            self._order(method=Payment.Method.CASH)

    @override_settings(ALLOW_CASH_ON_DELIVERY=True)
    def test_cash_works_when_a_pilot_switches_it_on(self):
        order = self._order(method=Payment.Method.CASH)
        services.mark_order_paid(order)
        order.refresh_from_db()
        self.assertEqual(order.status, Order.Status.PAID)
        self.assertEqual(
            order.payments.filter(status=Payment.Status.PAID).first().method,
            Payment.Method.CASH,
        )

    def test_the_api_publishes_the_methods_it_accepts(self):
        body = self.client.get("/api/payment-methods/").json()
        self.assertEqual(body["default"], "card")
        self.assertNotIn("cash", body["methods"])
        self.assertIn("card", body["methods"])

    @override_settings(ALLOW_CASH_ON_DELIVERY=True)
    def test_the_api_publishes_cash_when_it_is_on(self):
        body = self.client.get("/api/payment-methods/").json()
        self.assertIn("cash", body["methods"])
