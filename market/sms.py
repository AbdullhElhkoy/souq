"""Pluggable SMS delivery.

Everything goes through a class with a single `send(phone, message)` method,
chosen by the `SMS_BACKEND` setting. Development uses `ConsoleSMSBackend`,
which prints the message to the runserver console and the log instead of
sending anything.

TODO(real gateway): when a provider is chosen (Vodafone Egypt SMS API, Twilio,
Vonage, Msegat, ...), add a backend class here that calls it, keep the API key
in an environment variable, and set SMS_BACKEND to that class in production.
Until then nothing leaves the machine, on purpose.
"""

import logging

from django.conf import settings
from django.utils.module_loading import import_string

logger = logging.getLogger("market.sms")


class BaseSMSBackend:
    """Send a short text message to one phone number."""

    def send(self, phone: str, message: str) -> bool:
        raise NotImplementedError


class ConsoleSMSBackend(BaseSMSBackend):
    """Development backend: the message goes to the console and the log.

    This is the default so a fresh checkout can log in without any provider
    account. It must never be the production backend.
    """

    def send(self, phone: str, message: str) -> bool:
        line = f"[DEV SMS] to {phone}: {message}"
        logger.warning(line)
        print(line, flush=True)
        return True


class LocmemSMSBackend(BaseSMSBackend):
    """Keeps messages in memory so tests can read the code. Not for production."""

    outbox: list = []

    def send(self, phone: str, message: str) -> bool:
        LocmemSMSBackend.outbox.append({"phone": phone, "message": message})
        return True

    @classmethod
    def reset(cls):
        cls.outbox = []

    @classmethod
    def last_code(cls, phone: str) -> str:
        """Pull the code out of the last message sent to a phone."""
        for item in reversed(cls.outbox):
            if item["phone"] == phone:
                for token in item["message"].split():
                    cleaned = token.strip(".,;:!()")
                    if cleaned.isdigit() and len(cleaned) >= 4:
                        return cleaned
        raise LookupError(f"No SMS with a code was sent to {phone}")


class UnconfiguredGatewaySMSBackend(BaseSMSBackend):
    """Placeholder for the real gateway. Raises until it is implemented."""

    def send(self, phone: str, message: str) -> bool:
        raise NotImplementedError(
            "No SMS gateway is wired up yet. Implement a backend in market/sms.py "
            "and point SMS_BACKEND at it."
        )


def get_sms_backend() -> BaseSMSBackend:
    path = getattr(settings, "SMS_BACKEND", "market.sms.ConsoleSMSBackend")
    backend_class = import_string(path)
    return backend_class()
