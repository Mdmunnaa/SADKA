from django.core.cache import cache

from .spam_protection import form_timestamp

GENERAL_FUND_SLUG = 'general-sadaqah-fund'


def spam_protection(request):
    """Makes {{ spam_form_timestamp }} available in every template — needed
    because the donation form (in base.html) is rendered on every page."""
    return {'spam_form_timestamp': form_timestamp()}


def payment_gateway_info(request):
    """Lets the donate modal (in base.html) know whether to show the manual
    'send money to this number, then enter your reference' fields, or the
    'you'll be taken to a secure payment page' message. Uses the same
    fallback-aware lookup donate() itself uses, so the modal never promises
    a gateway redirect that won't actually happen."""
    from donations.gateways import ManualGateway, get_active_gateway
    return {'payment_gateway_is_manual': isinstance(get_active_gateway(), ManualGateway)}


def general_fund_campaign(request):
    """The permanent 'সাধারণ সদকা তহবিল' campaign, for the navbar's
    'ডোনেট করুন' button. Cached for 5 minutes instead of one DB query on
    every page. None if it was deleted/renamed — base.html then links to
    the campaign list instead."""
    from campaigns.models import Campaign

    data = cache.get('ctx:general-fund')
    if data is None:
        campaign = Campaign.objects.filter(slug=GENERAL_FUND_SLUG).first()
        data = {}
        if campaign and campaign.is_accepting_donations:
            data = {
                'slug': campaign.slug, 'title': campaign.title,
                'bkash_number': campaign.bkash_number, 'nagad_number': campaign.nagad_number,
                'rocket_number': campaign.rocket_number,
            }
        cache.set('ctx:general-fund', data, 300)
    return {'general_fund_campaign': data or None}
