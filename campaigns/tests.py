import datetime
from decimal import Decimal
from unittest import mock

from django.contrib.auth.models import Permission, User
from django.core.cache import cache
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from campaigns.admin import CampaignAdmin
from campaigns.models import Campaign, Comment, Expense, Volunteer, unicode_safe_slugify
from core.models import SiteSettings, Trustee
from core.testutils import make_campaign, spam_fields
from donations.models import Donation

PASSWORD = 'Str0ng-pass-123'


class CampaignPageTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()

    def test_bengali_slug_keeps_vowel_signs(self):
        self.assertEqual(self.campaign.slug, 'রহিমের-চিকিৎসা-সহায়তা')
        self.assertEqual(self.client.get(reverse('campaign_detail', args=[self.campaign.slug])).status_code, 200)
        self.assertEqual(unicode_safe_slugify('!!!'), '')
        self.assertEqual(make_campaign(title='!!!').slug, 'campaign')
        # the admin no longer uses the JS slug filler that strips vowel signs
        self.assertFalse(CampaignAdmin.prepopulated_fields)

    def test_bad_filters_do_not_crash(self):
        for qs in ['?category=abc', '?status=<script>', '?page=x', '?q=' + 'a' * 500]:
            self.assertEqual(self.client.get(reverse('campaign_list') + qs).status_code, 200, qs)

    def test_paused_campaign_hidden_from_public(self):
        self.campaign.status = 'paused'
        self.campaign.save()
        url = reverse('campaign_detail', args=[self.campaign.slug])
        self.assertEqual(self.client.get(url).status_code, 404)
        staff = User.objects.create_user('s', 's@example.com', PASSWORD, is_staff=True)
        self.client.force_login(staff)
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_days_remaining_uses_bangladesh_date(self):
        self.campaign.deadline = datetime.date(2026, 10, 23)
        late_night_utc = datetime.datetime(2026, 10, 22, 20, 0, tzinfo=datetime.timezone.utc)  # 02:00 on 23rd in Dhaka
        with mock.patch('django.utils.timezone.now', return_value=late_night_utc):
            self.assertEqual(self.campaign.days_remaining, 0)
            self.assertTrue(self.campaign.is_accepting_donations)

    def test_donor_count_counts_people_not_donations(self):
        for _ in range(3):
            Donation.objects.create(campaign=self.campaign, amount=100, donor_phone='01712345678',
                                    status=Donation.STATUS_VERIFIED)
        Donation.objects.create(campaign=self.campaign, amount=100, donor_phone='01812345678',
                                status=Donation.STATUS_VERIFIED)
        Donation.objects.create(campaign=self.campaign, amount=100)  # pending: not counted
        self.assertEqual(self.campaign.donor_count, 2)
        self.assertEqual(Campaign.objects.with_donor_counts().get(pk=self.campaign.pk).donor_count, 2)

    def test_home_and_list_query_counts_stay_flat(self):
        for i in range(10):
            make_campaign(title=f'Camp {i}')
        self.client.get(reverse('home'))  # warm caches
        with self.assertNumQueries(3):  # was 13 before (one COUNT per card)
            self.client.get(reverse('campaign_list'))

    def test_expenses_shown_publicly(self):
        Donation.objects.create(campaign=self.campaign, amount=1000, status=Donation.STATUS_VERIFIED)
        Expense.objects.create(campaign=self.campaign, title='ওষুধ কেনা', amount=Decimal('400'))
        Expense.objects.create(campaign=self.campaign, title='PRIVATE-XYZ', amount=Decimal('50'), is_public=False)
        resp = self.client.get(reverse('campaign_detail', args=[self.campaign.slug]))
        self.assertContains(resp, 'ওষুধ কেনা')
        self.assertNotContains(resp, 'PRIVATE-XYZ')
        self.assertContains(resp, '৳600')  # balance
        self.assertContains(self.client.get(reverse('transparency')), '৳400')


class CommentTests(TestCase):
    def setUp(self):
        cache.clear()
        self.campaign = make_campaign()
        self.user = User.objects.create_user('u@example.com', 'u@example.com', PASSWORD)
        self.client.force_login(self.user)
        self.url = reverse('campaign_detail', args=[self.campaign.slug])

    def test_only_verified_donors_from_their_account_can_comment(self):
        # a verified donation that merely carries the same email isn't enough
        Donation.objects.create(campaign=self.campaign, amount=100, donor_email='u@example.com',
                                status=Donation.STATUS_VERIFIED)
        self.client.post(self.url, {**spam_fields(), 'comment_message': 'hi'})
        self.assertFalse(Comment.objects.exists())
        Donation.objects.create(campaign=self.campaign, amount=100, user=self.user, status=Donation.STATUS_VERIFIED)
        self.client.post(self.url, {**spam_fields(), 'comment_message': 'জাযাকাল্লাহ'})
        self.assertEqual(Comment.objects.get().user, self.user)


