"""
SMS gateway abstraction — same idea as donations/gateways/ for payments:
the rest of the code only ever calls `send_sms(phone, text)`. Which provider
actually delivers it is decided by settings (SMS_BACKEND), so plugging in a
real SMS provider later is a `.env` change, not a code change.

    SMS_BACKEND=console   (default) — write the SMS to the log, send nothing
    SMS_BACKEND=smsgatewaybd — SMS Gateway BD; chosen automatically when
                            SMS_GATEWAY_CLIENT_ID and SMS_GATEWAY_API_KEY are set
    SMS_BACKEND=http      — any provider with an HTTP API (most BD providers);
                            see core/sms/http.py and .env.example

Adding a provider with an unusual API: create a new file in this package
with a class implementing SMSBackend.send(), and add it to BACKENDS below.
"""
import logging

from django.conf import settings

from core.utils import format_bd_phone, normalize_bd_phone

from .base import SMSResult
from .console import ConsoleSMSBackend
from .http import HTTPSMSBackend
from .smsgatewaybd import SMSGatewayBDBackend

logger = logging.getLogger(__name__)

BACKENDS = {
    'console': ConsoleSMSBackend,
    'http': HTTPSMSBackend,
    'smsgatewaybd': SMSGatewayBDBackend,
}


def get_sms_backend():
    name = getattr(settings, 'SMS_BACKEND', 'console')
    backend_cls = BACKENDS.get(name)
    if backend_cls is None:
        logger.error("Unknown SMS_BACKEND %r — falling back to console", name)
        backend_cls = ConsoleSMSBackend
    backend = backend_cls()
    if not backend.is_configured():
        logger.warning("SMS backend %r is not fully configured — using console", name)
        return ConsoleSMSBackend()
    return backend


def send_sms(phone, message, purpose=''):
    """Send one SMS. Never raises: returns True/False and records an SMSLog
    row, so a provider outage can never break a page or admin action."""
    from core.models import SMSLog

    local = normalize_bd_phone(phone)
    if not local:
        logger.info("Skipping SMS to invalid number %r", phone)
        return False
    backend = get_sms_backend()
    fmt = getattr(backend, 'number_format', None) or getattr(settings, 'SMS_NUMBER_FORMAT', '880')
    to = format_bd_phone(local, fmt)
    try:
        result = backend.send(to, message)
    except Exception as exc:  # defensive: a broken backend must not raise
        logger.exception("SMS backend crashed")
        result = SMSResult(False, f'error: {exc}')
    try:
        SMSLog.objects.create(
            to=to, message=message, purpose=purpose[:50],
            backend=backend.name, success=result.ok, response=(result.detail or '')[:2000],
        )
    except Exception:
        logger.exception("Could not write SMSLog")
    return result.ok
