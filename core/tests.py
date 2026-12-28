import json
import os
import tempfile
from unittest import mock

from django.contrib.auth.models import Group
from django.core.cache import cache
from django.core.management import call_command
from django.test import RequestFactory, TestCase, override_settings

from config.security_utils import get_client_ip
from core.models import SMSLog
from core.sms import send_sms
from core.utils import csv_safe, normalize_bd_phone


class UtilTests(TestCase):
    def test_phone_normalisation(self):
        for raw in ['01712345678', '+8801712345678', '8801712345678', '+880 1712-345678', '০১৭১২৩৪৫৬৭৮']:
            self.assertEqual(normalize_bd_phone(raw), '01712345678', raw)
        for bad in ['', '0171234567', '01212345678', 'abc', '017123456789']:
            self.assertIsNone(normalize_bd_phone(bad), bad)

    def test_csv_safe(self):
        self.assertEqual(csv_safe('=SUM(A1)'), "'=SUM(A1)")
        self.assertEqual(csv_safe('-5'), "'-5")
        self.assertEqual(csv_safe('রহিম'), 'রহিম')

    def test_client_ip(self):
        rf = RequestFactory()
        req = rf.get('/', REMOTE_ADDR='1.1.1.1', HTTP_X_FORWARDED_FOR='6.6.6.6, 2.2.2.2', HTTP_X_REAL_IP='3.3.3.3')
        self.assertEqual(get_client_ip(req), '1.1.1.1')  # default: header not trusted
        with self.settings(CLIENT_IP_HEADER='HTTP_X_REAL_IP'):
            self.assertEqual(get_client_ip(req), '3.3.3.3')
        with self.settings(CLIENT_IP_HEADER='HTTP_X_FORWARDED_FOR', NUM_PROXIES=1):
            self.assertEqual(get_client_ip(req), '2.2.2.2')  # spoofed left part ignored


class SMSTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_console_backend_logs_only(self):
        self.assertTrue(send_sms('01712345678', 'hello', purpose='test'))
        log = SMSLog.objects.get()
        self.assertEqual((log.to, log.backend), ('8801712345678', 'console'))
        self.assertFalse(send_sms('123', 'x'))  # invalid number skipped

    @override_settings(
        SMS_BACKEND='http', SMS_HTTP_URL='https://sms.example/api', SMS_HTTP_METHOD='POST',
        SMS_API_KEY='KEY', SMS_SENDER_ID='SENDER', SMS_HTTP_SUCCESS_TEXT='202', SMS_NUMBER_FORMAT='880',
        SMS_HTTP_PARAMS=json.dumps({'api_key': '{api_key}', 'senderid': '{sender_id}',
                                    'number': '{to}', 'message': '{message}', 'type': 'text'}),
    )
    def test_http_backend_builds_provider_request(self):
        ok = mock.Mock(status_code=200, text='{"response_code":202}')
        with mock.patch('core.sms.http.requests.post', return_value=ok) as post:
            self.assertTrue(send_sms('01712345678', 'আসসালামু আলাইকুম', purpose='test'))
        _, kwargs = post.call_args
        self.assertEqual(kwargs['data'], {'api_key': 'KEY', 'senderid': 'SENDER', 'number': '8801712345678',
                                          'message': 'আসসালামু আলাইকুম', 'type': 'text'})
        bad = mock.Mock(status_code=200, text='{"response_code":1007,"error":"balance"}')
        with mock.patch('core.sms.http.requests.post', return_value=bad):
            self.assertFalse(send_sms('01712345678', 'x'))
        with mock.patch('core.sms.http.requests.post', side_effect=OSError('down')):
            self.assertFalse(send_sms('01712345678', 'x'))  # never raises
        self.assertEqual(SMSLog.objects.filter(success=False).count(), 2)