class VolunteerTests(TestCase):
    def setUp(self):
        cache.clear()
        self.user = User.objects.create_user('v@example.com', 'v@example.com', PASSWORD)
        self.client.force_login(self.user)

    def form(self, **over):
        data = {**spam_fields(), 'name': 'V', 'phone': '01712345678', 'profession': 'শিক্ষক',
                'address': 'সাভার', 'nid': '1234567890'}
        data.update(over)
        return data

    def test_nid_and_phone_validated(self):
        self.client.post(reverse('volunteer_signup'), self.form(nid='123'))
        self.client.post(reverse('volunteer_signup'), self.form(phone='12345'))
        self.assertFalse(Volunteer.objects.exists())
        self.client.post(reverse('volunteer_signup'), self.form(nid='১২৩৪৫৬৭৮৯০১২৩'))
        self.assertEqual(Volunteer.objects.get().nid, '1234567890123')

    def test_double_submit_does_not_crash(self):
        self.client.post(reverse('volunteer_signup'), self.form())
        with mock.patch('campaigns.models.Volunteer.objects.filter') as f:
            f.return_value.exists.return_value = False
            resp = self.client.post(reverse('volunteer_signup'), self.form())
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(Volunteer.objects.count(), 1)

    def test_ids_and_public_verify_page(self):
        v1 = Volunteer.objects.create(user=self.user, name='A', phone='1', profession='p', address='a', nid='1234567890')
        other = User.objects.create_user('w@example.com', 'w@example.com', PASSWORD)
        v2 = Volunteer.objects.create(user=other, name='B', phone='1', profession='p', address='a', nid='1234567890')
        v1.status = v2.status = 'approved'
        v1.save()
        v2.save()
        year = timezone.localdate().year
        self.assertEqual({v1.volunteer_id, v2.volunteer_id}, {f'SHY-V-{year}-0001', f'SHY-V-{year}-0002'})
        resp = Client().get(reverse('volunteer_verify', args=[v1.volunteer_id]))
        self.assertContains(resp, 'A')
        self.assertNotContains(resp, '1234567890')
        v2.status = 'rejected'
        v2.save()
        self.assertNotContains(Client().get(reverse('volunteer_verify', args=[v2.volunteer_id])), 'অনুমোদিত')

    def test_id_card_download_only_when_approved(self):
        v = Volunteer.objects.create(user=self.user, name='রহিম', phone='01712345678', profession='p',
                                     address='a', nid='1234567890')
        url = reverse('volunteer_id_card_download')
        self.assertEqual(self.client.get(url).status_code, 404)
        v.status = 'approved'
        v.save()
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(resp['Content-Type'], 'application/pdf')

    def test_nid_masked_for_staff_without_permission(self):
        v = Volunteer.objects.create(user=self.user, name='A', phone='1', profession='p', address='a', nid='1234567890')
        staff = User.objects.create_user('s', 's@example.com', PASSWORD, is_staff=True)
        staff.user_permissions.add(*Permission.objects.filter(codename__in=['view_volunteer', 'change_volunteer']))
        c = Client()
        c.force_login(staff)
        url = reverse('admin:campaigns_volunteer_change', args=[v.pk])
        self.assertNotContains(c.get(url), '1234567890')
        staff.user_permissions.add(Permission.objects.get(codename='view_volunteer_nid'))
        c.force_login(User.objects.get(pk=staff.pk))
        self.assertContains(c.get(url), '1234567890')


class TrustPagesTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_no_placeholders_and_registration_notice(self):
        for name in ['trustees', 'contact', 'transparency']:
            resp = self.client.get(reverse(name))
            self.assertEqual(resp.status_code, 200)
            self.assertNotContains(resp, 'বসান]')
        self.assertContains(self.client.get(reverse('trustees')), 'নিবন্ধন প্রক্রিয়াধীন')
        self.assertNotContains(self.client.get(reverse('home')), 'example.com')

    def test_filled_in_settings_appear(self):
        site = SiteSettings.load()
        site.registration_no = 'REG-123'
        site.trust_name = 'সহায় ট্রাস্ট'
        site.contact_email = 'info@sohay.test'
        site.admin_cost_cap_percent = 15
        site.save()
        Trustee.objects.create(name='করিম সাহেব', role='Chairperson')
        resp = self.client.get(reverse('trustees'))
        self.assertContains(resp, 'REG-123')
        self.assertContains(resp, 'করিম সাহেব')
        self.assertContains(self.client.get(reverse('home')), 'info@sohay.test')
        self.assertContains(self.client.get(reverse('transparency')), '15%')
