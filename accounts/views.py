import logging

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth import views as auth_views
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.mail import send_mail
from django.db import transaction
from django.db.models import Count, Sum
from django.http import Http404, HttpResponse
from django.shortcuts import redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.encoding import force_bytes, force_str
from django.utils.http import urlsafe_base64_decode, urlsafe_base64_encode
from django.views.decorators.http import require_POST

from config.security_utils import get_client_ip, safe_redirect_target
from config.spam_protection import hit_rate_limit, is_bot_submission, is_rate_limited
from core.notify import site_name
from donations.models import Donation
from donations.services import claim_guest_donations

from .forms import ProfileForm, RegisterForm, form_error_messages
from .models import DonorProfile
from .tokens import email_verification_token

logger = logging.getLogger(__name__)

LOGIN_LIMIT_PER_IP = 20         # attempts per IP per 15 minutes
LOGIN_LIMIT_PER_ACCOUNT = 8     # attempts per email per 15 minutes
LOGIN_WINDOW = 15 * 60


def _next_url(request, default='donor_dashboard'):
    candidate = request.POST.get('next') or request.GET.get('next')
    return safe_redirect_target(request, candidate, reverse(default))


def _login_keys(request, identifier):
    ip = get_client_ip(request) or 'unknown'
    keys = [(f'login:ip:{ip}', LOGIN_LIMIT_PER_IP)]
    if identifier:
        keys.append((f'login:acct:{identifier.strip().lower()}', LOGIN_LIMIT_PER_ACCOUNT))
    return keys


def login_attempt_blocked(request, identifier):
    """True when this IP or this account has had too many FAILED logins in
    the last 15 minutes. Shared by donor login and the admin login."""
    return any((cache.get(f'ratelimit:{key}') or 0) >= limit for key, limit in _login_keys(request, identifier))


def record_failed_login(request, identifier):
    for key, limit in _login_keys(request, identifier):
        hit_rate_limit(key, limit, LOGIN_WINDOW)


def send_verification_email(request, user):
    profile, _ = DonorProfile.objects.get_or_create(user=user)
    uid = urlsafe_base64_encode(force_bytes(user.pk))
    token = email_verification_token.make_token(user)
    link = request.build_absolute_uri(reverse('verify_email', args=[uid, token]))
    site = site_name()
    body = (
        f"আসসালামু আলাইকুম {user.first_name},\n\n"
        f"{site}-এ অ্যাকাউন্ট খোলার জন্য ধন্যবাদ। আপনার ইমেইল যাচাই করতে নিচের লিংকে ক্লিক করুন:\n\n"
        f"{link}\n\n"
        f"লিংকটি ২৪ ঘণ্টা কাজ করবে। ইমেইল যাচাই করলে এই ইমেইল দিয়ে আগে করা দানগুলোও আপনার ড্যাশবোর্ডে চলে আসবে।\n\n"
        f"আপনি অ্যাকাউন্ট না খুলে থাকলে এই ইমেইলটি উপেক্ষা করুন।\n\n{site}"
    )
    try:
        send_mail(f'{site} — ইমেইল যাচাই করুন', body, None, [user.email])
        return True
    except Exception:
        logger.exception('Could not send verification email to user %s', user.pk)
        return False


# ══ REGISTER ══
def donor_register(request):
    if request.user.is_authenticated:
        return redirect('donor_dashboard')

    if request.method == 'POST':
        if is_bot_submission(request):
            return redirect('donor_register')
        if is_rate_limited(request, 'register', limit=5, window_seconds=3600):
            messages.error(request, 'অনেকবার চেষ্টা হয়েছে — একটু পর আবার চেষ্টা করুন।')
            return render(request, 'accounts/register.html',
                          {'form_data': request.POST, 'next': request.POST.get('next', '')})

        form = RegisterForm(request.POST)
        if not form.is_valid():
            for msg in form_error_messages(form):
                messages.error(request, msg)
            return render(request, 'accounts/register.html',
                          {'form_data': request.POST, 'next': request.POST.get('next', '')})

        data = form.cleaned_data
        with transaction.atomic():
            user = User.objects.create_user(
                username=data['email'],  # email doubles as the username
                email=data['email'],
                password=data['password1'],
                first_name=data['first_name'],
                last_name=data['last_name'],
            )
            DonorProfile.objects.create(user=user, phone=data['phone'])

        login(request, user)
        send_verification_email(request, user)
        messages.success(request, f'স্বাগতম {user.first_name}! আপনার অ্যাকাউন্ট তৈরি হয়েছে। '
                                  f'{user.email}-এ একটি যাচাই লিংক পাঠানো হয়েছে।')
        return redirect(_next_url(request))

    return render(request, 'accounts/register.html', {'next': request.GET.get('next', '')})


