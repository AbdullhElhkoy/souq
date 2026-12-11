"""A fake gateway for development and tests: no account, no network.

It signs its callbacks with HMAC-SHA256 over the raw body using
`FAKE_PAYMENT_SECRET`, exactly like a real one, so the webhook path, the
signature check and the idempotency are all exercised for real.
"""

import hashlib
import hmac
import json
import uuid
from decimal import Decimal

from django.conf import settings

from .base import (
    InvalidSignature,
    PaymentIntent,
    PaymentProvider,
    RefundResult,
    WebhookEvent,
)

OUTCOMES = ("success", "failure")


def _secret() -> bytes:
    return (getattr(settings, "FAKE_PAYMENT_SECRET", "") or "fake-secret").encode()


def sign(body: bytes) -> str:
    return "sha256=" + hmac.new(_secret(), body, hashlib.sha256).hexdigest()


class FakeProvider(PaymentProvider):
    name = "fake"

    def create_intent(self, order, method: str, return_url: str = "") -> PaymentIntent:
        reference = f"fake-{uuid.uuid4().hex[:16]}"
        return PaymentIntent(
            provider=self.name,
            reference=reference,
            checkout_url=f"/api/payments/fake/checkout/{reference}/",
        )

    def build_callback(self, order, outcome: str = "success", event_id: str = "") -> tuple:
        """The body and signature a gateway would send for this order."""
        if outcome not in OUTCOMES:
            raise ValueError(f"outcome must be one of {OUTCOMES}")
        payload = {
            "event_id": event_id or f"evt-{uuid.uuid4().hex[:16]}",
            "order": order.id,
            "reference": f"order:{order.id}",
            "status": outcome,
            "amount": f"{Decimal(order.total):.2f}",
        }
        body = json.dumps(payload, sort_keys=True).encode()
        return body, sign(body)

    def verify_and_parse(self, body: bytes, headers: dict) -> WebhookEvent:
        header = headers.get("X-Souq-Signature") or headers.get("HTTP_X_SOUQ_SIGNATURE") or ""
        expected = sign(body)
        if not header or not hmac.compare_digest(header, expected):
            raise InvalidSignature("The callback signature does not match.")
        try:
            payload = json.loads(body.decode())
        except (ValueError, UnicodeDecodeError) as exc:
            raise InvalidSignature("The callback body is not JSON.") from exc
        return WebhookEvent(
            provider=self.name,
            event_id=str(payload.get("event_id", "")),
            order_id=payload.get("order"),
            reference=str(payload.get("reference", "")),
            succeeded=payload.get("status") == "success",
            amount=str(payload.get("amount", "")),
            raw=payload,
        )

    def refund(self, payment, amount) -> RefundResult:
        return RefundResult(
            ok=True,
            reference=f"fake-refund-{payment.id}",
            message="refunded by the fake provider",
        )
