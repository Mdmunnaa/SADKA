"""
aamarPay adapter — based on aamarPay's documented JSON API:
https://aamarpay.readme.io/reference/initiate-payment-json
https://aamarpay.readme.io/reference/search-transaction

To activate this gateway once you have real credentials from aamarPay:
    1. Set these in your .env / PythonAnywhere environment variables:
         ACTIVE_PAYMENT_GATEWAY=aamarpay
         AAMARPAY_STORE_ID=<your store id>
         AAMARPAY_SIGNATURE_KEY=<your signature key>
         AAMARPAY_SANDBOX=False        (True while testing)
    2. Reload the web app. Nothing else needs to change — donations/views.py
       and the donate modal already branch on ACTIVE_PAYMENT_GATEWAY.

Until those are set, is_configured() returns False and the donate view
falls back to the manual flow automatically (see donations/views.py).
"""
import requests
from decimal import Decimal, InvalidOperation

from django.conf import settings
from django.urls import reverse

from .base import PaymentGateway


class AamarPayGateway(PaymentGateway):
    name = 'aamarpay'

    def _base_url(self):
        return 'https://sandbox.aamarpay.com' if settings.AAMARPAY_SANDBOX else 'https://secure.aamarpay.com'

    def is_configured(self):
        return bool(settings.AAMARPAY_STORE_ID and settings.AAMARPAY_SIGNATURE_KEY)

    def initiate(self, donation, request):
        tran_id = donation.transaction_id.hex  # 32 chars, fits aamarPay's 32-char max

        payload = {
            'store_id': settings.AAMARPAY_STORE_ID,
            'signature_key': settings.AAMARPAY_SIGNATURE_KEY,
            'tran_id': tran_id,
            'amount': str(donation.amount),
            'currency': 'BDT',
            'desc': f"Donation to {donation.campaign.title}"[:255],
            'cus_name': donation.donor_name or 'Anonymous Donor',
            'cus_email': donation.donor_email or 'no-reply@example.com',
            'cus_phone': donation.donor_phone or '01000000000',
            'cus_add1': 'Bangladesh',
            'cus_country': 'Bangladesh',
            'success_url': request.build_absolute_uri(reverse('payment_success', args=['aamarpay'])),
            'fail_url': request.build_absolute_uri(reverse('payment_fail', args=['aamarpay'])),
            'cancel_url': request.build_absolute_uri(reverse('payment_cancel', args=['aamarpay'])),
            'type': 'json',
        }

        try:
            resp = requests.post(f'{self._base_url()}/jsonpost.php', json=payload, timeout=15)
            data = resp.json()
        except (requests.RequestException, ValueError):
            return {'mode': 'manual'}  # network/API hiccup — don't dead-end the donor, fall back

        if data.get('result') == 'true' and data.get('payment_url'):
            return {'mode': 'redirect', 'url': data['payment_url']}
        return {'mode': 'manual'}  # API call failed — fall back rather than dead-end the donor

    def handle_callback(self, request):
        import uuid
        from donations.models import Donation

        # aamarPay POSTs the transaction result to success_url/fail_url.
        post = request.POST
        tran_id = post.get('mer_txnid', '')

        donation = None
        if tran_id:
            try:
                donation = Donation.objects.select_related('campaign').filter(
                    transaction_id=uuid.UUID(tran_id)).first()
            except (ValueError, AttributeError, TypeError):
                donation = None

        # Re-check via the Search Transaction API rather than trusting the
        # redirect POST (which a visitor's browser could forge/replay).
        verified_ok = False
        verified_amount = None
        pg_txnid = ''
        if tran_id and donation:
            try:
                check = requests.get(
                    f'{self._base_url()}/api/v1/trxcheck/request.php',
                    params={
                        'request_id': tran_id,
                        'store_id': settings.AAMARPAY_STORE_ID,
                        'signature_key': settings.AAMARPAY_SIGNATURE_KEY,
                        'type': 'json',
                    },
                    timeout=15,
                )
                check_data = check.json()
                currency = str(check_data.get('currency', 'BDT')).upper()
                returned_txn = str(check_data.get('mer_txnid', ''))
                if (str(check_data.get('status_code')) == '2'  # 2 = Successful
                        and returned_txn == tran_id
                        and currency == 'BDT'):
                    pg_txnid = str(check_data.get('pg_txnid', ''))
                    verified_amount = Decimal(str(check_data.get('amount', '0')))
                    verified_ok = bool(pg_txnid)
            except (requests.RequestException, ValueError, InvalidOperation, TypeError):
                verified_ok = False

        return {
            'success': verified_ok,
            'donation': donation,
            'gateway_txn_id': (pg_txnid or post.get('pg_txnid', '') or tran_id)[:100],
            'gateway_val_id': f"aamarpay:{pg_txnid}" if verified_ok else None,
            'amount': verified_amount,
            'raw': post.dict(),
        }
