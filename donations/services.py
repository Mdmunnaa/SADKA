"""
The few operations that change money-related state live here, so the admin,
the payment-gateway callbacks and management commands all go through the
same code path (and the same safety checks).
"""
import logging

from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from campaigns.models import Campaign

from .models import Donation

logger = logging.getLogger(__name__)


def recalculate_campaign_total(campaign_id):
    """raised_amount = sum of verified donations. Uses .update() so the
    campaign's own save() (slug, image processing) never runs here."""
    if not campaign_id:
        return
    total = Donation.objects.filter(campaign_id=campaign_id, is_verified=True).aggregate(
        t=Sum('amount'))['t'] or 0
    Campaign.objects.filter(pk=campaign_id).update(raised_amount=total)
    cache.delete('home:stats')


class DuplicateReference(Exception):
    """The TrxID is already attached to another verified donation."""


def verify_donation(donation, by_user=None, gateway_txn_id='', gateway_val_id=None):
    """Mark a donation verified (idempotent). Raises DuplicateReference if
    the same TrxID already backs another verified donation, or if the
    gateway's payment id was already used."""
    if donation.is_verified:
        return False
    if donation.payment_reference and donation.duplicate_reference_qs.filter(is_verified=True).exists():
        raise DuplicateReference(donation.payment_reference)
    donation.status = Donation.STATUS_VERIFIED
    donation.verified_at = timezone.now()
    if by_user is not None and getattr(by_user, 'is_authenticated', False):
        donation.verified_by = by_user
    if gateway_txn_id:
        donation.payment_reference = gateway_txn_id
    if gateway_val_id:
        donation.gateway_val_id = gateway_val_id
    try:
        with transaction.atomic():
            donation.save()
    except IntegrityError as exc:
        logger.warning('Refused to verify donation %s: %s', donation.pk, exc)
        donation.refresh_from_db()
        raise DuplicateReference(gateway_val_id or donation.payment_reference) from exc
    return True


def set_donation_status(donation, status, by_user=None):
    """Move a donation to pending/rejected/failed/cancelled."""
    if donation.status == status:
        return False
    donation.status = status
    if status != Donation.STATUS_VERIFIED:
        donation.verified_at = None
        donation.verified_by = by_user if status == Donation.STATUS_REJECTED and by_user else None
    donation.save()
    return True


def claim_guest_donations(user):
    """After a user proves they own their email address, attach the donations
    they made as a guest with that email to their account."""
    if not user.email:
        return 0
    return Donation.objects.filter(user__isnull=True, donor_email__iexact=user.email).update(user=user)


def remember_donation_in_session(request, donation):
    """Lets a guest donor see their own thank-you page / share card later in
    the same browser — and nobody else."""
    key = 'my_donations'
    items = [t for t in request.session.get(key, []) if t != donation.transaction_id.hex]
    items.append(donation.transaction_id.hex)
    request.session[key] = items[-20:]


def can_view_donation(request, donation):
    if request.user.is_authenticated and (request.user.is_staff or donation.user_id == request.user.pk):
        return True
    return donation.transaction_id.hex in request.session.get('my_donations', [])