class CommandTests(TestCase):
    def test_setup_roles(self):
        call_command('setup_roles', stdout=open(os.devnull, 'w'), stderr=open(os.devnull, 'w'))
        self.assertEqual(Group.objects.count(), 4)
        self.assertTrue(Group.objects.get(name__startswith='দান যাচাইকারী').permissions.filter(
            codename='change_donation').exists())

    def test_backup_site(self):
        with tempfile.TemporaryDirectory() as tmp, self.settings(BACKUP_DIR=tmp, MEDIA_ROOT=tmp + '/media'):
            os.makedirs(tmp + '/media/campaigns')
            open(tmp + '/media/campaigns/a.jpg', 'wb').write(b'x')
            call_command('backup_site', stdout=open(os.devnull, 'w'))
            names = os.listdir(tmp)
            self.assertTrue(any(n.startswith('db-') for n in names), names)
            self.assertTrue(any(n.startswith('media-') for n in names), names)


class SMSGatewayBDTests(TestCase):
    @override_settings(SMS_BACKEND='smsgatewaybd', SMS_GATEWAY_CLIENT_ID='CID', SMS_GATEWAY_API_KEY='KEY')
    def test_sends_json_with_local_number(self):
        ok = mock.Mock(status_code=200)
        ok.json.return_value = {'response_code': 200, 'message': 'sent'}
        with mock.patch('core.sms.smsgatewaybd.requests.post', return_value=ok) as post:
            self.assertTrue(send_sms('+8801712345678', 'জাযাকাল্লাহ', purpose='test'))
        args, kwargs = post.call_args
        self.assertEqual(args[0], 'https://api.smsgateway.com.bd/api/send-message')
        self.assertEqual(kwargs['json'], {'client_id': 'CID', 'key': 'KEY',
                                          'recipient': '01712345678', 'message': 'জাযাকাল্লাহ'})
        log = SMSLog.objects.get()
        self.assertEqual((log.to, log.backend, log.success), ('01712345678', 'smsgatewaybd', True))

        bad = mock.Mock(status_code=200)
        bad.json.return_value = {'response_code': 1007, 'error': 'Insufficient balance'}
        with mock.patch('core.sms.smsgatewaybd.requests.post', return_value=bad):
            self.assertFalse(send_sms('01712345678', 'x'))

    @override_settings(SMS_BACKEND='smsgatewaybd', SMS_GATEWAY_CLIENT_ID='', SMS_GATEWAY_API_KEY='')
    def test_missing_keys_fall_back_to_console(self):
        with mock.patch('core.sms.smsgatewaybd.requests.post') as post:
            self.assertTrue(send_sms('01712345678', 'x'))
        post.assert_not_called()
        self.assertEqual(SMSLog.objects.get().backend, 'console')


class CloudflareEndpointTests(TestCase):
    def test_healthz(self):
        res = self.client.get('/healthz/')
        self.assertEqual((res.status_code, res.content), (200, b'ok'))

    @override_settings(CRON_SECRET='s3cret-value')
    def test_daily_cron_needs_secret(self):
        self.assertEqual(self.client.post('/internal/cron/daily/').status_code, 404)
        self.assertEqual(self.client.post('/internal/cron/daily/', HTTP_X_CRON_SECRET='wrong').status_code, 404)
        self.assertEqual(self.client.get('/internal/cron/daily/', HTTP_X_CRON_SECRET='s3cret-value').status_code, 405)
        with mock.patch('core.views.call_command') as cmd:
            res = self.client.post('/internal/cron/daily/', HTTP_X_CRON_SECRET='s3cret-value')
        self.assertEqual(res.status_code, 200)
        self.assertEqual([c.args[0] for c in cmd.call_args_list], ['send_recurring_reminders', 'clearsessions'])

    @override_settings(CRON_SECRET='')
    def test_daily_cron_off_without_secret(self):
        self.assertEqual(self.client.post('/internal/cron/daily/', HTTP_X_CRON_SECRET='').status_code, 404)

    def test_daily_cron_runs_real_commands(self):
        with override_settings(CRON_SECRET='abc'):
            res = self.client.post('/internal/cron/daily/', HTTP_X_CRON_SECRET='abc')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(any(v.startswith('error') for v in res.json().values()), res.json())


