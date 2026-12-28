import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import SMSLog
from core.testutils import make_campaign, spam_fields
from donations.gateways.sslcommerz import SSLCommerzGateway
from donations.models import Donation, RecurringReminder
from donations.services import DuplicateReference, verify_donation


class DonateFormTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()
        self.url = reverse('donate', args=[self.campaign.slug])

    def post(self, client=None, **data):
        payload = {**spam_fields(), 'amount': '500', 'donor_name': 'করিম', 'payment_method': 'bkash'}
        payload.update(data)
        return (client or self.client).post(self.url, payload)

    def test_valid_donation_goes_to_private_success_page(self):
        resp = self.post(payment_reference=' ab12 cd ')
        donation = Donation.objects.get()
        self.assertEqual(donation.status, Donation.STATUS_PENDING)
        self.assertEqual(donation.payment_reference, 'AB12CD')
        self.assertRedirects(resp, reverse('donation_success', args=[donation.transaction_id]))
        self.assertEqual(self.client.get(resp.url).status_code, 200)
        # Another visitor can't open it, and sequential ids no longer exist.
        self.assertEqual(Client().get(resp.url).status_code, 404)
        self.assertEqual(Client().get(f'/donation/success/{donation.pk}/').status_code, 404)

    def test_huge_amount_rejected_and_admin_keeps_working(self):
        self.post(amount='99999999999999')
        self.assertFalse(Donation.objects.exists())
        admin = User.objects.create_superuser('boss', 'boss@example.com', 'Str0ng-pass-123')
        c = Client()
        c.force_login(admin)
        self.assertEqual(c.get(reverse('admin:donations_donation_changelist')).status_code, 200)
        self.assertEqual(c.get(reverse('admin_dashboard')).status_code, 200)

    def test_amount_limits_and_bad_numbers(self):
        for bad in ['5', 'nan', 'inf', '-100', 'abc', '']:
            self.post(amount=bad)
        self.assertFalse(Donation.objects.exists())

    def test_bengali_digits_accepted(self):
        self.post(amount='৫০০', donor_phone='০১৭১২৩৪৫৬৭৮')
        d = Donation.objects.get()
        self.assertEqual(d.amount, Decimal('500'))
        self.assertEqual(d.donor_phone, '01712345678')

    def test_unknown_payment_method_rejected(self):
        self.post(payment_method='hacked<script>')
        self.assertFalse(Donation.objects.exists())

    def test_closed_campaigns_refuse_donations(self):
        self.campaign.status = 'paused'
        self.campaign.save()
        self.post()
        self.campaign.status = 'active'
        self.campaign.deadline = timezone.localdate() - datetime.timedelta(days=1)
        self.campaign.save()
        self.post()
        self.assertFalse(Donation.objects.exists())

    def test_get_not_allowed(self):
        self.assertEqual(self.client.get(self.url).status_code, 405)

    def test_bot_submissions_ignored(self):
        self.client.post(self.url, {'amount': '500', 'website_url': 'spam', 'form_rendered_at': 'x'})
        self.client.post(self.url, {**spam_fields(age_seconds=0), 'amount': '500'})
        self.client.post(self.url, {'amount': '500', 'website_url': '', 'form_rendered_at': '1000000000'})
        self.assertFalse(Donation.objects.exists())

    def test_logged_in_donation_belongs_to_account(self):
        user = User.objects.create_user('me@example.com', 'me@example.com', 'Str0ng-pass-123')
        c = Client()
        c.force_login(user)
        self.post(client=c, donor_email='someone-else@example.com')
        d = Donation.objects.get()
        self.assertEqual(d.user, user)
        self.assertEqual(d.donor_email, 'me@example.com')

    def test_reference_already_verified_is_refused(self):
        Donation.objects.create(campaign=self.campaign, amount=100, payment_method='bkash',
                                payment_reference='TRX1', status=Donation.STATUS_VERIFIED)
        self.post(payment_reference='trx1')
        self.assertEqual(Donation.objects.count(), 1)

    def test_rate_limit_not_bypassed_by_forwarded_for_header(self):
        for i in range(12):
            self.client.post(self.url, {**spam_fields(), 'amount': '50'}, HTTP_X_FORWARDED_FOR=f'10.0.0.{i}')
        self.assertEqual(Donation.objects.count(), 8)


