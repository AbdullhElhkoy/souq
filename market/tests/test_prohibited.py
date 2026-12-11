"""Prohibited goods: a listing is refused before it ever reaches a buyer."""

from decimal import Decimal

from django.core.exceptions import ValidationError
from django.test import TestCase
from rest_framework.test import APIClient

from market.models import Product, ProhibitedCategory, ProhibitedKeyword, User
from market.prohibited import check_product, find_violation, normalize_text
from market.tests.factories import make_city, make_store, make_user


class ProhibitedListTests(TestCase):
    """The seeded list is there, and it is the list the platform means."""

    def test_the_list_is_seeded(self):
        self.assertEqual(ProhibitedCategory.objects.count(), 16)
        self.assertGreaterEqual(ProhibitedKeyword.objects.count(), 100)
        for slug in ("weapons", "drugs", "tobacco-vapes", "alcohol", "human-organs"):
            self.assertTrue(ProhibitedCategory.objects.filter(slug=slug).exists(), slug)

    def test_normalisation_folds_the_arabic(self):
        self.assertEqual(normalize_text("أسلحة"), normalize_text("اسلحه"))
        self.assertEqual(normalize_text("سجائر"), normalize_text("سجاير"))
        self.assertEqual(normalize_text("  مسدس   صوت "), "مسدس صوت")


class ProhibitedMatchingTests(TestCase):
    def test_a_weapon_is_caught(self):
        violation = find_violation("مسدس صوت")
        self.assertIsNotNone(violation)
        self.assertEqual(violation.category.slug, "weapons")

    def test_an_unhamzated_spelling_is_caught(self):
        self.assertIsNotNone(find_violation("اسلحه"))

    def test_a_pencil_is_not_a_bullet(self):
        self.assertIsNone(find_violation("قلم رصاص"))

    def test_ordinary_groceries_are_fine(self):
        for name in ("طماطم", "بطاطس", "أرز 1كجم", "زيت 1لتر", "سكر"):
            self.assertIsNone(find_violation(name), name)

    def test_latin_terms_use_word_boundaries(self):
        self.assertIsNotNone(find_violation("Ammunition box"))
        self.assertIsNone(find_violation("gunsmithing course notes"))

    def test_check_product_raises_with_an_arabic_message(self):
        with self.assertRaises(ValidationError) as caught:
            check_product("سجائر مارلبورو")
        self.assertIn("ممنوع", str(caught.exception))


class ProhibitedProductApiTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.store = make_store(self.seller, self.city, "Store A")

    def as_seller(self):
        self.client.force_authenticate(user=self.seller)
        return self.client

    def test_a_prohibited_name_is_refused_at_creation(self):
        response = self.as_seller().post(
            "/api/products/new/",
            {"store": self.store.id, "name": "مسدس صوت", "price": "500.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("prohibited", response.data)
        self.assertIn("ممنوع", str(response.data["prohibited"]))
        self.assertFalse(Product.objects.filter(store=self.store).exists())

    def test_a_prohibited_category_is_refused(self):
        response = self.as_seller().post(
            "/api/products/new/",
            {"store": self.store.id, "name": "علبة", "category": "ألعاب نارية", "price": "50.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("prohibited", response.data)

    def test_a_prohibited_description_is_refused(self):
        response = self.as_seller().post(
            "/api/products/new/",
            {
                "store": self.store.id,
                "name": "عرض خاص",
                "description": "مع كل طلب حشيش مجانا",
                "price": "50.00",
            },
            format="json",
        )
        self.assertEqual(response.status_code, 400)

    def test_a_normal_product_is_accepted(self):
        response = self.as_seller().post(
            "/api/products/new/",
            {"store": self.store.id, "name": "طماطم", "category": "خضار", "price": "25.00"},
            format="json",
        )
        self.assertEqual(response.status_code, 201, response.data)

    def test_editing_a_listing_into_something_prohibited_is_refused(self):
        product = Product.objects.create(store=self.store, name="طماطم", price=Decimal("25.00"))
        response = self.as_seller().patch(
            f"/api/products/{product.id}/", {"name": "سجائر"}, format="json"
        )
        self.assertEqual(response.status_code, 400)
        product.refresh_from_db()
        self.assertEqual(product.name, "طماطم")

    def test_the_admin_form_is_checked_too(self):
        product = Product(store=self.store, name="بيرة", price=Decimal("40.00"))
        with self.assertRaises(ValidationError):
            product.full_clean()
