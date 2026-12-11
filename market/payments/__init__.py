"""Which payment provider is active, and one way to ask for it."""

from django.conf import settings

from .base import (
    InvalidSignature,
    PaymentIntent,
    PaymentProvider,
    PaymentProviderError,
    ProviderNotConfigured,
    RefundResult,
    WebhookEvent,
)
from .fake import FakeProvider, sign as fake_sign
from .manual import ManualProvider
from .paymob import PaymobProvider

PROVIDERS = {
    "fake": FakeProvider,
    "manual": ManualProvider,
    "paymob": PaymobProvider,
}


def get_provider(name: str | None = None) -> PaymentProvider:
    key = (name or getattr(settings, "PAYMENT_PROVIDER", "fake")).strip().lower()
    try:
        return PROVIDERS[key]()
    except KeyError:
        raise ProviderNotConfigured(
            f"Unknown payment provider '{key}'. Use one of: {', '.join(PROVIDERS)}."
        )


__all__ = [
    "FakeProvider",
    "InvalidSignature",
    "ManualProvider",
    "PaymentIntent",
    "PaymentProvider",
    "PaymentProviderError",
    "PaymobProvider",
    "ProviderNotConfigured",
    "RefundResult",
    "WebhookEvent",
    "fake_sign",
    "get_provider",
]
