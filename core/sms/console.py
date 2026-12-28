import logging

from .base import SMSBackend, SMSResult

logger = logging.getLogger('sms')


class ConsoleSMSBackend(SMSBackend):
    """Default until a real provider is configured: the SMS is only written
    to the log (and to the SMS লগ table in admin) — nothing is sent."""
    name = 'console'

    def send(self, to, message):
        logger.info("[SMS not sent — console backend] to=%s message=%s", to, message)
        return SMSResult(True, 'console: logged only, not sent')
