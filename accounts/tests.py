import re

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import DonorProfile
from core.testutils import make_campaign, spam_fields
from donations.models import Donation

PASSWORD = 'Str0ng-pass-123'


def register(client, email, password=PASSWORD, **extra):
    data = {**spam_fields(), 'first_name': 'Test', 'email': email, 'password1': password, 'password2': password}
    data.update(extra)
    return client.post(reverse('donor_register'), data)


class RegistrationTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_weak_password_rejected(self):
        register(self.client, 'a@example.com', password='abcdef')
        register(self.client, 'b@example.com', password='12345678')
        self.assertFalse(User.objects.exists())

    def test_duplicate_email_case_insensitive(self):
        register(self.client, 'a@example.com')
        register(Client(), 'A@Example.com')
        self.assertEqual(User.objects.count(), 1)

    def test_someone_elses_email_does_not_expose_their_donations(self):
        campaign = make_campaign()
        victim_donation = Donation.objects.create(campaign=campaign, amount=4321, donor_email='Victim@Example.com',
                                                  status=Donation.STATUS_VERIFIED, donor_name='Victim')
        attacker = Client()
        register(attacker, 'victim@example.com')
        resp = attacker.get(reverse('donor_dashboard'))
        self.assertNotContains(resp, '4321')
        self.assertEqual(attacker.get(reverse('donation_receipt', args=[victim_donation.pk])).status_code, 404)

    def test_verifying_email_claims_guest_donations(self):
        campaign = make_campaign()
        Donation.objects.create(campaign=campaign, amount=7531, donor_email='Me@Example.com',
                                status=Donation.STATUS_VERIFIED)
        register(self.client, 'me@example.com')
        link = re.search(r'https?://[^\s]+/verify-email/[^\s]+', mail.outbox[0].body).group(0)
        resp = self.client.get(link)
        self.assertContains(resp, '1 টি দান')
        user = User.objects.get()
        self.assertTrue(user.donor_profile.email_verified)
        self.assertEqual(Donation.objects.get().user, user)
        self.assertContains(self.client.get(reverse('donor_dashboard')), '7531')
        # link can't be reused
        self.assertContains(self.client.get(link), 'কাজ করছে না')


class LoginTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('u@example.com', 'u@example.com', PASSWORD)

    def login(self, client, password=PASSWORD, next_url=None):
        url = reverse('donor_login') + (f'?next={next_url}' if next_url else '')
        return client.post(url, {'email': 'u@example.com', 'password': password})

    def test_open_redirect_blocked(self):
        resp = self.login(self.client, next_url='https://evil.example/phish')
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(resp['Location'], reverse('donor_dashboard'))

    def test_local_next_kept(self):
        resp = self.login(self.client, next_url='/campaigns/')
        self.assertEqual(resp['Location'], '/campaigns/')

    def test_register_open_redirect_blocked(self):
        resp = register(self.client, 'n@example.com', next='//evil.example')
        self.assertEqual(resp['Location'], reverse('donor_dashboard'))

    def test_brute_force_blocked(self):
        for _ in range(8):
            self.login(Client(), password='wrong-password')
        resp = self.login(self.client)  # correct password, but locked for now
        self.assertEqual(resp.status_code, 200)
        self.assertNotIn('_auth_user_id', self.client.session)

    def test_admin_login_rate_limited(self):
        User.objects.create_superuser('boss', 'boss@example.com', PASSWORD)
        url = reverse('admin:login')
        for _ in range(8):
            Client().post(url, {'username': 'boss', 'password': 'nope'})
        c = Client()
        c.post(url, {'username': 'boss', 'password': PASSWORD})
        self.assertNotIn('_auth_user_id', c.session)

    def test_logout_requires_post(self):
        self.client.force_login(self.user)
        self.assertEqual(self.client.get(reverse('donor_logout')).status_code, 405)
        self.client.post(reverse('donor_logout'))
        self.assertNotIn('_auth_user_id', self.client.session)


class PasswordResetTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('u@example.com', 'u@example.com', PASSWORD)
        DonorProfile.objects.create(user=self.user)

    def test_reset_flow_also_verifies_email(self):
        self.client.post(reverse('password_reset'), {'email': 'U@example.com'})
        self.assertEqual(len(mail.outbox), 1)
        link = re.search(r'https?://[^\s]+/password-reset/[^\s]+/', mail.outbox[0].body).group(0)
        resp = self.client.get(link, follow=True)
        set_url = resp.redirect_chain[-1][0]
        new = 'An0ther-good-pass'
        self.client.post(set_url, {'new_password1': new, 'new_password2': new})
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new))
        self.assertTrue(self.user.donor_profile.email_verified)


class AccountDeletionTests(TestCase):
    def test_delete_anonymises_donations(self):
        cache.clear()
        user = User.objects.create_user('u@example.com', 'u@example.com', PASSWORD)
        campaign = make_campaign()
        d = Donation.objects.create(campaign=campaign, amount=100, user=user, donor_name='Me',
                                    donor_phone='01712345678', donor_email='u@example.com',
                                    status=Donation.STATUS_VERIFIED)
        self.client.force_login(user)
        self.client.post(reverse('delete_account'), {'password': 'wrong'})
        self.assertTrue(User.objects.exists())
        self.client.post(reverse('delete_account'), {'password': PASSWORD})
        self.assertFalse(User.objects.exists())
        d.refresh_from_db()
        self.assertEqual((d.user, d.donor_name, d.donor_phone, d.donor_email, d.is_anonymous),
                         (None, '', '', '', True))
        campaign.refresh_from_db()
        self.assertEqual(campaign.raised_amount, 100)  # money record kept
