"""
Server-side validation for the public donation forms. The HTML stays in
the templates (base.html donate modal, recurring_signup.html); these forms
only check and clean what was submitted — every field the old views read
straight from request.POST now goes through here.
"""
from decimal import Decimal

from django import forms
from django.conf import settings

from core.utils import bn_to_en_digits, normalize_bd_phone

from .models import Donation, RecurringReminder, normalize_reference

DIGIT_FIELDS = ('amount', 'donor_phone', 'phone', 'payment_reference')


def _normalise_digits(data):
    if data is None:
        return None
    data = data.copy()
    for key in DIGIT_FIELDS:
        if key in data:
            data[key] = bn_to_en_digits(data.get(key, '')).replace(',', '').strip() if key == 'amount' \
                else bn_to_en_digits(data.get(key, ''))
    return data


def _amount_field():
    min_amt = Decimal(settings.DONATION_MIN_AMOUNT)
    max_amt = Decimal(settings.DONATION_MAX_AMOUNT)
    return forms.DecimalField(
        min_value=min_amt, max_value=max_amt, max_digits=10, decimal_places=2,
        error_messages={
            'required': 'দানের পরিমাণ লিখুন।',
            'invalid': 'সঠিক পরিমাণ লিখুন (শুধু সংখ্যা)।',
            'min_value': f'সর্বনিম্ন ৳{min_amt:,.0f} দান করা যাবে।',
            'max_value': f'একবারে সর্বোচ্চ ৳{max_amt:,.0f} দান করা যাবে — বড় অঙ্কের জন্য আমাদের সাথে যোগাযোগ করুন।',
            'max_digits': 'পরিমাণটি অনেক বড়।',
            'max_decimal_places': 'পয়সা সর্বোচ্চ ২ ঘর পর্যন্ত লেখা যাবে।',
        },
    )


def _clean_optional_phone(value):
    value = (value or '').strip()
    if not value:
        return ''
    local = normalize_bd_phone(value)
    if not local:
        raise forms.ValidationError('সঠিক মোবাইল নম্বর দিন (যেমন 01XXXXXXXXX)।')
    return local


class DonationForm(forms.Form):
    amount = _amount_field()
    donor_name = forms.CharField(max_length=200, required=False)
    donor_phone = forms.CharField(max_length=20, required=False)
    donor_email = forms.EmailField(required=False, error_messages={'invalid': 'সঠিক ইমেইল দিন।'})
    payment_method = forms.ChoiceField(
        choices=[(k, v) for k, v in Donation.PAYMENT_METHOD_CHOICES if k in Donation.DONOR_PAYMENT_METHODS],
        required=False,
    )
    payment_reference = forms.CharField(max_length=100, required=False)
    is_anonymous = forms.BooleanField(required=False)
    message = forms.CharField(max_length=500, required=False,
                              error_messages={'max_length': 'বার্তা সর্বোচ্চ ৫০০ অক্ষরের হতে পারবে।'})
    want_recurring = forms.BooleanField(required=False)
    recurring_frequency = forms.ChoiceField(choices=RecurringReminder.FREQUENCY_CHOICES, required=False)

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(_normalise_digits(data), *args, **kwargs)

    def clean_donor_name(self):
        return self.cleaned_data['donor_name'].strip()

    def clean_donor_phone(self):
        return _clean_optional_phone(self.cleaned_data.get('donor_phone'))

    def clean_donor_email(self):
        return (self.cleaned_data.get('donor_email') or '').strip().lower()

    def clean_payment_method(self):
        return self.cleaned_data.get('payment_method') or 'bkash'

    def clean_payment_reference(self):
        ref = normalize_reference(self.cleaned_data.get('payment_reference'))
        if ref and not ref.isalnum():
            raise forms.ValidationError('Transaction ID-তে শুধু ইংরেজি অক্ষর ও সংখ্যা থাকবে।')
        return ref

    def clean_recurring_frequency(self):
        return self.cleaned_data.get('recurring_frequency') or 'monthly'

    def clean_message(self):
        return self.cleaned_data['message'].strip()

    def clean(self):
        cleaned = super().clean()
        ref = cleaned.get('payment_reference')
        method = cleaned.get('payment_method')
        if ref and method and Donation.objects.filter(
            payment_method=method, payment_reference=ref, is_verified=True
        ).exists():
            self.add_error('payment_reference', 'এই Transaction ID দিয়ে আগেই একটি দান যাচাই করা হয়েছে।')
        if cleaned.get('want_recurring') and not (cleaned.get('donor_phone') or cleaned.get('donor_email')):
            self.add_error('donor_phone', 'মাসিক রিমাইন্ডারের জন্য মোবাইল নম্বর বা ইমেইল দিন।')
        return cleaned


class RecurringSignupForm(forms.Form):
    name = forms.CharField(max_length=200, required=False)
    phone = forms.CharField(max_length=20, required=False)
    email = forms.EmailField(required=False, error_messages={'invalid': 'সঠিক ইমেইল দিন।'})
    amount = _amount_field()
    frequency = forms.ChoiceField(choices=RecurringReminder.FREQUENCY_CHOICES, required=False)
    campaign = forms.IntegerField(required=False)

    def __init__(self, data=None, *args, **kwargs):
        super().__init__(_normalise_digits(data), *args, **kwargs)

    def clean_phone(self):
        return _clean_optional_phone(self.cleaned_data.get('phone'))

    def clean_email(self):
        return (self.cleaned_data.get('email') or '').strip().lower()

    def clean_frequency(self):
        return self.cleaned_data.get('frequency') or 'monthly'

    def clean_campaign(self):
        from campaigns.models import Campaign
        cid = self.cleaned_data.get('campaign')
        if not cid:
            return None
        campaign = Campaign.objects.accepting_donations().filter(pk=cid).first()
        if campaign is None:
            raise forms.ValidationError('এই ক্যাম্পেইনটি এখন দান নিচ্ছে না।')
        return campaign

    def clean(self):
        cleaned = super().clean()
        if not cleaned.get('phone') and not cleaned.get('email') and not self.errors.get('phone') \
                and not self.errors.get('email'):
            raise forms.ValidationError('ফোন নম্বর বা ইমেইল অবশ্যই দিতে হবে।')
        return cleaned


def first_error(form):
    """The first error message, for showing as a flash message."""
    for errors in form.errors.values():
        if errors:
            return errors[0]
    return 'তথ্যগুলো আবার দেখে নিন।'