# ══ LOGIN ══
def donor_login(request):
    if request.user.is_authenticated:
        return redirect('donor_dashboard')

    if request.method == 'POST':
        email = request.POST.get('email', '').strip().lower()
        password = request.POST.get('password', '')

        if login_attempt_blocked(request, email):
            messages.error(request, 'অনেকবার ভুল চেষ্টা হয়েছে। ১৫ মিনিট পর আবার চেষ্টা করুন, '
                                    'অথবা "পাসওয়ার্ড ভুলে গেছেন?" ব্যবহার করুন।')
        else:
            user = authenticate(request, username=email, password=password)
            if user:
                login(request, user)
                return redirect(_next_url(request))
            record_failed_login(request, email)
            messages.error(request, 'ইমেইল বা পাসওয়ার্ড ভুল।')

    return render(request, 'accounts/login.html', {
        'next': request.POST.get('next') or request.GET.get('next', ''),
    })


# ══ LOGOUT ══
@require_POST
def donor_logout(request):
    logout(request)
    messages.success(request, 'আপনি সফলভাবে লগআউট হয়েছেন।')
    return redirect('home')


# ══ EMAIL VERIFICATION ══
def verify_email(request, uidb64, token):
    try:
        user = User.objects.get(pk=force_str(urlsafe_base64_decode(uidb64)))
    except (TypeError, ValueError, OverflowError, User.DoesNotExist):
        user = None

    ok = user is not None and email_verification_token.check_token(user, token)
    claimed = 0
    if ok:
        profile, _ = DonorProfile.objects.get_or_create(user=user)
        profile.email_verified = True
        profile.email_verified_at = timezone.now()
        profile.save(update_fields=['email_verified', 'email_verified_at'])
        claimed = claim_guest_donations(user)
    return render(request, 'accounts/verify_email_result.html', {'ok': ok, 'claimed': claimed})


@login_required
@require_POST
def resend_verification(request):
    profile, _ = DonorProfile.objects.get_or_create(user=request.user)
    if profile.email_verified:
        messages.info(request, 'আপনার ইমেইল আগেই যাচাই করা হয়েছে।')
    elif hit_rate_limit(f'verify-resend:{request.user.pk}', 3, 3600):
        messages.error(request, 'কিছুক্ষণ আগেই লিংক পাঠানো হয়েছে — ইমেইলের Spam ফোল্ডারও দেখুন।')
    else:
        send_verification_email(request, request.user)
        messages.success(request, f'{request.user.email}-এ নতুন যাচাই লিংক পাঠানো হয়েছে।')
    return redirect('donor_dashboard')


# ══ PASSWORD RESET (Django's built-in, with our templates) ══
class RateLimitedPasswordResetView(auth_views.PasswordResetView):
    template_name = 'accounts/password_reset_form.html'
    email_template_name = 'accounts/password_reset_email.txt'
    subject_template_name = 'accounts/password_reset_subject.txt'
    success_url = reverse_lazy('password_reset_done')

    def post(self, request, *args, **kwargs):
        if is_rate_limited(request, 'password_reset', limit=5, window_seconds=3600):
            messages.error(request, 'অনেকবার চেষ্টা হয়েছে — এক ঘণ্টা পর আবার চেষ্টা করুন।')
            return redirect('password_reset')
        return super().post(request, *args, **kwargs)


class VerifyingPasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    """Setting a new password through the emailed link also proves the
    person owns the email address — so we mark it verified here too."""
    template_name = 'accounts/password_reset_confirm.html'
    success_url = reverse_lazy('password_reset_complete')

    def form_valid(self, form):
        response = super().form_valid(form)
        user = form.user
        profile, _ = DonorProfile.objects.get_or_create(user=user)
        if not profile.email_verified:
            profile.email_verified = True
            profile.email_verified_at = timezone.now()
            profile.save(update_fields=['email_verified', 'email_verified_at'])
            claim_guest_donations(user)
        return response


# ══ DASHBOARD ══
@login_required
def donor_dashboard(request):
    user = request.user
    profile, _ = DonorProfile.objects.get_or_create(user=user)

    donations = Donation.objects.filter(user=user).select_related('campaign').order_by('-created_at')
    verified = donations.filter(is_verified=True)
    total_amount = verified.aggregate(t=Sum('amount'))['t'] or 0

    campaign_summary = (
        verified.values('campaign_id', 'campaign__title')
        .annotate(total=Sum('amount'), count=Count('id'))
        .order_by('-total')
    )

    context = {
        'profile': profile,
        'donations': donations[:20],
        'verified_count': verified.count(),
        'pending_count': donations.filter(status=Donation.STATUS_PENDING).count(),
        'total_amount': total_amount,
        'campaign_summary': [
            {'campaign': {'title': row['campaign__title']}, 'total': row['total'], 'count': row['count']}
            for row in campaign_summary
        ],
        'volunteer': getattr(user, 'volunteer_profile', None),
    }
    return render(request, 'accounts/dashboard.html', context)


# ══ PROFILE EDIT ══
@login_required
def donor_profile_edit(request):
    user = request.user
    profile, _ = DonorProfile.objects.get_or_create(user=user)

    if request.method == 'POST':
        form = ProfileForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            user.first_name = data['first_name'].strip()
            user.last_name = data['last_name'].strip()
            user.save(update_fields=['first_name', 'last_name'])
            profile.phone = data['phone']
            profile.address = data['address'].strip()
            profile.save(update_fields=['phone', 'address'])
            messages.success(request, 'প্রোফাইল আপডেট হয়েছে।')
            return redirect('donor_dashboard')
        for msg in form_error_messages(form):
            messages.error(request, msg)

    return render(request, 'accounts/profile_edit.html', {'profile': profile})


# ══ DELETE ACCOUNT ══
@login_required
def delete_account(request):
    """Lets a donor remove their account. Donation records are financial
    records, so they're kept for the audit — but anonymised."""
    if request.method == 'POST':
        user = request.user
        if not user.check_password(request.POST.get('password', '')):
            messages.error(request, 'পাসওয়ার্ড ভুল।')
            return redirect('delete_account')
        if user.is_staff:
            messages.error(request, 'Staff অ্যাকাউন্ট এখান থেকে মোছা যায় না।')
            return redirect('donor_dashboard')
        with transaction.atomic():
            Donation.objects.filter(user=user).update(
                user=None, donor_name='', donor_phone='', donor_email='', is_anonymous=True,
            )
            logout(request)
            user.delete()
        messages.success(request, 'আপনার অ্যাকাউন্ট মুছে ফেলা হয়েছে। দানের হিসাব নাম-পরিচয় ছাড়া সংরক্ষিত থাকবে।')
        return redirect('home')
    return render(request, 'accounts/delete_account.html')


# ══ PDF RECEIPT ══
@login_required
def donation_receipt(request, pk):
    from .receipt import generate_receipt_pdf

    # Only the account the donation belongs to (or staff) can download it.
    qs = Donation.objects.select_related('campaign').filter(pk=pk, is_verified=True)
    if not request.user.is_staff:
        qs = qs.filter(user=request.user)
    donation = qs.first()
    if donation is None:
        raise Http404

    buf = generate_receipt_pdf(donation)
    response = HttpResponse(buf.getvalue(), content_type='application/pdf')
    response['Content-Disposition'] = f'attachment; filename="receipt-{donation.pk:06d}.pdf"'
    return response
