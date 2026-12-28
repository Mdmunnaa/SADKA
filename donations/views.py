import logging

from django.contrib import messages
from django.core import signing
from django.core.cache import cache
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from campaigns.models import Campaign
from config.spam_protection import is_bot_submission, is_rate_limited

from .forms import DonationForm, RecurringSignupForm, first_error
from .gateways import ManualGateway, get_active_gateway, get_gateway_by_name
from .models import Donation, RecurringReminder
from .services import (
    DuplicateReference, can_view_donation, remember_donation_in_session,
    set_donation_status, verify_donation,
)
from .share_card import generate_share_card

logger = logging.getLogger(__name__)


@require_POST
def donate(request, slug):
    campaign = get_object_or_404(Campaign, slug=slug)

    if not campaign.is_accepting_donations:
        messages.error(request, 'এই ক্যাম্পেইনে এখন আর দান নেওয়া হচ্ছে না। অন্য কোনো চলমান ক্যাম্পেইনে দান করতে পারেন।')
        return redirect('campaign_list')
    if is_bot_submission(request):
        return redirect('campaign_detail', slug=slug)
    if is_rate_limited(request, 'donate', limit=8, window_seconds=600):
        messages.error(request, 'একটু পর আবার চেষ্টা করুন — অনেকগুলো অনুরোধ একসাথে জমা হয়েছে।')
        return redirect('campaign_detail', slug=slug)

    form = DonationForm(request.POST)
    if not form.is_valid():
        messages.error(request, first_error(form))
        return redirect('campaign_detail', slug=slug)
    data = form.cleaned_data

    user = request.user if request.user.is_authenticated else None
    profile = getattr(user, 'donor_profile', None) if user else None
    gateway = get_active_gateway()
    is_manual = isinstance(gateway, ManualGateway)

    donation = Donation.objects.create(
        campaign=campaign,
        user=user,
        donor_name=data['donor_name'] or (user.get_full_name() if user else ''),
        donor_phone=data['donor_phone'] or (profile.phone if profile else ''),
        # A logged-in donor's donation is always recorded under their own
        # account email — the form can't attach it to someone else's.
        donor_email=user.email if user else data['donor_email'],
        amount=data['amount'],
        payment_method=data['payment_method'] if is_manual else 'online',
        payment_reference=data['payment_reference'] if is_manual else '',
        is_anonymous=data['is_anonymous'],
        message=data['message'],
        gateway=gateway.name,
    )
    remember_donation_in_session(request, donation)

    if data['want_recurring']:
        RecurringReminder.objects.create(
            campaign=campaign,
            name=donation.donor_name,
            phone=donation.donor_phone,
            email=donation.donor_email,
            amount=donation.amount,
            frequency=data['recurring_frequency'],
            is_active=True,
        )

    if is_manual:
        return redirect('donation_success', tid=donation.transaction_id)

    # ── Automated payment gateway ──
    try:
        result = gateway.initiate(donation, request)
    except Exception:
        logger.exception('Gateway %s initiate failed for donation %s', gateway.name, donation.pk)
        result = {'mode': 'error'}
    if result.get('mode') == 'redirect':
        return redirect(result['url'])

    set_donation_status(donation, Donation.STATUS_FAILED)
    messages.error(request, 'পেমেন্ট পেজ খোলা যায়নি। একটু পর আবার চেষ্টা করুন — আপনার কোনো টাকা কাটা হয়নি।')
    return redirect('campaign_detail', slug=slug)


@never_cache
def donation_success(request, tid):
    donation = get_object_or_404(Donation.objects.select_related('campaign'), transaction_id=tid)
    if not can_view_donation(request, donation):
        raise Http404
    return render(request, 'donations/success.html', {'donation': donation})


def donation_share_card(request, tid):
    """
    A PNG "I donated" card. Verified donations: anyone with the (unguessable)
    link can load it — that's what sharing is for. Not-yet-verified ones:
    only the donor themselves, and the card is stamped "যাচাই চলছে".
    Rendered images are cached, so repeated loads cost no CPU.
    """
    donation = get_object_or_404(Donation.objects.select_related('campaign'), transaction_id=tid)
    if not donation.is_verified and not can_view_donation(request, donation):
        raise Http404
    show_amount = request.GET.get('amount') == '1' and not donation.is_anonymous

    cache_key = (f"sharecard:{donation.transaction_id.hex}:{int(show_amount)}:"
                 f"{int(donation.is_verified)}:{donation.campaign.raised_amount}")
    png = cache.get(cache_key)
    if png is None:
        if is_rate_limited(request, 'share_card', limit=40, window_seconds=600):
            return HttpResponse('Too many requests', status=429, content_type='text/plain')
        png = generate_share_card(donation, show_amount=show_amount).read()
        cache.set(cache_key, png, 60 * 60 * 24)
    response = HttpResponse(png, content_type='image/png')
    response['Cache-Control'] = 'public, max-age=3600' if donation.is_verified else 'private, no-store'
    return response


