"""The payment provider contract.

Everything the rest of the app needs from a gateway lives here, so swapping the
fake provider for Paymob is a settings change and nothing else.
"""

from dataclasses import dataclass, field


class PaymentProviderError(Exception):
    """Something the caller should show as a plain failure."""


class ProviderNotConfigured(PaymentProviderError):
    """The provider needs keys that are not in the settings yet."""


class InvalidSignature(PaymentProviderError):
    """A callback that did not carry a signature we can trust."""


@dataclass
class PaymentIntent:
    provider: str
    reference: str
    checkout_url: str = ""
    extra: dict = field(default_factory=dict)


@dataclass
class WebhookEvent:
    """A verified callback, already parsed into our own terms."""

    provider: str
    event_id: str
    order_id: int | None
    reference: str
    succeeded: bool
    amount: str
    raw: dict = field(default_factory=dict)


@dataclass
class RefundResult:
    ok: bool
    reference: str = ""
    message: str = ""


class PaymentProvider:
    """One gateway. Implementations must never touch the ledger themselves."""

    name = "base"

    def create_intent(self, order, method: str, return_url: str = "") -> PaymentIntent:
        raise NotImplementedError

    def verify_and_parse(self, body: bytes, headers: dict) -> WebhookEvent:
        raise NotImplementedError

    def refund(self, payment, amount) -> RefundResult:
        raise NotImplementedError

    def webhook_path(self) -> str:
        return f"/api/payments/webhook/{self.name}/"