class RaisedAmountTests(TestCase):
    def setUp(self):
        cache.clear()
        self.a = make_campaign(title='A')
        self.b = make_campaign(title='B')

    def raised(self, c):
        c.refresh_from_db()
        return c.raised_amount

    def test_total_follows_every_change(self):
        d = Donation.objects.create(campaign=self.a, amount=500)
        self.assertEqual(self.raised(self.a), 0)
        d.status = Donation.STATUS_VERIFIED
        d.save()
        self.assertEqual(self.raised(self.a), 500)
        d.amount = 700
        d.save()
        self.assertEqual(self.raised(self.a), 700)
        d.campaign = self.b
        d.save()
        self.assertEqual(self.raised(self.a), 0)
        self.assertEqual(self.raised(self.b), 700)
        d.is_verified = False  # old-style toggle still works
        d.save()
        self.assertEqual(d.status, Donation.STATUS_PENDING)
        self.assertEqual(self.raised(self.b), 0)
        d.status = Donation.STATUS_VERIFIED
        d.save()
        Donation.objects.filter(pk=d.pk).delete()  # bulk delete path
        self.assertEqual(self.raised(self.b), 0)

    def test_campaign_with_donations_cannot_be_deleted(self):
        from django.db.models import ProtectedError
        Donation.objects.create(campaign=self.a, amount=100)
        with self.assertRaises(ProtectedError):
            self.a.delete()

    def test_same_trxid_cannot_back_two_verified_donations(self):
        d1 = Donation.objects.create(campaign=self.a, amount=100, payment_reference='X1')
        d2 = Donation.objects.create(campaign=self.a, amount=100, payment_reference='x 1')
        verify_donation(d1)
        with self.assertRaises(DuplicateReference):
            verify_donation(d2)
        d2.status = Donation.STATUS_VERIFIED
        with self.assertRaises(IntegrityError), transaction.atomic():
            d2.save()
        self.assertEqual(self.raised(self.a), 100)


class ShareCardTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()

    def test_unverified_card_private_verified_card_public(self):
        self.client.post(reverse("donate", args=[self.campaign.slug]),
                                {**spam_fields(), 'amount': '500', 'donor_name': 'Karim'})
        d = Donation.objects.get()
        url = reverse('donation_share_card', args=[d.transaction_id])
        self.assertEqual(self.client.get(url).status_code, 200)  # owner (session)
        self.assertEqual(Client().get(url + '?amount=1').status_code, 404)
        verify_donation(d)
        r = Client().get(url)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['Content-Type'], 'image/png')