def recurring_signup(request):
    """Standalone page for setting up a recurring sadaqah reminder (not tied to one donation)."""
    if request.method == 'POST':
        if is_bot_submission(request):
            return redirect('recurring_signup')
        if is_rate_limited(request, 'recurring_signup', limit=5, window_seconds=3600):
            messages.error(request, 'একটু পর আবার চেষ্টা করুন।')
            return redirect('recurring_signup')

        form = RecurringSignupForm(request.POST)
        if not form.is_valid():
            messages.error(request, first_error(form))
            return redirect('recurring_signup')
        data = form.cleaned_data
        RecurringReminder.objects.create(
            campaign=data['campaign'],
            name=data['name'].strip(),
            phone=data['phone'],
            email=data['email'],
            amount=data['amount'],
            frequency=data['frequency'],
            is_active=True,
        )
        messages.success(request, 'আপনার রিকারিং সদকা রিমাইন্ডার সফলভাবে সেট করা হয়েছে! জাযাকাল্লাহ খায়রান।')
        return redirect('recurring_signup')

    campaigns = Campaign.objects.accepting_donations()
    return render(request, 'donations/recurring_signup.html', {'campaigns': campaigns})


# ── Stop recurring reminders (link in every reminder) ──

_REMINDER_SALT = 'sadka.reminder-unsubscribe'


def reminder_unsubscribe_token(reminder):
    return signing.dumps(reminder.pk, salt=_REMINDER_SALT)


def recurring_unsubscribe(request, token):
    try:
        pk = signing.loads(token, salt=_REMINDER_SALT)
    except signing.BadSignature:
        raise Http404
    reminder = get_object_or_404(RecurringReminder, pk=pk)
    done = False
    if request.method == 'POST':
        reminder.is_active = False
        reminder.save(update_fields=['is_active'])
        done = True
    return render(request, 'donations/recurring_unsubscribe.html', {'reminder': reminder, 'done': done})


# ── Payment gateway callbacks ──
# Only reached once a real gateway (aamarpay/sslcommerz) is configured and a
# donor was redirected there. These requests come from the gateway / the
# donor's browser on the gateway's site, so they are CSRF-exempt — which is
# why nothing here trusts the POSTed data: every success is re-checked
# server-to-server by the gateway adapter, and must match the donation's
# own amount, currency and transaction id.
#
# These views deliberately never touch request.session: the gateway's POST
# arrives without the donor's session cookie, and writing to the session
# here would replace (log out) the donor's real session.

def _apply_gateway_result(gateway_name, result):
    donation = result.get('donation')
    if not donation or donation.gateway != gateway_name:
        return donation, False
    amount_ok = result.get('amount') is not None and result['amount'] == donation.amount
    if result.get('success') and amount_ok:
        if donation.is_verified:
            return donation, True
        try:
            verify_donation(
                donation,
                gateway_txn_id=result.get('gateway_txn_id', ''),
                gateway_val_id=result.get('gateway_val_id') or None,
            )
            return donation, True
        except DuplicateReference:
            logger.warning('Gateway %s: replayed/duplicate payment id for donation %s', gateway_name, donation.pk)
            return donation, False
    if result.get('success') and not amount_ok:
        logger.warning('Gateway %s: amount mismatch for donation %s (paid %s, pledged %s)',
                       gateway_name, donation.pk, result.get('amount'), donation.amount)
    return donation, False


@csrf_exempt
def payment_success(request, gateway_name):
    gateway = get_gateway_by_name(gateway_name)
    if not gateway or isinstance(gateway, ManualGateway):
        return redirect('home')

    donation, ok = _apply_gateway_result(gateway_name, gateway.handle_callback(request))
    if ok:
        return redirect('donation_success', tid=donation.transaction_id)
    messages.error(request, 'পেমেন্ট নিশ্চিত করা যায়নি। টাকা কাটা হয়ে থাকলে আমাদের সাথে যোগাযোগ করুন — আমরা যাচাই করে দেব।')
    if donation:
        return redirect('campaign_detail', slug=donation.campaign.slug)
    return redirect('home')


def _mark_unpaid(gateway_name, request, status):
    gateway = get_gateway_by_name(gateway_name)
    if not gateway or isinstance(gateway, ManualGateway):
        return None
    result = gateway.handle_callback(request)
    donation = result.get('donation')
    if donation and donation.gateway == gateway_name and donation.status == Donation.STATUS_PENDING:
        # Safe even if forged: a real payment is still verified later by the
        # IPN / success callback, which can move it from failed to verified.
        set_donation_status(donation, status)
    return donation


@csrf_exempt
def payment_fail(request, gateway_name):
    donation = _mark_unpaid(gateway_name, request, Donation.STATUS_FAILED)
    messages.error(request, 'দুঃখিত, পেমেন্টটি সম্পন্ন হয়নি। অনুগ্রহ করে আবার চেষ্টা করুন।')
    if donation:
        return redirect('campaign_detail', slug=donation.campaign.slug)
    return redirect('home')


@csrf_exempt
def payment_cancel(request, gateway_name):
    donation = _mark_unpaid(gateway_name, request, Donation.STATUS_CANCELLED)
    messages.info(request, 'পেমেন্ট বাতিল করা হয়েছে।')
    if donation:
        return redirect('campaign_detail', slug=donation.campaign.slug)
    return redirect('home')


@csrf_exempt
def payment_ipn(request, gateway_name):
    """Server-to-server notification — the reliable confirmation channel that
    still works if the donor closes the tab right after paying."""
    gateway = get_gateway_by_name(gateway_name)
    if not gateway or isinstance(gateway, ManualGateway):
        return HttpResponse('unknown gateway', status=404, content_type='text/plain')
    _apply_gateway_result(gateway_name, gateway.handle_callback(request))
    return HttpResponse('OK', content_type='text/plain')
