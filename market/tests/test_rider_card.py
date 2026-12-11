"""The rider's card: who is bringing the order, and when the number stops.

A buyer and the seller both see the rider on a live order: name, vehicle, plate,
photo and a number to call. The number is only shared while the order is
running; once it is delivered or closed the card keeps the rest and drops it.
Nobody outside the order gets anything.
"""

from datetime import date

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from market import services
from market.models import (
    Delivery,
    Policy,
    SubOrder,
    User,
    VerificationCheck,
    VerificationStatus,
)
from market.tests.factories import make_city, make_product, make_store, make_user

import shutil
import tempfile


class RiderCardTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.other_buyer = make_user("+201111111115", User.Role.BUYER, "Other", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rider = make_user("+201111111114", User.Role.DRIVER, "محمود الدليفري", self.city)
        self.other_rider = make_user("+201111111117", User.Role.DRIVER, "Other rider", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()

        self.store = make_store(self.seller, self.city, "Store A")
        self.product = make_product(self.store, "Tomato", "25.00")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def live_order(self, delivered=False):
        order = services.create_order(
            buyer=self.buyer,
            city=self.city,
            lines=[{"product": self.product, "quantity": 2}],
        )
        services.mark_order_paid(order)
        sub = order.sub_orders.get()
        services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(sub, SubOrder.Status.READY)
        delivery = services.assign_driver(order, self.rider)
        if delivered:
            services.mark_delivery_picked_up(delivery)
            services.mark_delivery_delivered(delivery)
        order.refresh_from_db()
        return order

    def test_the_buyer_sees_the_rider_on_a_live_order(self):
        order = self.live_order()
        response = self.as_user(self.buyer).get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["name"], "محمود الدليفري")
        self.assertEqual(response.data["vehicle"], "موتوسيكل")
        self.assertEqual(response.data["vehicle_plate"], "س ص ع 1234")
        self.assertEqual(response.data["phone"], self.rider.phone)
        self.assertTrue(response.data["is_live"])

    def test_the_seller_sees_the_rider_on_the_same_order(self):
        order = self.live_order()
        response = self.as_user(self.seller).get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data["phone"], self.rider.phone)

    def test_the_order_detail_carries_the_card_for_participants(self):
        order = self.live_order()
        response = self.as_user(self.buyer).get(f"/api/orders/{order.id}/")
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.data["rider"])
        self.assertEqual(response.data["rider"]["name"], "محمود الدليفري")

    def test_the_number_is_gone_after_delivery(self):
        order = self.live_order(delivered=True)
        response = self.as_user(self.buyer).get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 200, response.data)
        self.assertIsNone(response.data["phone"])
        self.assertFalse(response.data["is_live"])
        # the rest of the card stays, so the buyer knows who brought it
        self.assertEqual(response.data["name"], "محمود الدليفري")
        self.assertEqual(response.data["vehicle_plate"], "س ص ع 1234")

    def test_the_number_is_gone_on_the_order_detail_after_delivery(self):
        order = self.live_order(delivered=True)
        response = self.as_user(self.buyer).get(f"/api/orders/{order.id}/")
        self.assertIsNone(response.data["rider"]["phone"])

    def test_the_number_is_not_in_any_list(self):
        self.live_order()
        listing = self.as_user(self.buyer).get("/api/orders/").data
        self.assertTrue(all(row["rider"] is None for row in listing))
        self.assertNotIn(self.rider.phone, str(listing))

    def test_a_stranger_gets_nothing(self):
        order = self.live_order()
        response = self.as_user(self.other_buyer).get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 404)

    def test_another_rider_gets_nothing(self):
        order = self.live_order()
        response = self.as_user(self.other_rider).get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 404)

    def test_an_anonymous_caller_gets_nothing(self):
        order = self.live_order()
        response = APIClient().get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 401)

    def test_an_order_without_a_rider_has_no_card(self):
        order = services.create_order(
            buyer=self.buyer, city=self.city, lines=[{"product": self.product, "quantity": 1}]
        )
        response = self.as_user(self.buyer).get(f"/api/orders/{order.id}/rider/")
        self.assertEqual(response.status_code, 404)