class EnsureAdminTests(TestCase):
    def test_creates_once_and_never_changes_password(self):
        from django.contrib.auth import get_user_model
        User = get_user_model()
        env = {'DJANGO_SUPERUSER_EMAIL': 'Admin@Example.com', 'DJANGO_SUPERUSER_PASSWORD': 'a-Long-pass-2026!'}
        with mock.patch.dict(os.environ, env):
            call_command('ensure_admin', stdout=open(os.devnull, 'w'))
            user = User.objects.get(email='admin@example.com')
            self.assertTrue(user.is_superuser and user.is_staff and user.check_password('a-Long-pass-2026!'))
            self.assertTrue(user.donor_profile.email_verified)
        with mock.patch.dict(os.environ, {**env, 'DJANGO_SUPERUSER_PASSWORD': 'another-Pass-2026!'}):
            call_command('ensure_admin', stdout=open(os.devnull, 'w'))
        user.refresh_from_db()
        self.assertTrue(user.check_password('a-Long-pass-2026!'))
        self.assertEqual(User.objects.count(), 1)

    def test_skips_without_env_or_weak_password(self):
        from django.contrib.auth import get_user_model
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_EMAIL': '', 'DJANGO_SUPERUSER_PASSWORD': ''}):
            call_command('ensure_admin', stdout=open(os.devnull, 'w'))
        with mock.patch.dict(os.environ, {'DJANGO_SUPERUSER_EMAIL': 'a@b.com', 'DJANGO_SUPERUSER_PASSWORD': '123'}):
            call_command('ensure_admin', stdout=open(os.devnull, 'w'), stderr=open(os.devnull, 'w'))
        self.assertEqual(get_user_model().objects.count(), 0)


class R2StorageTests(TestCase):
    def test_url_is_served_by_worker_path(self):
        from core.storage import R2MediaStorage
        storage = R2MediaStorage(bucket_name='b', access_key='k', secret_key='s',
                                 endpoint_url='https://acc.r2.cloudflarestorage.com', region_name='auto')
        self.assertEqual(storage.url('campaigns/ছবি 1.jpg'), '/media/campaigns/%E0%A6%9B%E0%A6%AC%E0%A6%BF%201.jpg')

    def test_cloudflare_country_header_picks_language(self):
        from config.middleware import GeoDefaultLanguageMiddleware as GeoLanguageMiddleware
        rf = RequestFactory()
        with override_settings(ON_CLOUDFLARE=True):
            self.assertEqual(GeoLanguageMiddleware._detect_language(rf.get('/', HTTP_CF_IPCOUNTRY='BD')), 'bn')
            self.assertEqual(GeoLanguageMiddleware._detect_language(rf.get('/', HTTP_CF_IPCOUNTRY='US')), 'en')


class DerivedSecretTests(TestCase):
    def test_matches_worker_and_only_on_cloudflare(self):
        import config.settings as conf
        url = 'postgresql://u:p@ep-x-pooler.ap-southeast-1.aws.neon.tech/neondb?sslmode=require'
        with mock.patch.dict(os.environ, {'DATABASE_URL': url}), mock.patch.object(conf, 'ON_CLOUDFLARE', True):
            # same value cloudflare/src/index.ts derivedSecret(env, 'cron') produces
            self.assertEqual(conf.derived_secret('cron'),
                             '7fea1ecfcc7470509483537bcf2ae8703b1c1146e4430565031549b89412e498')
            self.assertNotEqual(conf.derived_secret('secret-key'), conf.derived_secret('cron'))
        with mock.patch.dict(os.environ, {'DATABASE_URL': url}), mock.patch.object(conf, 'ON_CLOUDFLARE', False):
            self.assertEqual(conf.derived_secret('cron'), '')
