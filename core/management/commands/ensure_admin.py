"""
Creates the first admin account from environment variables — for hosts with
no shell (Cloudflare Containers). Runs at every container start and does
nothing once that account exists (it never changes an existing password).

    DJANGO_SUPERUSER_EMAIL=you@example.com
    DJANGO_SUPERUSER_PASSWORD=a-long-password

Log in with that email at /<ADMIN_URL> (and on the site's login page).
After the first login you can delete these two Secrets.
"""
import os

from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError
from django.core.management.base import BaseCommand
from django.utils import timezone


class Command(BaseCommand):
    help = 'Create the first superuser from DJANGO_SUPERUSER_EMAIL / DJANGO_SUPERUSER_PASSWORD (if missing).'

    def handle(self, *args, **options):
        email = os.environ.get('DJANGO_SUPERUSER_EMAIL', '').strip().lower()
        password = os.environ.get('DJANGO_SUPERUSER_PASSWORD', '')
        if not email or not password:
            self.stdout.write('ensure_admin: DJANGO_SUPERUSER_EMAIL/PASSWORD not set — skipped')
            return
        User = get_user_model()
        if User.objects.filter(email__iexact=email).exists() or User.objects.filter(username__iexact=email).exists():
            self.stdout.write('ensure_admin: account already exists — nothing to do')
            return
        user = User(username=email, email=email, is_staff=True, is_superuser=True)
        try:
            validate_password(password, user)
        except ValidationError as exc:
            self.stderr.write('ensure_admin: password too weak — ' + ' '.join(exc.messages))
            return
        user.set_password(password)
        user.save()
        from accounts.models import DonorProfile
        DonorProfile.objects.get_or_create(user=user, defaults={'email_verified': True,
                                                               'email_verified_at': timezone.now()})
        self.stdout.write(self.style.SUCCESS(f'ensure_admin: created superuser {email}'))
