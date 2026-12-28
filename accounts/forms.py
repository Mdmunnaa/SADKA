from django import forms
from django.contrib.auth import password_validation
from django.contrib.auth.models import User

from core.utils import normalize_bd_phone


class RegisterForm(forms.Form):
    first_name = forms.CharField(max_length=150, error_messages={'required': 'নাম দেওয়া বাধ্যতামূলক।'})
    last_name = forms.CharField(max_length=150, required=False)
    email = forms.EmailField(error_messages={'required': 'ইমেইল দেওয়া বাধ্যতামূলক।', 'invalid': 'সঠিক ইমেইল দিন।'})
    phone = forms.CharField(max_length=20, required=False)
    password1 = forms.CharField(error_messages={'required': 'পাসওয়ার্ড দেওয়া বাধ্যতামূলক।'})
    password2 = forms.CharField(required=False)

    def clean_first_name(self):
        return self.cleaned_data['first_name'].strip()

    def clean_last_name(self):
        return self.cleaned_data.get('last_name', '').strip()

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
            raise forms.ValidationError('এই ইমেইল দিয়ে আগেই একটি অ্যাকাউন্ট আছে। পাসওয়ার্ড ভুলে গেলে "পাসওয়ার্ড ভুলে গেছেন?" ব্যবহার করুন।')
        return email

    def clean_phone(self):
        raw = self.cleaned_data.get('phone', '').strip()
        if not raw:
            return ''
        local = normalize_bd_phone(raw)
        if not local:
            raise forms.ValidationError('সঠিক মোবাইল নম্বর দিন (যেমন 01XXXXXXXXX)।')
        return local

    def clean(self):
        cleaned = super().clean()
        p1, p2 = cleaned.get('password1'), cleaned.get('password2')
        if p1 and p1 != p2:
            self.add_error('password2', 'পাসওয়ার্ড দুটো মিলছে না।')
        elif p1:
            temp_user = User(
                username=cleaned.get('email', ''), email=cleaned.get('email', ''),
                first_name=cleaned.get('first_name', ''), last_name=cleaned.get('last_name', ''),
            )
            try:
                password_validation.validate_password(p1, temp_user)
            except forms.ValidationError as exc:
                self.add_error('password1', exc)
        return cleaned


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=150, error_messages={'required': 'নাম খালি রাখা যাবে না।'})
    last_name = forms.CharField(max_length=150, required=False)
    phone = forms.CharField(max_length=20, required=False)
    address = forms.CharField(max_length=500, required=False)

    def clean_phone(self):
        raw = self.cleaned_data.get('phone', '').strip()
        if not raw:
            return ''
        local = normalize_bd_phone(raw)
        if not local:
            raise forms.ValidationError('সঠিক মোবাইল নম্বর দিন (যেমন 01XXXXXXXXX)।')
        return local


def form_error_messages(form):
    """All error messages as a flat list (for flash messages)."""
    out = []
    for errors in form.errors.values():
        out.extend(errors)
    return out
