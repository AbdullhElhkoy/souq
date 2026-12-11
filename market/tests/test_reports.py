"""Reports: a buyer flags a store or a product, an admin works the queue."""

from decimal import Decimal

from django.test import TestCase
from rest_framework.test import APIClient

from market.models import Product, Report, Store, User
from market.tests.factories import make_city, make_product, make_store, make_user


class ReportApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.other_buyer = make_user("+201111111115", User.Role.BUYER, "Other", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()
        self.store = make_store(self.seller, self.city, "Store A")
        self.product = make_product(self.store, "Tomato", "25.00")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def test_a_buyer_reports_a_product(self):
        response = self.as_user(self.buyer).post(
            "/api/reports/",
            {
                "product": self.product.id,
                "reason": "prohibited_item",
                "note": "ده منتج ممنوع",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertEqual(response.data["state"], "open")
        # the store is filled in from the product
        self.assertEqual(response.data["store"], self.store.id)
        report = Report.objects.get()
        self.assertEqual(report.reporter_id, self.buyer.id)

    def test_a_buyer_reports_a_store(self):
        response = self.as_user(self.buyer).post(
            "/api/reports/", {"store": self.store.id, "reason": "scam"}, format="json"
        )
        self.assertEqual(response.status_code, 201, response.data)
        self.assertIsNone(Report.objects.get().product_id)

    def test_a_report_needs_exactly_one_target(self):
        response = self.as_user(self.buyer).post(
            "/api/reports/", {"reason": "scam"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        response = self.as_user(self.buyer).post(
            "/api/reports/",
            {"store": self.store.id, "product": self.product.id, "reason": "scam"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Report.objects.count(), 0)

    def test_a_report_needs_a_login(self):
        response = APIClient().post(
            "/api/reports/", {"store": self.store.id, "reason": "scam"}, format="json"
        )
        self.assertEqual(response.status_code, 401)

    def test_a_buyer_sees_only_their_own_reports(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"store": self.store.id, "reason": "scam"}, format="json"
        )
        self.as_user(self.other_buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "counterfeit"}, format="json"
        )
        mine = self.as_user(self.buyer).get("/api/reports/").data
        self.assertEqual(len(mine), 1)
        self.assertEqual(mine[0]["reason"], "scam")

    def test_the_admin_sees_the_whole_queue_and_can_filter_it(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"store": self.store.id, "reason": "scam"}, format="json"
        )
        self.as_user(self.other_buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "counterfeit"}, format="json"
        )
        queue = self.as_user(self.admin).get("/api/reports/").data
        self.assertEqual(len(queue), 2)
        open_only = self.as_user(self.admin).get("/api/reports/", {"state": "open"}).data
        self.assertEqual(len(open_only), 2)
        dismissed = self.as_user(self.admin).get("/api/reports/", {"state": "dismissed"}).data
        self.assertEqual(dismissed, [])

    def test_actioning_a_product_report_unpublishes_it(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "prohibited_item"}, format="json"
        )
        report = Report.objects.get()
        response = self.as_user(self.admin).post(
            f"/api/admin/reports/{report.id}/action/",
            {"action": "unpublish_product", "note": "منتج ممنوع"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.product.refresh_from_db()
        self.assertFalse(self.product.is_available)
        report.refresh_from_db()
        self.assertEqual(report.state, Report.State.ACTIONED)
        self.assertEqual(report.action_taken, Report.Action.UNPUBLISH_PRODUCT)
        self.assertEqual(report.handled_by_id, self.admin.id)
        self.assertIsNotNone(report.handled_at)
        self.assertEqual(report.resolution_note, "منتج ممنوع")

        # and it is gone from the public catalogue
        response = APIClient().get("/api/products/", {"city": self.city.slug})
        self.assertEqual(response.data, [])

    def test_actioning_a_store_report_suspends_it(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"store": self.store.id, "reason": "scam"}, format="json"
        )
        report = Report.objects.get()
        response = self.as_user(self.admin).post(
            f"/api/admin/reports/{report.id}/action/", {"action": "suspend_store"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.store.refresh_from_db()
        self.assertFalse(self.store.is_active)
        self.assertEqual(Report.objects.get().action_taken, Report.Action.SUSPEND_STORE)

        response = APIClient().get("/api/stores/", {"city": self.city.slug})
        self.assertEqual(response.data, [])

    def test_a_product_report_can_suspend_its_store(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "counterfeit"}, format="json"
        )
        report = Report.objects.get()
        response = self.as_user(self.admin).post(
            f"/api/admin/reports/{report.id}/action/", {"action": "suspend_store"}, format="json"
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.store.refresh_from_db()
        self.assertFalse(self.store.is_active)

    def test_dismissing_leaves_the_listing_alone(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "other"}, format="json"
        )
        report = Report.objects.get()
        response = self.as_user(self.admin).post(
            f"/api/admin/reports/{report.id}/action/", {"action": "dismiss"}, format="json"
        )
        self.assertEqual(response.status_code, 200)
        report.refresh_from_db()
        self.assertEqual(report.state, Report.State.DISMISSED)
        self.product.refresh_from_db()
        self.assertTrue(self.product.is_available)
        self.store.refresh_from_db()
        self.assertTrue(self.store.is_active)

    def test_a_report_cannot_be_actioned_twice(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "other"}, format="json"
        )
        report = Report.objects.get()
        self.as_user(self.admin).post(
            f"/api/admin/reports/{report.id}/action/", {"action": "dismiss"}, format="json"
        )
        response = self.as_user(self.admin).post(
            f"/api/admin/reports/{report.id}/action/",
            {"action": "unpublish_product"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_only_the_platform_actions_a_report(self):
        self.as_user(self.buyer).post(
            "/api/reports/", {"product": self.product.id, "reason": "other"}, format="json"
        )
        report = Report.objects.get()
        for user in (self.buyer, self.seller):
            response = self.as_user(user).post(
                f"/api/admin/reports/{report.id}/action/",
                {"action": "unpublish_product"},
                format="json",
            )
            self.assertEqual(response.status_code, 403)
        report.refresh_from_db()
        self.assertEqual(report.state, Report.State.OPEN)
