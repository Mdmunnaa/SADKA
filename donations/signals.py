"""
Keeps Campaign.raised_amount correct no matter HOW a donation changes —
verified, un-verified, amount edited, moved to another campaign, deleted
(including the admin's bulk delete) — and sends the donor a thank-you once,
right after the change is committed to the database.
"""
from django.db import transaction
from django.db.models.signals import post_delete, post_save
from django.dispatch import receiver

from .models import Donation
from .services import recalculate_campaign_total


@receiver(post_save, sender=Donation)
def donation_saved(sender, instance, created, raw=False, **kwargs):
    if raw:  # loaddata
        return
    # NOTE: post_save fires inside Donation.save(), before the instance's
    # "as loaded" snapshot is refreshed — so these still describe the
    # previous database state.
    old_campaign = instance.original_campaign_id
    recalculate_campaign_total(instance.campaign_id)
    if old_campaign and old_campaign != instance.campaign_id:
        recalculate_campaign_total(old_campaign)
    if instance.is_verified and not instance.was_verified:
        queue_verified_notification(instance)


@receiver(post_delete, sender=Donation)
def donation_deleted(sender, instance, **kwargs):
    recalculate_campaign_total(instance.campaign_id)


def queue_verified_notification(donation):
    if donation.is_verified and not donation.notified_at:
        pk = donation.pk

        def _send():
            from core.notify import notify_donation_verified
            notify_donation_verified(pk)

        transaction.on_commit(_send)
