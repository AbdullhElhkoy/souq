"""Phone + OTP login: the happy path and every way it should say no."""

from datetime import timedelta

from django.test import TestCase, override_settings
from django.utils import timezone
from rest_framework.test import APIClient

from market.models import PhoneOTP, User
from market.sms import LocmemSMSBackend

PHONE = "+201000000100"
SMS = "market.sms.LocmemSMSBackend"


@override_settings(SMS_BACKEND=SMS)
class LoginTests(TestCase):
    def setUp(self):
        LocmemSMSBackend.reset()
        self.client = APIClient()

    def request_code(self, phone=PHONE, **extra):
        payload = {"phone": phone}
        payload.update(extra)
        return self.client.post("/api/auth/request-otp/", payload, format="json")

    def verify(self, code, phone=PHONE):
        return self.client.post(
            "/api/auth/verify-otp/", {"phone": phone, "code": code}, format="json"
        )

    # -- happy path --------------------------------------------------------

    def test_request_then_verify_returns_tokens_and_creates_a_buyer(self):
        response = self.request_code()
        self.assertEqual(response.status_code, 200, response.content)
        body = response.json()
        self.assertEqual(body["phone"], PHONE)
        self.assertEqual(body["expires_in"], 300)
        self.assertNotIn("code", body, "the response must never carry the code")

        code = LocmemSMSBackend.last_code(PHONE)
        self.assertEqual(len(code), 6)
        self.assertNotIn(code, str(body), "the code must not leak into the response")

        verified = self.verify(code)
        self.assertEqual(verified.status_code, 200, verified.content)
        data = verified.json()
        self.assertTrue(data["created"], "first login creates the account")
        self.assertIn("access", data)
        self.assertIn("refresh", data)
        self.assertEqual(data["user"]["phone"], PHONE)
        self.assertEqual(data["user"]["role"], User.Role.BUYER)
        self.assertEqual(User.objects.count(), 1)

        # the access token works against a protected endpoint
        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['access']}")
        me = self.client.get("/api/auth/me/")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["phone"], PHONE)
        self.assertEqual(me.json()["role"], User.Role.BUYER)

    def test_existing_seller_logs_in_and_keeps_their_role(self):
        seller = User.objects.create_user(phone=PHONE, role=User.Role.SELLER, full_name="Store A")
        self.request_code()
        data = self.verify(LocmemSMSBackend.last_code(PHONE)).json()
        self.assertFalse(data["created"])
        self.assertEqual(data["user"]["id"], seller.id)
        self.assertEqual(data["user"]["role"], User.Role.SELLER)

        self.client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['access']}")
        self.assertEqual(self.client.get("/api/auth/me/").json()["role"], User.Role.SELLER)

    def test_code_is_stored_hashed_not_in_the_clear(self):
        self.request_code()
        code = LocmemSMSBackend.last_code(PHONE)
        row = PhoneOTP.objects.get(phone=PHONE)
        self.assertNotEqual(row.code_hash, code)
        self.assertNotIn(code, row.code_hash)
        self.assertTrue(row.code_hash.startswith("pbkdf2_"))

    def test_refresh_returns_a_new_access_token(self):
        self.request_code()
        tokens = self.verify(LocmemSMSBackend.last_code(PHONE)).json()
        refreshed = self.client.post(
            "/api/auth/refresh/", {"refresh": tokens["refresh"]}, format="json"
        )
        self.assertEqual(refreshed.status_code, 200, refreshed.content)
        self.assertIn("access", refreshed.json())

    def test_phone_formatting_is_stripped(self):
        self.request_code(phone="+20 100-000-0100")
        self.assertEqual(PhoneOTP.objects.get().phone, PHONE)

    # -- wrong input -------------------------------------------------------

    def test_wrong_code_is_rejected_and_counted(self):
        self.request_code()
        code = LocmemSMSBackend.last_code(PHONE)
        wrong = "000000" if code != "000000" else "111111"

        response = self.verify(wrong)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_code")
        self.assertIn("4 attempts left", response.json()["detail"])
        self.assertEqual(PhoneOTP.objects.get(phone=PHONE).attempts, 1)

        # the right code still works afterwards
        self.assertEqual(self.verify(code).status_code, 200)

    def test_expired_code_is_refused(self):
        self.request_code()
        code = LocmemSMSBackend.last_code(PHONE)
        PhoneOTP.objects.filter(phone=PHONE).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        response = self.verify(code)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "expired")
        self.assertEqual(User.objects.count(), 0)

    def test_too_many_attempts_burns_the_code(self):
        self.request_code()
        code = LocmemSMSBackend.last_code(PHONE)
        wrong = "000000" if code != "000000" else "111111"

        for _ in range(5):
            self.verify(wrong)
        self.assertEqual(PhoneOTP.objects.get(phone=PHONE).attempts, 5)

        # even the correct code is refused now
        response = self.verify(code)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "too_many_attempts")
        self.assertEqual(User.objects.count(), 0)

    def test_verify_without_requesting_a_code(self):
        response = self.verify("123456")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "no_code")

    def test_a_used_code_cannot_be_replayed(self):
        self.request_code()
        code = LocmemSMSBackend.last_code(PHONE)
        self.assertEqual(self.verify(code).status_code, 200)
        replay = self.verify(code)
        self.assertEqual(replay.status_code, 400)
        self.assertEqual(replay.json()["code"], "no_code")

    def test_invalid_phone_is_rejected(self):
        response = self.request_code(phone="not-a-phone")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "invalid_phone")
        self.assertEqual(PhoneOTP.objects.count(), 0)

    # -- rate limiting -----------------------------------------------------

    def test_second_request_inside_the_cooldown_is_throttled(self):
        self.assertEqual(self.request_code().status_code, 200)
        second = self.request_code()
        self.assertEqual(second.status_code, 429)
        self.assertEqual(second.json()["code"], "throttled")
        self.assertIn("Retry-After", second)
        self.assertEqual(PhoneOTP.objects.count(), 1)

    @override_settings(OTP_RESEND_COOLDOWN_SECONDS=0, OTP_MAX_PER_WINDOW=3)
    def test_hourly_cap_stops_endless_requests(self):
        for _ in range(3):
            self.assertEqual(self.request_code().status_code, 200)
        fourth = self.request_code()
        self.assertEqual(fourth.status_code, 429)
        self.assertEqual(fourth.json()["code"], "throttled")
        self.assertEqual(PhoneOTP.objects.count(), 3)

    def test_no_sms_gateway_configured_says_so(self):
        with override_settings(SMS_BACKEND="market.sms.UnconfiguredGatewaySMSBackend"):
            response = self.request_code()
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["code"], "sms_unavailable")

    # -- tokens ------------------------------------------------------------

    def test_protected_endpoint_needs_a_token(self):
        self.assertEqual(self.client.get("/api/orders/").status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)
        self.client.credentials(HTTP_AUTHORIZATION="Bearer not-a-real-token")
        self.assertEqual(self.client.get("/api/auth/me/").status_code, 401)

    def test_public_endpoints_stay_public(self):
        self.assertEqual(self.client.get("/api/").status_code, 200)
        self.assertEqual(self.client.get("/api/cities/").status_code, 200)
        self.assertEqual(self.client.get("/api/products/").status_code, 200)


class OTPModelTests(TestCase):
    def test_purge_command_clears_old_rows(self):
        from django.core.management import call_command
        from io import StringIO

        old = PhoneOTP.objects.create(
            phone=PHONE,
            code_hash="x",
            expires_at=timezone.now(),
        )
        PhoneOTP.objects.filter(pk=old.pk).update(created_at=timezone.now() - timedelta(days=3))
        PhoneOTP.objects.create(phone="+201000000001", code_hash="y", expires_at=timezone.now())

        call_command("purge_otps", "--days", "1", stdout=StringIO())
        self.assertEqual(PhoneOTP.objects.count(), 1)
