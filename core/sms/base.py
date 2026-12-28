from abc import ABC, abstractmethod
from dataclasses import dataclass


@dataclass
class SMSResult:
    ok: bool
    detail: str = ''


class SMSBackend(ABC):
    name = 'base'

    def is_configured(self):
        return True

    @abstractmethod
    def send(self, to, message):
        """Send `message` to `to` (already formatted per SMS_NUMBER_FORMAT).
        Return an SMSResult; may raise — send_sms() catches it."""
        ...