@override_settings(ACTIVE_PAYMENT_GATEWAY='sslcommerz', SSLCOMMERZ_STORE_ID='s', SSLCOMMERZ_STORE_PASSWORD='p')
class SSLCommerzCallbackTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()
        self.d1 = Donation.objects.create(campaign=self.campaign, amount=Decimal('1000'), gateway='sslcommerz',
                                          payment_method='online')
        self.d2 = Donation.objects.create(campaign=self.campaign, amount=Decimal('1000'), gateway='sslcommerz',
                                          payment_method='online')

    def callback(self, donation, val_id, check, path='payment_success'):
        with mock.patch.object(SSLCommerzGateway, '_validate', return_value=check):
            return self.client.post(reverse(path, args=['sslcommerz']),
                                    {'tran_id': donation.transaction_id.hex, 'val_id': val_id})

    def valid(self, donation, **over):
        data = {'status': 'VALID', 'tran_id': donation.transaction_id.hex, 'amount': '1000.00',
                'currency_type': 'BDT'}
        data.update(over)
        return data

    def test_valid_payment_verifies(self):
        self.callback(self.d1, 'V1', self.valid(self.d1))
        self.d1.refresh_from_db()
        self.assertTrue(self.d1.is_verified)
        self.assertEqual(self.d1.gateway_val_id, 'sslcommerz:V1')

    def test_validation_for_other_transaction_rejected(self):
        self.callback(self.d2, 'V1', self.valid(self.d1))  # d1's validation sent for d2
        self.d2.refresh_from_db()
        self.assertFalse(self.d2.is_verified)

    def test_same_payment_cannot_verify_two_donations(self):
        self.callback(self.d1, 'V1', self.valid(self.d1))
        # Attacker replays d1's val_id but makes the gateway answer look like d2's
        self.callback(self.d2, 'V1', self.valid(self.d2))
        self.d2.refresh_from_db()
        self.assertFalse(self.d2.is_verified)

    def test_amount_or_currency_mismatch_rejected(self):
        self.callback(self.d1, 'V1', self.valid(self.d1, amount='10.00'))
        self.callback(self.d2, 'V2', self.valid(self.d2, currency_type='USD'))
        self.d1.refresh_from_db()
        self.d2.refresh_from_db()
        self.assertFalse(self.d1.is_verified or self.d2.is_verified)

    def test_cancel_then_ipn_still_verifies(self):
        self.client.post(reverse('payment_cancel', args=['sslcommerz']), {'tran_id': self.d1.transaction_id.hex})
        self.d1.refresh_from_db()
        self.assertEqual(self.d1.status, Donation.STATUS_CANCELLED)
        resp = self.callback(self.d1, 'V9', self.valid(self.d1), path='payment_ipn')
        self.assertEqual(resp.content, b'OK')
        self.d1.refresh_from_db()
        self.assertTrue(self.d1.is_verified)

    def test_manual_donation_cannot_be_verified_via_gateway(self):
        manual = Donation.objects.create(campaign=self.campaign, amount=Decimal('1000'), gateway='manual')
        self.callback(manual, 'V5', self.valid(manual))
        manual.refresh_from_db()
        self.assertFalse(manual.is_verified)


@override_settings(ACTIVE_PAYMENT_GATEWAY='aamarpay', AAMARPAY_STORE_ID='s', AAMARPAY_SIGNATURE_KEY='k')
class AamarPayCallbackTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()
        self.d = Donation.objects.create(campaign=self.campaign, amount=Decimal('500'), gateway='aamarpay',
                                         payment_method='online')

    def run_callback(self, answer):
        fake = mock.Mock()
        fake.json.return_value = answer
        with mock.patch('donations.gateways.aamarpay.requests.get', return_value=fake):
            self.client.post(reverse('payment_success', args=['aamarpay']), {'mer_txnid': self.d.transaction_id.hex})
        self.d.refresh_from_db()

    def test_mismatched_transaction_rejected(self):
        self.run_callback({'status_code': '2', 'mer_txnid': 'someone-else', 'amount': '500', 'pg_txnid': 'P1',
                           'currency': 'BDT'})
        self.assertFalse(self.d.is_verified)

    def test_valid_payment_verifies(self):
        self.run_callback({'status_code': '2', 'mer_txnid': self.d.transaction_id.hex, 'amount': '500.00',
                           'pg_txnid': 'P1', 'currency': 'BDT'})
        self.assertTrue(self.d.is_verified)
        self.assertEqual(self.d.payment_reference, 'P1')


class NotificationTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()

    def test_verification_sends_sms_and_email_with_receipt_once(self):
        d = Donation.objects.create(campaign=self.campaign, amount=500, donor_name='Karim',
                                    donor_phone='01712345678', donor_email='k@example.com')
        with self.captureOnCommitCallbacks(execute=True):
            verify_donation(d)
        with self.captureOnCommitCallbacks(execute=True):
            d.save()  # saving again must not re-send
        self.assertEqual(SMSLog.objects.filter(purpose='donation_verified').count(), 1)
        self.assertEqual(SMSLog.objects.get().to, '8801712345678')
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].attachments[0][2], 'application/pdf')


class RecurringTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()

    def test_signup_validates(self):
        url = reverse('recurring_signup')
        self.client.post(url, {**spam_fields(), 'amount': '500', 'frequency': 'yearly', 'phone': '01712345678'})
        self.client.post(url, {**spam_fields(), 'amount': '500', 'frequency': 'monthly'})  # no contact
        self.client.post(url, {'amount': '500', 'frequency': 'monthly', 'phone': '01712345678'})  # no spam fields
        self.assertFalse(RecurringReminder.objects.exists())
        self.client.post(url, {**spam_fields(), 'amount': '500', 'frequency': 'weekly', 'phone': '01712345678',
                               'campaign': str(self.campaign.pk)})
        self.assertEqual(RecurringReminder.objects.get().campaign, self.campaign)

    def test_due_reminders_sent_and_unsubscribe(self):
        r = RecurringReminder.objects.create(phone='01712345678', email='r@example.com', amount=300,
                                             frequency='monthly')
        RecurringReminder.objects.filter(pk=r.pk).update(created_at=timezone.now() - datetime.timedelta(days=31))
        RecurringReminder.objects.create(phone='01812345678', amount=300, frequency='monthly')  # not due yet
        call_command('send_recurring_reminders', stdout=open('/dev/null', 'w'))
        self.assertEqual(SMSLog.objects.filter(purpose='recurring_reminder').count(), 1)
        self.assertEqual(len(mail.outbox), 1)
        call_command('send_recurring_reminders', stdout=open('/dev/null', 'w'))  # not due again
        self.assertEqual(SMSLog.objects.filter(purpose='recurring_reminder').count(), 1)

        from donations.views import reminder_unsubscribe_token
        url = reverse('recurring_unsubscribe', args=[reminder_unsubscribe_token(r)])
        self.assertIn(url, mail.outbox[0].body)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.post(url)
        r.refresh_from_db()
        self.assertFalse(r.is_active)
        self.assertEqual(self.client.get('/recurring-sadaqah/stop/forged/').status_code, 404)


class AdminTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()
        self.admin = User.objects.create_superuser('boss', 'boss@example.com', 'Str0ng-pass-123')
        self.client.force_login(self.admin)

    def test_bulk_verify_skips_duplicate_trxid(self):
        d1 = Donation.objects.create(campaign=self.campaign, amount=100, payment_reference='T1')
        d2 = Donation.objects.create(campaign=self.campaign, amount=100, payment_reference='T1')
        d3 = Donation.objects.create(campaign=self.campaign, amount=50, payment_reference='T2')
        self.client.post(reverse('admin:donations_donation_changelist'), {
            'action': 'verify_selected', '_selected_action': [d1.pk, d2.pk, d3.pk]})
        statuses = sorted(Donation.objects.values_list('is_verified', flat=True))
        self.assertEqual(statuses, [False, True, True])
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.raised_amount, 150)
        self.assertEqual(Donation.objects.filter(is_verified=True).first().verified_by, self.admin)

    def test_receipt_and_audit_survive_markup_in_reference(self):
        d = Donation.objects.create(campaign=self.campaign, amount=100, payment_reference='',
                                    donor_name='=HYPERLINK("http://evil")', status=Donation.STATUS_VERIFIED)
        Donation.objects.filter(pk=d.pk).update(payment_reference='a<b<img src="/etc/passwd"/>')
        self.assertEqual(self.client.get(reverse('donation_receipt', args=[d.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('audit_report') + '?generate=1').status_code, 200)
        csv_resp = self.client.get(reverse('audit_report') + '?generate=1&format=csv')
        self.assertIn("'=HYPERLINK", csv_resp.content.decode('utf-8-sig'))

    def test_audit_report_ignores_bad_campaign_ids(self):
        resp = self.client.get(reverse('audit_report') + '?generate=1&campaign=abc&format=csv')
        self.assertEqual(resp.status_code, 200)
