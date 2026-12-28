"""
Lightweight, dependency-free spam protection for public-facing forms
(donation, volunteer signup, comments, registration, recurring reminders) —
no external CAPTCHA service, no extra JS, three techniques stacked together:

1. Honeypot field — an input real visitors never see (hidden off-screen
   with CSS) or fill in. Most unsophisticated bots fill in every field.

2. Timing check — a hidden timestamp set when the form is first rendered.
   A submission that arrives faster than a human could type is a script.
   The timestamp is signed, so a bot can't just send an old number.

3. Per-IP rate limiting — even a bot that clears both checks above can't
   flood a form from the same address. Uses the shared cache (see
   CACHES in settings), so the limit holds across all worker processes.
"""
import time

from django.core import signing
from django.core.cache import cache

from .security_utils import get_client_ip

HONEYPOT_FIELD = 'website_url'
TIMESTAMP_FIELD = 'form_rendered_at'
MIN_SUBMIT_SECONDS = 2
MAX_FORM_AGE_SECONDS = 60 * 60 * 24  # a form left open for over a day is re-rendered
_SIGNER_SALT = 'sadka.form-timestamp'


def form_timestamp():
    """Signed 'rendered at' value for the hidden TIMESTAMP_FIELD input."""
    return signing.dumps(int(time.time()), salt=_SIGNER_SALT)


def is_bot_submission(request):
    """True if this POST looks automated: the honeypot field was filled in,
    the timestamp is missing/forged, or it arrived faster than any real
    person could have filled the form."""
    if request.POST.get(HONEYPOT_FIELD, '').strip():
        return True
    raw = request.POST.get(TIMESTAMP_FIELD, '')
    try:
        rendered_at = int(signing.loads(raw, salt=_SIGNER_SALT, max_age=MAX_FORM_AGE_SECONDS))
    except (signing.BadSignature, TypeError, ValueError):
        return True  # missing/tampered/expired timestamp is itself suspicious
    if time.time() - rendered_at < MIN_SUBMIT_SECONDS:
        return True
    return False


def hit_rate_limit(key, limit, window_seconds):
    """Count one attempt for `key`; True if the limit is now exceeded."""
    cache_key = f"ratelimit:{key}"
    if cache.add(cache_key, 1, timeout=window_seconds):
        return False
    try:
        count = cache.incr(cache_key)
    except ValueError:  # expired between add() and incr()
        cache.set(cache_key, 1, timeout=window_seconds)
        return False
    return count > limit


def is_rate_limited(request, key_prefix, limit=5, window_seconds=600):
    """True if this IP has already made more than `limit` submissions to this
    particular form within the last `window_seconds`."""
    ip = get_client_ip(request) or 'unknown'
    return hit_rate_limit(f"{key_prefix}:{ip}", limit, window_seconds)
