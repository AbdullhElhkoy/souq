"""Paymob: written against their documented flow, and never called in tests.

Nothing here runs without keys. `create_intent` and `refund` raise
ProviderNotConfigured naming the exact settings that are missing, so a
half-configured deployment fails loudly instead of silently taking orders it
cannot charge.

Paymob's flow, as implemented:
  1. POST /api/auth/tokens                    (api_key -> auth token)
  2. POST /api/ecommerce/orders               (auth token -> order id)
  3. POST /api/acceptance/payment_keys        (order id + amount -> payment key)
  4. the app opens /api/acceptance/iframes/<iframe_id>?payment_token=<key>
  5. Paymob calls our webhook with an `hmac` field over a fixed concatenation
     of the transaction fields, signed with the account's HMAC secret.
"""

import hashlib
import hmac
import json
import urllib.error
import urllib.request

from django.conf import settings

from .base import (
    InvalidSignature,
    PaymentIntent,
    PaymentProvider,
    ProviderNotConfigured,
    RefundResult,
    WebhookEvent,
)

BASE_URL = "https://accept.paymob.com/api"
REQUIRED_SETTINGS = (
    "PAYMOB_API_KEY",
    "PAYMOB_INTEGRATION_ID",
    "PAYMOB_IFRAME_ID",
    "PAYMOB_HMAC_SECRET",
)


class PaymobProvider(PaymentProvider):
    name = "paymob"

    def _config(self) -> dict:
        config = {key: getattr(settings, key, "") for key in REQUIRED_SETTINGS}
        missing = [key for key, value in config.items() if not value]
        if missing:
            raise ProviderNotConfigured(
                "Paymob is not configured. Missing settings: " + ", ".join(missing)
            )
        return config

    def _post(self, path: str, payload: dict) -> dict:
        request = urllib.request.Request(
            f"{BASE_URL}{path}",
            data=json.dumps(payload).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as response:
                return json.loads(response.read().decode())
        except urllib.error.HTTPError as exc:  # pragma: no cover - network path
            raise ProviderNotConfigured(
                f"Paymob refused {path}: {exc.code} {exc.reason}"
            ) from exc
        except urllib.error.URLError as exc:  # pragma: no cover - network path
            raise ProviderNotConfigured(f"Paymob is unreachable: {exc.reason}") from exc

    def create_intent(self, order, method: str, return_url: str = "") -> PaymentIntent:
        config = self._config()
        auth = self._post("/auth/tokens", {"api_key": config["PAYMOB_API_KEY"]})
        paymob_order = self._post(
            "/ecommerce/orders",
            {
                "auth_token": auth["token"],
                "delivery_needed": False,
                "amount_cents": int(round(float(order.total) * 100)),
                "currency": "EGP",
                "merchant_order_id": f"souq-{order.id}",
                "items": [],
            },
        )
        key = self._post(
            "/acceptance/payment_keys",
            {
                "auth_token": auth["token"],
                "amount_cents": int(round(float(order.total) * 100)),
                "expiration": 3600,
                "order_id": paymob_order["id"],
                "currency": "EGP",
                "integration_id": int(config["PAYMOB_INTEGRATION_ID"]),
            },
        )
        return PaymentIntent(
            provider=self.name,
            reference=str(paymob_order["id"]),
            checkout_url=(
                f"{BASE_URL}/acceptance/iframes/{config['PAYMOB_IFRAME_ID']}"
                f"?payment_token={key['token']}"
            ),
        )

    #: Paymob signs a fixed concatenation of these transaction fields, in order.
    HMAC_FIELDS = (
        "amount_cents",
        "created_at",
        "currency",
        "error_occured",
        "has_parent_transaction",
        "id",
        "integration_id",
        "is_3d_secure",
        "is_auth",
        "is_capture",
        "is_refunded",
        "is_standalone_payment",
        "is_voided",
        "order",
        "owner",
        "pending",
        "source_data_pan",
        "source_data_sub_type",
        "source_data_type",
        "success",
    )

    def _expected_hmac(self, transaction: dict) -> str:
        parts = []
        for field in self.HMAC_FIELDS:
            value = transaction.get(field, "")
            if isinstance(value, bool):
                value = "true" if value else "false"
            parts.append(str(value))
        message = "".join(parts).encode()
        return hmac.new(
            (getattr(settings, "PAYMOB_HMAC_SECRET", "") or "").encode(),
            message,
            hashlib.sha512,
        ).hexdigest()

    def verify_and_parse(self, body: bytes, headers: dict) -> WebhookEvent:
        self._config()
        try:
            payload = json.loads(body.decode())
        except (ValueError, UnicodeDecodeError) as exc:
            raise InvalidSignature("The callback body is not JSON.") from exc
        transaction = payload.get("obj") or payload
        received = str(payload.get("hmac") or transaction.get("hmac") or "")
        if not received or not hmac.compare_digest(received, self._expected_hmac(transaction)):
            raise InvalidSignature("The Paymob HMAC does not match.")
        order_obj = transaction.get("order") or {}
        merchant_order = str(order_obj.get("merchant_order_id") or "")
        order_id = None
        if merchant_order.startswith("souq-"):
            try:
                order_id = int(merchant_order.split("-", 1)[1])
            except (IndexError, ValueError):
                order_id = None
        return WebhookEvent(
            provider=self.name,
            event_id=str(transaction.get("id", "")),
            order_id=order_id,
            reference=merchant_order,
            succeeded=bool(transaction.get("success")),
            amount=f"{int(transaction.get('amount_cents', 0)) / 100:.2f}",
            raw=payload,
        )

    def refund(self, payment, amount) -> RefundResult:
        config = self._config()
        auth = self._post("/auth/tokens", {"api_key": config["PAYMOB_API_KEY"]})
        result = self._post(
            "/acceptance/void_refund/refund",
            {
                "auth_token": auth["token"],
                "transaction_id": payment.provider_reference,
                "amount_cents": int(round(float(amount) * 100)),
            },
        )
        return RefundResult(ok=bool(result.get("success", True)), reference=str(result.get("id", "")))
