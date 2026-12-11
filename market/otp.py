"""Phone + OTP login: issuing codes, rate limiting, and checking them.

The rules live here rather than in the views, so the API stays thin and the
limits are testable on their own.
"""

import logging
import re
import secrets
from datetime import timedelta

from django.conf import settings
from django.contrib.auth.hashers import check_password, make_password
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from .models import PhoneOTP, User
from .sms import get_sms_backend

logger = logging.getLogger("market.otp")

PHONE_RE = re.compile(r"^\+?[1-9]\d{7,14}$")


class OTPError(Exception):
    """Anything the caller can fix by asking again."""

    status_code = 400
    default_code = "otp_error"

    def __init__(self, message, code=None):
        super().__init__(message)
        self.message = message
        self.code = code or self.default_code


class OTPThrottled(OTPError):
    status_code = 429
    default_code = "throttled"

    def __init__(self, message, retry_after=None):
        super().__init__(message)
        self.retry_after = retry_after


class OTPExpired(OTPError):
    default_code = "expired"


class OTPInvalid(OTPError):
    default_code = "invalid_code"


class OTPTooManyAttempts(OTPError):
    default_code = "too_many_attempts"


class OTPNotFound(OTPError):
    status_code = 404
    default_code = "no_account"


def normalize_phone(raw: str) -> str:
    """Strip formatting only. The country code is the client's business.

    We do not guess one: '01001234567' and '+201001234567' are two different
    identities, and silently turning one into the other would be worse than
    rejecting it. Clients send E.164 (+201001234567).
    """
    if raw is None:
        raise OTPError("A phone number is required.", code="invalid_phone")
    cleaned = re.sub(r"[\s\-().]", "", str(raw))
    if not PHONE_RE.match(cleaned):
        raise OTPError(
            "That does not look like a phone number. Use international format, e.g. +201001234567.",
            code="invalid_phone",
        )
    return cleaned


def _setting(name, default):
    return getattr(settings, name, default)


def request_otp(phone, purpose=PhoneOTP.Purpose.LOGIN, requested_ip=None):
    """Create and send a code, enforcing the resend cooldown and the hourly cap."""
    phone = normalize_phone(phone)
    now = timezone.now()
    cooldown = int(_setting("OTP_RESEND_COOLDOWN_SECONDS", 60))
    max_per_window = int(_setting("OTP_MAX_PER_WINDOW", 5))
    window = timedelta(minutes=int(_setting("OTP_WINDOW_MINUTES", 60)))

    last = PhoneOTP.objects.filter(phone=phone).order_by("-created_at").first()
    if last is not None:
        age = (now - last.created_at).total_seconds()
        if age < cooldown:
            retry_after = int(cooldown - age) + 1
            raise OTPThrottled(
                f"A code was just sent. Wait {retry_after} seconds before asking for another.",
                retry_after=retry_after,
            )

    recent = PhoneOTP.objects.filter(phone=phone, created_at__gte=now - window).count()
    if recent >= max_per_window:
        raise OTPThrottled(
            "Too many codes requested for this number. "
            f"Try again in {int(window.total_seconds() // 60)} minutes."
        )

    code = "".join(
        secrets.choice("0123456789") for _ in range(int(_setting("OTP_CODE_LENGTH", 6)))
    )
    ttl = int(_setting("OTP_TTL_SECONDS", 300))
    otp = PhoneOTP.objects.create(
        phone=phone,
        purpose=purpose,
        code_hash=make_password(code),
        expires_at=now + timedelta(seconds=ttl),
        requested_ip=requested_ip,
    )

    brand = _setting("SMS_BRAND_NAME", "Souq")
    message = (
        f"{brand}: your login code is {code}. "
        f"It expires in {ttl // 60} minutes. Do not share it."
    )
    try:
        get_sms_backend().send(phone, message)
    except NotImplementedError:
        logger.error("No SMS backend configured; code for %s was not delivered", phone)
        raise OTPError("SMS delivery is not configured on this server yet.", code="sms_unavailable")

    logger.info("OTP issued for %s (id %s)", phone, otp.id)
    return otp


def verify_otp(phone, code, purpose=PhoneOTP.Purpose.LOGIN):
    """Check a code and return (user, created). Creates the account on first login.

    A wrong guess is counted with a plain UPDATE, outside any transaction, so
    that the counter survives the error being raised. The success path swaps the
    row to "consumed" with a conditional update, so two requests racing with the
    same code cannot both win.
    """
    phone = normalize_phone(phone)
    code = (code or "").strip()
    if not code:
        raise OTPInvalid("Enter the code we sent you.")

    max_attempts = int(_setting("OTP_MAX_ATTEMPTS", 5))
    now = timezone.now()

    otp = (
        PhoneOTP.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True)
        .order_by("-created_at")
        .first()
    )
    if otp is None:
        raise OTPInvalid("Request a code first.", code="no_code")

    if otp.is_expired:
        raise OTPExpired("That code has expired. Request a new one.")

    if otp.attempts >= max_attempts:
        raise OTPTooManyAttempts("Too many attempts on this code. Request a new one.")

    if not check_password(code, otp.code_hash):
        PhoneOTP.objects.filter(pk=otp.pk).update(attempts=F("attempts") + 1, updated_at=now)
        left = max_attempts - (otp.attempts + 1)
        if left <= 0:
            raise OTPTooManyAttempts("Too many attempts on this code. Request a new one.")
        raise OTPInvalid(f"Wrong code. {left} attempt{'s' if left != 1 else ''} left.")

    with transaction.atomic():
        consumed = PhoneOTP.objects.filter(pk=otp.pk, consumed_at__isnull=True).update(
            consumed_at=now, updated_at=now
        )
        if not consumed:
            raise OTPInvalid("That code was already used. Request a new one.", code="no_code")

        user = User.objects.filter(phone=phone).first()
        created = False
        if user is None:
            if not _setting("OTP_AUTO_CREATE_USERS", True):
                raise OTPNotFound("No account for this number yet.")
            user = User.objects.create_user(phone=phone, role=User.Role.BUYER)
            created = True

    if created:
        logger.info("New account created on first login: %s", phone)
    return user, created
