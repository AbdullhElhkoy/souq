"""Verification: who may trade, what was checked, and what the app shows.

A store or a rider starts `pending`. The platform team records the checks it
made (commercial register and shop visit for a store, police clearance for a
rider), the seller or rider accepts their terms, and only then can an admin
verify them. Nothing here stores a document: only the reference, the date and
the expiry.
"""

from datetime import date, timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from market import services
from market.models import (
    Delivery,
    Policy,
    Product,
    Store,
    SubOrder,
    User,
    VerificationCheck,
    VerificationStatus,
)
from market.tests.factories import make_city, make_product, make_store, make_user


class VerificationApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        # a rider who has not been reviewed yet
        self.rider = make_user(
            "+201111111114", User.Role.DRIVER, "Rider", self.city, verified=False
        )
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()

        # a store that has not been reviewed yet
        self.store = make_store(self.seller, self.city, "New store", verified=False)
        self.tomato = make_product(self.store, "Tomato", "25.00")
        self.seller_terms = Policy.objects.get(slug="terms-sellers")
        self.rider_terms = Policy.objects.get(slug="terms-riders")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    # -- defaults -----------------------------------------------------------

    def test_a_new_store_starts_pending(self):
        self.assertEqual(self.store.verification_status, VerificationStatus.PENDING)
        self.assertIsNone(self.store.verified_at)

    def test_a_new_rider_has_no_clearance_and_is_pending(self):
        profile = services.driver_profile_for(self.rider, create=False)
        self.assertIsNotNone(profile)
        self.assertEqual(profile.verification_status, VerificationStatus.PENDING)
        self.assertFalse(services.driver_is_verified(self.rider))

    # -- an unverified store cannot trade -----------------------------------

    def test_an_unverified_store_cannot_publish_a_product(self):
        response = self.as_user(self.seller).post(
            "/api/products/new/",
            {"store": self.store.id, "name": "خيار", "price": "22.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("store", response.data)
        self.assertIn("تحت المراجعة", str(response.data["store"]))

    def test_an_unverified_store_cannot_accept_an_order(self):
        """No order can even be built against a store that is still in review."""
        with self.assertRaises(ValidationError) as caught:
            services.create_order(
                buyer=self.buyer,
                city=self.city,
                lines=[{"product": self.tomato, "quantity": 1}],
            )
        self.assertIn("تحت المراجعة", str(caught.exception))
        self.assertEqual(self.buyer.orders.count(), 0)

    def test_a_store_that_loses_verification_cannot_advance_to_accepted(self):
        """Even with an order already in flight, a de-verified store is stopped."""
        services.accept_policy(self.seller, self.seller_terms)
        for kind, reference in (
            (VerificationCheck.Kind.COMMERCIAL_REGISTER, "CR-1"),
            (VerificationCheck.Kind.SHOP_VISIT, "V-1"),
        ):
            services.record_verification_check(kind, reference, store=self.store)
        services.set_store_verification(self.store, VerificationStatus.VERIFIED)
        self.store.refresh_from_db()

        order = services.create_order(
            buyer=self.buyer, city=self.city, lines=[{"product": self.tomato, "quantity": 1}]
        )
        services.mark_order_paid(order)
        sub = order.sub_orders.get()

        # the platform pulls the store back to review after the order was placed
        services.set_store_verification(self.store, VerificationStatus.PENDING)
        with self.assertRaises(ValidationError):
            services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
        sub.refresh_from_db()
        self.assertEqual(sub.status, SubOrder.Status.PAID)

    def test_an_unverified_store_is_invisible_to_buyers(self):
        response = APIClient().get("/api/stores/", {"city": self.city.slug})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data, [])
        response = APIClient().get("/api/products/", {"city": self.city.slug})
        self.assertEqual(response.data, [])

    # -- an unverified rider cannot work ------------------------------------

    def verified_store_with_ready_order(self):
        store = make_store(self.seller, self.city, "Store A")
        product = make_product(store, "Tomato", "25.00")
        order = services.create_order(
            buyer=self.buyer, city=self.city, lines=[{"product": product, "quantity": 1}]
        )
        services.mark_order_paid(order)
        services.advance_sub_order(order.sub_orders.get(), SubOrder.Status.ACCEPTED)
        services.advance_sub_order(order.sub_orders.get(), SubOrder.Status.READY)
        return order

    def test_an_unverified_rider_cannot_be_assigned(self):
        order = self.verified_store_with_ready_order()
        response = self.as_user(self.admin).post(
            f"/api/orders/{order.id}/assign-driver/", {"driver": self.rider.id}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("driver", response.data)
        self.assertFalse(Delivery.objects.filter(order=order, driver=self.rider).exists())

    def test_an_unverified_rider_cannot_pick_up(self):
        """A rider verified at assignment, then rejected, cannot collect."""
        order = self.verified_store_with_ready_order()
        services.accept_policy(self.rider, self.rider_terms)
        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE,
            "PC-2026-0001",
            driver=self.rider,
            checked_at=date(2026, 1, 5),
        )
        services.set_driver_verification(self.rider, VerificationStatus.VERIFIED)
        delivery = services.assign_driver(order, self.rider)

        # then the clearance turns out to be bad and the platform rejects them
        services.set_driver_verification(self.rider, VerificationStatus.REJECTED, "انتهى الفيش")
        response = self.as_user(self.rider).post(f"/api/deliveries/{delivery.id}/pickup/")
        self.assertEqual(response.status_code, 400)
        delivery.refresh_from_db()
        self.assertEqual(delivery.status, Delivery.Status.ASSIGNED)

    # -- the review itself --------------------------------------------------

    def test_verifying_a_store_needs_the_terms_accepted(self):
        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("policies", response.data)
        self.store.refresh_from_db()
        self.assertEqual(self.store.verification_status, VerificationStatus.PENDING)

    def test_verifying_a_store_needs_the_two_checks(self):
        services.accept_policy(self.seller, self.seller_terms)
        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("checks", response.data)
        self.assertIn("Commercial register", str(response.data["checks"]))
        self.assertIn("Shop visit", str(response.data["checks"]))

    def test_a_store_without_its_contracting_details_cannot_be_verified(self):
        """The buyer has to see who they are contracting with, so we insist."""
        services.accept_policy(self.seller, self.seller_terms)
        for kind, reference in (
            (VerificationCheck.Kind.COMMERCIAL_REGISTER, "CR-1"),
            (VerificationCheck.Kind.SHOP_VISIT, "V-1"),
        ):
            services.record_verification_check(kind, reference, store=self.store)
        self.store.tax_card_no = ""
        self.store.email = ""
        self.store.save(update_fields=["tax_card_no", "email"])

        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("البطاقة الضريبية", str(response.data["store"]))
        self.assertIn("إيميل", str(response.data["store"]))

    def test_the_public_store_page_shows_who_the_seller_is(self):
        store = make_store(self.seller, self.city, "Shop with papers")
        response = self.as_user(self.buyer).get(f"/api/stores/{store.id}/")
        self.assertEqual(response.status_code, 200)
        for field in (
            "phone",
            "email",
            "address_text",
            "commercial_register_no",
            "tax_card_no",
        ):
            self.assertTrue(response.data[field], field)

    def test_a_full_store_review_verifies_and_records_who_and_when(self):
        services.accept_policy(self.seller, self.seller_terms)
        for kind, reference in (
            (VerificationCheck.Kind.COMMERCIAL_REGISTER, "CR-2026-0042"),
            (VerificationCheck.Kind.SHOP_VISIT, "VISIT-2026-0007"),
        ):
            response = self.as_user(self.admin).post(
                "/api/admin/checks/",
                {"store": self.store.id, "kind": kind, "reference": reference},
                format="json",
            )
            self.assertEqual(response.status_code, 201, response.data)

        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.store.refresh_from_db()
        self.assertEqual(self.store.verification_status, VerificationStatus.VERIFIED)
        self.assertIsNotNone(self.store.verified_at)
        self.assertEqual(self.store.verified_by_id, self.admin.id)

        # and now the store trades
        response = self.as_user(self.seller).post(
            "/api/products/new/",
            {"store": self.store.id, "name": "خيار", "price": "22.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_rejecting_a_store_keeps_the_reason_for_the_seller(self):
        response = self.as_user(self.admin).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "rejected", "reason": "صورة المحل مش واضحة، راجع فريق الدعم"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        self.store.refresh_from_db()
        self.assertEqual(self.store.verification_status, VerificationStatus.REJECTED)

        response = self.as_user(self.seller).get("/api/verification/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["status"], "rejected")
        self.assertIn("مش واضحة", response.data["reason"])
        self.assertEqual(
            {row["slug"] for row in response.data["policies"]}, {"terms-sellers"}
        )

    def test_verifying_a_rider_needs_terms_and_clearance(self):
        response = self.as_user(self.admin).post(
            f"/api/admin/drivers/{self.rider.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("policies", response.data)

        services.accept_policy(self.rider, self.rider_terms)
        response = self.as_user(self.admin).post(
            f"/api/admin/drivers/{self.rider.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("checks", response.data)

        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE,
            "PC-2026-0009",
            driver=self.rider,
            checked_at=date(2026, 1, 5),
            expires_at=date(2027, 1, 5),
        )
        response = self.as_user(self.admin).post(
            f"/api/admin/drivers/{self.rider.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["verification_status"], "verified")
        self.assertTrue(services.driver_is_verified(self.rider))

    def test_a_check_needs_a_reference(self):
        response = self.as_user(self.admin).post(
            "/api/admin/checks/",
            {"driver": self.rider.id, "kind": "police_clearance", "reference": ""},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("reference", response.data)

    def test_a_shop_visit_cannot_be_recorded_against_a_rider(self):
        response = self.as_user(self.admin).post(
            "/api/admin/checks/",
            {"driver": self.rider.id, "kind": "shop_visit", "reference": "X-1"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("kind", response.data)

    def test_an_expired_check_blocks_verification_and_shows_in_the_app(self):
        services.accept_policy(self.rider, self.rider_terms)
        yesterday = date.today() - timedelta(days=1)
        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE,
            "PC-OLD-0001",
            driver=self.rider,
            checked_at=yesterday - timedelta(days=365),
            expires_at=yesterday,
        )
        response = self.as_user(self.admin).post(
            f"/api/admin/drivers/{self.rider.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("منتهي", str(response.data["checks"]))

        payload = self.as_user(self.rider).get("/api/verification/").data
        self.assertEqual(payload["checks"][0]["kind"], "police_clearance")
        self.assertTrue(payload["checks"][0]["expired"])
        self.assertEqual(len(payload["expiring"]), 1)

    def test_a_clearance_expiring_soon_is_flagged(self):
        services.accept_policy(self.rider, self.rider_terms)
        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE,
            "PC-2026-0011",
            driver=self.rider,
            checked_at=date.today(),
            expires_at=date.today() + timedelta(days=10),
        )
        services.set_driver_verification(self.rider, VerificationStatus.VERIFIED)

        payload = self.as_user(self.rider).get("/api/verification/").data
        self.assertEqual(payload["status"], "verified")
        self.assertEqual(len(payload["expiring"]), 1)
        self.assertTrue(payload["expiring"][0]["expiring_soon"])
        self.assertEqual(payload["expiring"][0]["days_left"], 10)

    def test_the_rider_dashboard_carries_the_verification_state(self):
        response = self.as_user(self.rider).get("/api/rider/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["verification"]["status"], "pending")
        self.assertEqual(response.data["verification"]["missing"], ["police_clearance"])

    def test_the_seller_dashboard_carries_the_verification_state(self):
        response = self.as_user(self.seller).get("/api/seller/dashboard/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["verification"]["status"], "pending")
        self.assertEqual(
            set(response.data["verification"]["missing"]),
            {"commercial_register", "shop_visit"},
        )

    def test_a_buyer_cannot_verify_anything(self):
        response = self.as_user(self.buyer).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)

    def test_a_seller_cannot_verify_their_own_store(self):
        response = self.as_user(self.seller).post(
            f"/api/admin/stores/{self.store.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        self.store.refresh_from_db()
        self.assertEqual(self.store.verification_status, VerificationStatus.PENDING)

    def test_a_rider_cannot_record_their_own_clearance(self):
        response = self.as_user(self.rider).post(
            "/api/admin/checks/",
            {"driver": self.rider.id, "kind": "police_clearance", "reference": "FAKE-1"},
            format="json",
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(VerificationCheck.objects.filter(driver=self.rider).count(), 0)


class VerificationModelTests(TestCase):
    def setUp(self):
        self.city = make_city()
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.store = make_store(self.seller, self.city, "Store A", verified=False)

    def test_require_checks_names_what_is_missing(self):
        with self.assertRaises(ValidationError) as caught:
            services.require_checks(store=self.store)
        message = str(caught.exception)
        self.assertIn("Commercial register", message)
        self.assertIn("Shop visit", message)

    def test_the_latest_check_wins(self):
        services.record_verification_check(
            VerificationCheck.Kind.SHOP_VISIT,
            "OLD",
            store=self.store,
            checked_at=date(2025, 1, 1),
        )
        services.record_verification_check(
            VerificationCheck.Kind.SHOP_VISIT,
            "NEW",
            store=self.store,
            checked_at=date(2026, 1, 1),
            expires_at=date(2027, 1, 1),
        )
        rows = services.check_state(store=self.store)
        visit = [row for row in rows if row["kind"] == "shop_visit"][0]
        self.assertEqual(visit["reference"], "NEW")
        self.assertEqual(visit["expires_at"], date(2027, 1, 1))
