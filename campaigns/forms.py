from django import forms

from core.utils import bn_to_en_digits, normalize_bd_phone

from .models import NID_RE


class VolunteerForm(forms.Form):
    name = forms.CharField(max_length=200, error_messages={'required': 'পুরো নাম দিন।'})
    phone = forms.CharField(max_length=20, error_messages={'required': 'মোবাইল নম্বর দিন।'})
    email = forms.EmailField(required=False, error_messages={'invalid': 'সঠিক ইমেইল দিন।'})
    profession = forms.CharField(max_length=200, error_messages={'required': 'পেশা লিখুন।'})
    address = forms.CharField(max_length=1000, error_messages={'required': 'বর্তমান ঠিকানা লিখুন।'})
    nid = forms.CharField(max_length=30, error_messages={'required': 'NID নম্বর দিন।'})
    why_volunteer = forms.CharField(max_length=2000, required=False)

    def clean_name(self):
        return self.cleaned_data['name'].strip()

    def clean_phone(self):
        local = normalize_bd_phone(self.cleaned_data['phone'])
        if not local:
            raise forms.ValidationError('সঠিক মোবাইল নম্বর দিন (যেমন 01XXXXXXXXX)।')
        return local

    def clean_email(self):
        return (self.cleaned_data.get('email') or '').strip().lower()

    def clean_nid(self):
        nid = ''.join(ch for ch in bn_to_en_digits(self.cleaned_data['nid']) if ch.isdigit())
        if not NID_RE.match(nid):
            raise forms.ValidationError('NID নম্বর ১০, ১৩ বা ১৭ ডিজিটের হতে হবে।')
        return nid

    def clean_why_volunteer(self):
        return self.cleaned_data.get('why_volunteer', '').strip()
