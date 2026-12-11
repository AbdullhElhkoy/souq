"""The manual provider: an admin marks an order paid by hand.

Kept for testing and for the first days of a pilot. It has no gateway, so it
has no webhook: `verify_and_parse` refuses.
"""

from .base import (
    InvalidSignature,
    PaymentIntent,
    PaymentProvider,
    ProviderNotConfigured,
    RefundResult,
)


class ManualProvider(PaymentProvider):
    name = "manual"

    def create_intent(self, order, method: str, return_url: str = "") -> PaymentIntent:
        return PaymentIntent(
            provider=self.name,
            reference=f"manual-{order.id}",
            checkout_url="",
        )

    def verify_and_parse(self, body: bytes, headers: dict):
        raise InvalidSignature("The manual provider has no callbacks.")

    def refund(self, payment, amount) -> RefundResult:
        return RefundResult(
            ok=True,
            reference=f"manual-refund-{payment.id}",
            message="recorded by hand; the money moves outside سوق",
        )
