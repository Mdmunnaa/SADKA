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
