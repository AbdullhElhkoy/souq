"""The background jobs: wired to Celery, and still doing the right thing.

The schedule is checked here too, because a job nobody fires is the same as no
job at all.
"""

from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.test import TestCase
from django.utils import timezone

from config.celery import app as celery_app
from market import services, tasks
from market.models import PhoneOTP, Settlement, SubOrder, User
from market.tests.factories import (
    make_address,
    make_city,
    make_product,
    make_store,
    make_user,
)


class CeleryWiringTests(TestCase):
    def test_every_scheduled_job_is_a_task_the_worker_can_find(self):
        for key, entry in settings.CELERY_BEAT_SCHEDULE.items():
            self.assertIn(
                entry["task"],
                celery_app.tasks,
                f"{key} is scheduled but no task answers to {entry['task']}",
            )

    def test_the_schedule_covers_the_five_jobs(self):
        names = {entry["task"] for entry in settings.CELERY_BEAT_SCHEDULE.values()}
        self.assertEqual(
            names,
            {
                "market.dispatch_riders",
                "market.expire_sub_orders",
                "market.purge_otps",
                "market.purge_verification_documents",
                "market.prepare_settlements",
            },
        )

    def test_dispatch_and_expiry_run_every_minute(self):
        # an offer lives two minutes and a store has fifteen: both need a tick
        # that is much shorter than the window they police
        for key in ("dispatch-riders", "expire-sub-orders"):
            self.assertEqual(settings.CELERY_BEAT_SCHEDULE[key]["schedule"], 60.0)

    def test_the_timezone_is_the_business_timezone(self):
        self.assertEqual(celery_app.conf.timezone, settings.TIME_ZONE)


class TaskTests(TestCase):
    def setUp(self):
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rider = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        self.store = make_store(self.seller, self.city, "Store A")
        self.tomato = make_product(self.store, "Tomato", "25.00")
        self.address = make_address(self.buyer, self.city, "١٢ شارع الجمهورية")

    def ready_order(self):
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.tomato, "quantity": 2}],
            address=self.address,
        )
        services.mark_order_paid(order)
        sub = order.sub_orders.get()
        services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(sub, SubOrder.Status.READY)
        order.refresh_from_db()
        return order

    def test_dispatch_riders_offers_the_trip(self):
        order = self.ready_order()
        result = tasks.dispatch_riders.run()
        self.assertEqual(result["started"], 1)
        delivery = order.delivery
        self.assertIsNotNone(services.live_offer_for(delivery))
        self.assertEqual(services.live_offer_for(delivery).driver_id, self.rider.id)

    def test_expire_sub_orders_refunds_a_store_that_never_answered(self):
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.tomato, "quantity": 2}],
            address=self.address,
        )
        services.mark_order_paid(order)
        sub = order.sub_orders.get()
        sub.accept_deadline = timezone.now() - timedelta(minutes=1)
        sub.save(update_fields=["accept_deadline"])

        result = tasks.expire_sub_orders.run()
        sub.refresh_from_db()
        self.assertEqual(result["expired"], 1)
        self.assertEqual(sub.status, SubOrder.Status.REFUNDED)

    def test_purge_otps_keeps_the_fresh_codes(self):
        expires = timezone.now() + timedelta(minutes=5)
        old = PhoneOTP.objects.create(
            phone="+201000000777", code_hash="x", expires_at=expires
        )
        PhoneOTP.objects.filter(pk=old.pk).update(
            created_at=timezone.now() - timedelta(days=3)
        )
        fresh = PhoneOTP.objects.create(
            phone="+201000000778", code_hash="y", expires_at=expires
        )

        result = tasks.purge_otps.run()
        self.assertGreaterEqual(result["deleted"], 1)
        self.assertFalse(PhoneOTP.objects.filter(pk=old.pk).exists())
        self.assertTrue(PhoneOTP.objects.filter(pk=fresh.pk).exists())

    def test_prepare_settlements_opens_the_list_without_paying_anybody(self):
        services.wallet_for(self.rider).credit(
            Decimal("60.00"), services.Transaction.Kind.RIDER_EARNING, note="trip"
        )
        result = tasks.prepare_settlements.run()
        self.assertEqual(result["opened"], 1)

        settlement = Settlement.objects.get(payee=self.rider)
        self.assertEqual(settlement.status, Settlement.Status.PENDING)
        self.assertEqual(settlement.amount, Decimal("60.00"))
        self.assertIsNone(settlement.paid_at)
        # the money has not moved: the wallet still holds it
        self.assertEqual(services.wallet_for(self.rider).balance, Decimal("60.00"))

        # a second run does not open a duplicate
        again = tasks.prepare_settlements.run()
        self.assertEqual(again["opened"], 0)
        self.assertEqual(Settlement.objects.filter(payee=self.rider).count(), 1)

    def test_a_small_wallet_waits_for_the_next_week(self):
        services.wallet_for(self.rider).credit(
            Decimal("20.00"), services.Transaction.Kind.RIDER_EARNING, note="trip"
        )
        result = tasks.prepare_settlements.run()
        self.assertEqual(result["opened"], 0)
        self.assertFalse(Settlement.objects.exists())