class RiderProfileTests(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.city = make_city()
        self.rider = make_user(
            "+201111111114", User.Role.DRIVER, "", self.city, verified=False
        )
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()
        self.rider_terms = Policy.objects.get(slug="terms-riders")
        # the factory gives a verified rider a card; this one starts empty
        self.rider.full_name = ""
        self.rider.save(update_fields=["full_name"])
        profile = services.driver_profile_for(self.rider)
        profile.vehicle = ""
        profile.vehicle_plate = ""
        profile.photo = ""
        profile.save()

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def test_a_new_rider_profile_says_what_is_missing(self):
        response = self.as_user(self.rider).get("/api/rider/profile/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            set(response.data["missing"]),
            {"full_name", "vehicle", "vehicle_plate", "photo"},
        )

    def test_a_rider_fills_their_own_profile(self):
        response = self.as_user(self.rider).patch(
            "/api/rider/profile/",
            {"full_name": "محمود الدليفري", "vehicle": "موتوسيكل", "vehicle_plate": "س ص ع 1234"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertEqual(response.data["vehicle"], "موتوسيكل")
        self.assertEqual(response.data["vehicle_plate"], "س ص ع 1234")
        self.rider.refresh_from_db()
        self.assertEqual(self.rider.full_name, "محمود الدليفري")
        self.assertEqual(set(response.data["missing"]), {"photo"})

    def test_an_incomplete_profile_blocks_verification(self):
        services.accept_policy(self.rider, self.rider_terms)
        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE, "PC-1", driver=self.rider
        )
        response = self.as_user(self.admin).post(
            f"/api/admin/drivers/{self.rider.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("profile", response.data)
        self.assertIn("صورة", str(response.data["profile"]))
        self.assertFalse(services.driver_is_verified(self.rider))

    def test_a_complete_profile_lets_the_review_through(self):
        services.accept_policy(self.rider, self.rider_terms)
        services.record_verification_check(
            VerificationCheck.Kind.POLICE_CLEARANCE, "PC-1", driver=self.rider
        )
        profile = services.driver_profile_for(self.rider)
        profile.vehicle = "موتوسيكل"
        profile.vehicle_plate = "س ص ع 1234"
        profile.photo = "riders/1/photo.jpg"
        profile.save()
        self.rider.full_name = "محمود"
        self.rider.save(update_fields=["full_name"])

        response = self.as_user(self.admin).post(
            f"/api/admin/drivers/{self.rider.id}/verification/",
            {"status": "verified"},
            format="json",
        )
        self.assertEqual(response.status_code, 200, response.data)
        self.assertTrue(services.driver_is_verified(self.rider))

    def test_a_buyer_has_no_rider_profile(self):
        response = self.as_user(self.buyer).get("/api/rider/profile/")
        self.assertEqual(response.status_code, 403)


class RiderPhotoTests(TestCase):
    def setUp(self):
        self.photos_root = tempfile.mkdtemp(prefix="souq-rider-photos-")
        self.addCleanup(shutil.rmtree, self.photos_root, True)
        self.override = override_settings(RIDER_PHOTOS_ROOT=self.photos_root)
        self.override.enable()
        self.addCleanup(self.override.disable)

        self.client = APIClient()
        self.city = make_city()
        self.buyer = make_user("+201111111111", User.Role.BUYER, "Buyer", self.city)
        self.other_buyer = make_user("+201111111115", User.Role.BUYER, "Other", self.city)
        self.seller = make_user("+201111111112", User.Role.SELLER, "Seller", self.city)
        self.rider = make_user("+201111111114", User.Role.DRIVER, "Rider", self.city)
        self.other_rider = make_user("+201111111117", User.Role.DRIVER, "Other", self.city)
        self.admin = make_user("+201111111119", User.Role.ADMIN, "Admin", self.city)
        self.admin.is_staff = True
        self.admin.save()
        self.store = make_store(self.seller, self.city, "Store A")
        self.product = make_product(self.store, "Tomato", "25.00")

    def as_user(self, user):
        self.client.force_authenticate(user=user)
        return self.client

    def upload_photo(self):
        photo = SimpleUploadedFile("me.jpg", b"\xff\xd8\xff\xe0fakejpeg", content_type="image/jpeg")
        response = self.as_user(self.rider).patch(
            "/api/rider/profile/", {"photo": photo}, format="multipart"
        )
        self.assertEqual(response.status_code, 200, response.data)
        return response

    def live_order(self):
        order = services.create_order(
            buyer=self.buyer, city=self.city, lines=[{"product": self.product, "quantity": 1}]
        )
        services.mark_order_paid(order)
        sub = order.sub_orders.get()
        services.advance_sub_order(sub, SubOrder.Status.ACCEPTED)
        services.advance_sub_order(sub, SubOrder.Status.READY)
        services.assign_driver(order, self.rider)
        order.refresh_from_db()
        return order

    def test_the_photo_is_stored_privately_and_has_no_url(self):
        self.upload_photo()
        profile = services.driver_profile_for(self.rider, create=False)
        self.assertTrue(profile.photo.path.startswith(self.photos_root))
        with self.assertRaises(ValueError):
            profile.photo.url

    def test_the_card_points_at_the_api_not_at_a_file(self):
        self.upload_photo()
        order = self.live_order()
        card = self.as_user(self.buyer).get(f"/api/orders/{order.id}/rider/").data
        self.assertEqual(card["photo_url"], f"/api/riders/{self.rider.id}/photo/")
        self.assertNotIn("/media/", str(card))

    def test_the_people_on_the_order_can_fetch_the_photo(self):
        self.upload_photo()
        self.live_order()
        for user in (self.buyer, self.seller, self.rider, self.admin):
            response = self.as_user(user).get(f"/api/riders/{self.rider.id}/photo/")
            self.assertEqual(response.status_code, 200, user.phone)
            self.assertEqual(b"".join(response.streaming_content), b"\xff\xd8\xff\xe0fakejpeg")

    def test_a_stranger_and_another_rider_cannot(self):
        self.upload_photo()
        self.live_order()
        for user in (self.other_buyer, self.other_rider):
            response = self.as_user(user).get(f"/api/riders/{self.rider.id}/photo/")
            self.assertEqual(response.status_code, 404, user.phone)

    def test_a_non_image_is_refused(self):
        bad = SimpleUploadedFile("cv.pdf", b"%PDF-1.4", content_type="application/pdf")
        response = self.as_user(self.rider).patch(
            "/api/rider/profile/", {"photo": bad}, format="multipart"
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("photo", response.data)
