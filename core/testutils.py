"""Helpers shared by the test suites (not used by the site itself)."""
import time
from decimal import Decimal

from django.core import signing

from campaigns.models import Campaign
from config.spam_protection import _SIGNER_SALT


def spam_fields(age_seconds=30):
    """The hidden anti-spam fields a real browser would submit."""
    return {
        'website_url': '',
        'form_rendered_at': signing.dumps(int(time.time()) - age_seconds, salt=_SIGNER_SALT),
    }


def make_campaign(**kwargs):
    defaults = {
        'title': 'রহিমের চিকিৎসা সহায়তা',
        'description': 'বিবরণ',
        'target_amount': Decimal('10000'),
        'bkash_number': '01700000000',
    }
    defaults.update(kwargs)
    return Campaign.objects.create(**defaults)
