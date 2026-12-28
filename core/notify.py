"""
Messages the site sends to people (SMS + email). Every function here is
safe to call from a request: failures are logged, never raised.

Until SMS_BACKEND / EMAIL_HOST are configured, SMS go to the log and the
SMS লগ table, and emails go to the log — so everything already works
end-to-end in testing, and turning on the real providers later is only a
.env change.
"""
import logging

from django.conf import settings
from django.core.mail import EmailMessage, send_mail
from django.urls import reverse
from django.utils import timezone

from core.sms import send_sms

logger = logging.getLogger(__name__)


def site_name():
    try:
        from core.models import SiteSettings
        return SiteSettings.load().org_name
    except Exception:
        return 'সহায়.bd'


def absolute_url(path):
    return f"{settings.SITE_URL}{path}"


def notify_donation_verified(donation_id):
    """Thank the donor once their donation is verified: an SMS (if they
    gave a phone number) and an email with the PDF receipt attached (if
    they gave an email). Marks the donation so it's never sent twice."""
    from donations.models import Donation

    try:
        donation = Donation.objects.select_related('campaign').get(pk=donation_id)
    except Donation.DoesNotExist:
        return
    if not donation.is_verified or donation.notified_at:
        return

    # Claim the "notified" slot first so two quick saves can't double-send.
    claimed = Donation.objects.filter(pk=donation.pk, notified_at__isnull=True).update(notified_at=timezone.now())
    if not claimed:
        return

    name = site_name()
    amount = f"{donation.amount:,.0f}"
    title = donation.campaign.title

    if settings.NOTIFY_DONOR_SMS_ON_VERIFY and donation.donor_phone:
        text = f"আপনার ৳{amount} দান \"{title[:40]}\" ক্যাম্পেইনে যাচাই হয়েছে। জাযাকাল্লাহ খায়রান। — {name}"
        send_sms(donation.donor_phone, text, purpose='donation_verified')

    if settings.NOTIFY_DONOR_EMAIL_ON_VERIFY and donation.donor_email:
        try:
            from accounts.receipt import generate_receipt_pdf

            body = (
                f"আসসালামু আলাইকুম {donation.display_name},\n\n"
                f"আপনার ৳{amount} দান \"{title}\" ক্যাম্পেইনে যাচাই করা হয়েছে। "
                f"আপনার রসিদ এই ইমেইলের সাথে সংযুক্ত করা হলো।\n\n"
                f"ক্যাম্পেইন দেখুন: {absolute_url(reverse('campaign_detail', args=[donation.campaign.slug]))}\n\n"
                f"জাযাকাল্লাহ খায়রান।\n{name}"
            )
            msg = EmailMessage(
                subject=f"{name} — আপনার দান যাচাই হয়েছে (রসিদ #{donation.pk:06d})",
                body=body,
                to=[donation.donor_email],
            )
            msg.attach(f"receipt-{donation.pk:06d}.pdf", generate_receipt_pdf(donation).getvalue(), 'application/pdf')
            msg.send(fail_silently=False)
        except Exception:
            logger.exception("Could not email receipt for donation %s", donation.pk)


def send_reminder(reminder):
    """One recurring-sadaqah reminder (SMS and/or email) with the donate
    link and a one-click way to stop future reminders."""
    from donations.views import reminder_unsubscribe_token

    name = site_name()
    if reminder.campaign_id and reminder.campaign.is_accepting_donations:
        link = absolute_url(reverse('campaign_detail', args=[reminder.campaign.slug]))
        target = reminder.campaign.title
    else:
        link = absolute_url(reverse('home'))
        target = 'সাধারণ সদকা'
    stop_link = absolute_url(reverse('recurring_unsubscribe', args=[reminder_unsubscribe_token(reminder)]))
    amount = f"{reminder.amount:,.0f}"
    sent = False

    if reminder.phone:
        text = f"{name}: আপনার {reminder.get_frequency_display()} সদকা ৳{amount} ({target[:30]}) দেওয়ার সময় হয়েছে। {link}"
        sent = send_sms(reminder.phone, text, purpose='recurring_reminder') or sent

    if reminder.email:
        body = (
            f"আসসালামু আলাইকুম{(' ' + reminder.name) if reminder.name else ''},\n\n"
            f"আপনার {reminder.get_frequency_display()} সদকা ৳{amount} ({target}) দেওয়ার সময় হয়েছে।\n"
            f"দান করুন: {link}\n\n"
            f"আর রিমাইন্ডার না চাইলে: {stop_link}\n\n{name}"
        )
        try:
            send_mail(f"{name} — সদকার রিমাইন্ডার", body, None, [reminder.email])
            sent = True
        except Exception:
            logger.exception("Could not email reminder %s", reminder.pk)
    return sent
