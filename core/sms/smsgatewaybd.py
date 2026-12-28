"""
SMS Gateway BD (smsgateway.com.bd) — the provider already used by SellPunch
and Edumi. Same keys work here:

    SMS_GATEWAY_CLIENT_ID=...
    SMS_GATEWAY_API_KEY=...

With both set, settings.SMS_BACKEND becomes 'smsgatewaybd' by itself.
Non-masking (no sender ID). Numbers are sent as 01XXXXXXXXX.
"""
import logging

import requests
from django.conf import settings

from .base import SMSBackend, SMSResult

logger = logging.getLogger(__name__)

GATEWAY_URL = 'https://api.smsgateway.com.bd/api/send-message'


class SMSGatewayBDBackend(SMSBackend):
    name = 'smsgatewaybd'
    timeout = 20
    number_format = '01'

    def is_configured(self):
        return bool(settings.SMS_GATEWAY_CLIENT_ID and settings.SMS_GATEWAY_API_KEY)

    def send(self, to, message):
        payload = {
            'client_id': settings.SMS_GATEWAY_CLIENT_ID,
            'key': settings.SMS_GATEWAY_API_KEY,
            'recipient': to,
            'message': message,
        }
        resp = requests.post(GATEWAY_URL, json=payload, timeout=self.timeout,
                             headers={'Accept': 'application/json'})
        try:
            data = resp.json()
        except ValueError:
            return SMSResult(False, f'HTTP {resp.status_code}: {resp.text[:300]}')
        ok = data.get('response_code') == 200
        detail = str(data.get('message') or data.get('error') or data)[:300]
        if not ok:
            logger.warning('SMS Gateway BD refused SMS to %s: %s', to, detail)
        return SMSResult(ok, f'HTTP {resp.status_code}: {detail}')
