"""Policy pages: served from the API, and accepted with a record of who and when."""

from django.test import TestCase
from rest_framework.test import APIClient

from market.models import Policy, PolicyAcceptance, User
from market.tests.factories import make_city, make_user


class PolicyApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rider = make_user(
            "+201111111114", User.Role.DRIVER, "Rider", self.city, verified=False
        )

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def test_the_pages_are_seeded_and_public(self):
        response = APIClient().get("/api/policies/")
        self.assertEqual(response.status_code, 200)
        slugs = {row["slug"] for row in response.data}
        self.assertEqual(
            slugs,
            {"terms-buyers", "terms-sellers", "terms-riders", "prohibited-items", "privacy"},
        )
        # the list does not carry the text; the detail page does
        self.assertNotIn("body_ar", response.data[0])

    def test_a_policy_page_has_its_arabic_text(self):
        response = APIClient().get("/api/policies/prohibited-items/")
        self.assertEqual(response.status_code, 200)
        self.assertIn("الأسلحة", response.data["body_ar"])
        self.assertEqual(response.data["title_ar"], "سياسة المنتجات الممنوعة")

    def test_every_page_is_marked_a_draft(self):
        rows = APIClient().get("/api/policies/").data
        self.assertTrue(all(row["is_draft"] for row in rows))
        detail = APIClient().get("/api/policies/terms-buyers/")
        self.assertTrue(detail.data["is_draft"])
        self.assertIn("مسودة", detail.data["body_ar"])

    def test_the_buyer_terms_cover_the_supplier_and_the_withdrawal_right(self):
        body = APIClient().get("/api/policies/terms-buyers/").data["body_ar"]
        for phrase in (
            "السجل التجاري",
            "البطاقة الضريبية",
            "تأكيد الطلب",
            "٧ أيام عمل",
            "١٤ يوم",
            "٣٠ يوم",
        ):
            self.assertIn(phrase, body)

    def test_the_privacy_note_covers_retention_sharing_and_complaints(self):
        body = APIClient().get("/api/policies/privacy/").data["body_ar"]
        for phrase in ("بنجمع إيه", "قد إيه", "مين بيشوف", "حذف", "شكوى", "مزود الدفع"):
            self.assertIn(phrase, body)

    def test_the_prohibited_policy_says_what_happens_to_a_store(self):
        body = APIClient().get("/api/policies/prohibited-items/").data["body_ar"]
        for phrase in ("الأسلحة", "المخدرات", "الأعضاء البشرية", "بيتوقف", "بنبلّغ"):
            self.assertIn(phrase, body)

    def test_the_seller_terms_require_acceptance_and_the_privacy_note_does_not(self):
        rows = {row["slug"]: row for row in APIClient().get("/api/policies/").data}
        self.assertTrue(rows["terms-sellers"]["requires_acceptance"])
        self.assertTrue(rows["terms-riders"]["requires_acceptance"])
        self.assertFalse(rows["privacy"]["requires_acceptance"])

    def test_accepting_records_who_and_when(self):
        response = self.as_user(self.seller).post("/api/policies/terms-sellers/accept/")
        self.assertEqual(response.status_code, 201, response.data)
        acceptance = PolicyAcceptance.objects.get(user=self.seller)
        self.assertEqual(acceptance.policy.slug, "terms-sellers")
        self.assertEqual(acceptance.version, Policy.objects.get(slug="terms-sellers").version)
        self.assertIsNotNone(acceptance.accepted_at)

    def test_accepting_twice_keeps_one_row(self):
        self.as_user(self.seller).post("/api/policies/terms-sellers/accept/")
        self.as_user(self.seller).post("/api/policies/terms-sellers/accept/")
        self.assertEqual(PolicyAcceptance.objects.filter(user=self.seller).count(), 1)

    def test_mine_lists_everything_with_what_is_accepted(self):
        self.as_user(self.seller).post("/api/policies/terms-sellers/accept/")
        rows = self.as_user(self.seller).get("/api/policies/mine/").data
        self.assertEqual(len(rows), 5)
        by_slug = {row["slug"]: row for row in rows}
        self.assertTrue(by_slug["terms-sellers"]["accepted"])
        self.assertIsNotNone(by_slug["terms-sellers"]["accepted_at"])
        self.assertFalse(by_slug["terms-riders"]["accepted"])

    def test_accepting_needs_a_login(self):
        response = APIClient().post("/api/policies/terms-sellers/accept/")
        self.assertEqual(response.status_code, 401)

    def test_an_unknown_policy_is_a_404(self):
        response = APIClient().get("/api/policies/nope/")
        self.assertEqual(response.status_code, 404)

    def test_the_audience_filter_keeps_the_shared_pages(self):
        rows = APIClient().get("/api/policies/", {"audience": "seller"}).data
        slugs = {row["slug"] for row in rows}
        self.assertIn("terms-sellers", slugs)
        self.assertIn("privacy", slugs)
        self.assertIn("prohibited-items", slugs)
        self.assertNotIn("terms-buyers", slugs)
