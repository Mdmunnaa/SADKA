"""
Generic HTTP SMS backend — fits almost every Bangladeshi SMS provider,
because they all work the same way: call one URL with your API key, sender
ID, the number and the text.

Configure it entirely from .env (no code change), e.g.:

    SMS_BACKEND=http
    SMS_API_KEY=your-api-key
    SMS_SENDER_ID=your-approved-sender-id
    SMS_HTTP_URL=https://<provider>/api/send
    SMS_HTTP_METHOD=POST
    SMS_HTTP_PARAMS={"api_key": "{api_key}", "senderid": "{sender_id}", "number": "{to}", "message": "{message}"}
    SMS_HTTP_SUCCESS_TEXT=202
    SMS_NUMBER_FORMAT=880

The parameter NAMES ("api_key", "senderid", "number", "message" above) are
whatever your provider's documentation says — copy them from there. The
placeholders in curly braces are filled in by this backend:
    {to} {message} {api_key} {sender_id}

SMS_HTTP_SUCCESS_TEXT (optional): a piece of text that must appear in the
provider's response for the SMS to count as sent (many providers return
HTTP 200 even for errors, with a code like 202 = success in the body).
"""
import json
import logging

import requests
from django.conf import settings

from .base import SMSBackend, SMSResult

logger = logging.getLogger(__name__)


class HTTPSMSBackend(SMSBackend):
    name = 'http'
    timeout = 10

    def is_configured(self):
        return bool(settings.SMS_HTTP_URL)

    def _params(self, to, message):
        try:
            template = json.loads(settings.SMS_HTTP_PARAMS or '{}')
        except json.JSONDecodeError:
            raise ValueError('SMS_HTTP_PARAMS must be valid JSON')
        values = {
            'to': to,
            'message': message,
            'api_key': settings.SMS_API_KEY,
            'sender_id': settings.SMS_SENDER_ID,
        }
        params = {}
        for key, val in template.items():
            if isinstance(val, str):
                for name, real in values.items():
                    val = val.replace('{' + name + '}', real)
            params[key] = val
        return params

    def send(self, to, message):
        params = self._params(to, message)
        method = (settings.SMS_HTTP_METHOD or 'POST').upper()
        url = settings.SMS_HTTP_URL
        if method == 'GET':
            resp = requests.get(url, params=params, timeout=self.timeout)
        elif settings.SMS_HTTP_SEND_AS_JSON:
            resp = requests.post(url, json=params, timeout=self.timeout)
        else:
            resp = requests.post(url, data=params, timeout=self.timeout)
        body = resp.text[:1000]
        ok = 200 <= resp.status_code < 300
        success_text = settings.SMS_HTTP_SUCCESS_TEXT
        if ok and success_text:
            ok = success_text in body
        if not ok:
            logger.warning("SMS to %s failed: HTTP %s %s", to, resp.status_code, body[:200])
        return SMSResult(ok, f'HTTP {resp.status_code}: {body}')
