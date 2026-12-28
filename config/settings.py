"""
Django settings for SADKA / সহায়.bd.

Every value that differs between your laptop and the live server comes from
environment variables (or a `.env` file next to manage.py) — see
`.env.example` for the full list with explanations. Nothing in this file
needs editing when you move to a new host.
"""
import os
import sys
from pathlib import Path

import dj_database_url
from decouple import Csv, config
from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent
TESTING = len(sys.argv) > 1 and sys.argv[1] == 'test'

# ══ Core security ══
# DEBUG is OFF unless you explicitly turn it on (only ever on your own
# computer). A forgotten .env on the server can no longer expose tracebacks.
DEBUG = config('DEBUG', default=False, cast=bool)

# Set automatically by the Cloudflare Worker (cloudflare/src/index.ts) for
# the Django container. Requests can only reach the container through that
# Worker, which also fixes the visitor-IP and https headers.
ON_CLOUDFLARE = config('CLOUDFLARE_CONTAINER', default=False, cast=bool)


def derived_secret(purpose):
    """
    On Cloudflare, a secret that wasn't set explicitly is derived from the
    DATABASE_URL Secret (HMAC-SHA256) — one Secret fewer to create by hand.
    The Worker computes the very same value (cloudflare/src/index.ts,
    derivedSecret), so e.g. both sides agree on CRON_SECRET. Anyone holding
    DATABASE_URL already holds all the data, so this adds no new exposure.
    Setting SECRET_KEY / CRON_SECRET as their own Secrets still wins.
    """
    import hashlib
    import hmac
    url = config('DATABASE_URL', default='').strip()
    if not (ON_CLOUDFLARE and url):
        return ''
    return hmac.new(url.encode(), f'sadka:{purpose}'.encode(), hashlib.sha256).hexdigest()


SECRET_KEY = config('SECRET_KEY', default='') or derived_secret('secret-key')
if not SECRET_KEY:
    if DEBUG or TESTING:
        SECRET_KEY = 'django-insecure-local-dev-only-never-use-in-production'
    else:
        raise ImproperlyConfigured(
            'SECRET_KEY is not set. Put a long random value in .env or the '
            "host's environment variables (see .env.example)."
        )

# The site's main address once a domain is attached (e.g. sohay.bd). Empty
# while it runs on the free <name>.<account>.workers.dev address.
PRIMARY_HOST = config('PRIMARY_HOST', default='').strip().lower().replace('https://', '').strip('/')

ALLOWED_HOSTS = config('ALLOWED_HOSTS', default='localhost,127.0.0.1', cast=Csv())
if PRIMARY_HOST:
    ALLOWED_HOSTS += [PRIMARY_HOST, f'www.{PRIMARY_HOST}']
if ON_CLOUDFLARE:
    # *.workers.dev: the free Cloudflare address; localhost: the Worker's own
    # health/cron requests inside Cloudflare.
    ALLOWED_HOSTS += ['.workers.dev', 'localhost', '127.0.0.1']
if TESTING:
    ALLOWED_HOSTS = ['testserver', 'localhost', '127.0.0.1']
# Needed when the site is served over HTTPS on a real domain, e.g.
# CSRF_TRUSTED_ORIGINS=https://sohay.bd,https://www.sohay.bd
CSRF_TRUSTED_ORIGINS = config('CSRF_TRUSTED_ORIGINS', default='', cast=Csv())
if PRIMARY_HOST:
    CSRF_TRUSTED_ORIGINS += [f'https://{PRIMARY_HOST}', f'https://www.{PRIMARY_HOST}']

# Shown on receipts, ID cards, share cards, SMS and emails. SITE_URL is used
# wherever a full link is needed without a browser request (SMS, emails
# sent from management commands).
SITE_DOMAIN = config('SITE_DOMAIN', default='') or PRIMARY_HOST or 'localhost:8000'
SITE_URL = config('SITE_URL', default=f"{'http' if DEBUG else 'https'}://{SITE_DOMAIN}").rstrip('/')

# Admin lives at /<ADMIN_URL>. Changing it from the default 'admin/' cuts
# out most automated password-guessing bots.
ADMIN_URL = config('ADMIN_URL', default='admin/')
if not ADMIN_URL.endswith('/'):
    ADMIN_URL += '/'

INSTALLED_APPS = [
    'django.contrib.admin',
    'django.contrib.auth',
    'django.contrib.contenttypes',
    'django.contrib.sessions',
    'django.contrib.messages',
    'whitenoise.runserver_nostatic',
    'django.contrib.staticfiles',
    'django.contrib.sitemaps',
    'django_ckeditor_5',
    'core',
    'campaigns',
    'accounts',
    'donations',
    'blog',
]

MIDDLEWARE = [
    'django.middleware.security.SecurityMiddleware',
    'whitenoise.middleware.WhiteNoiseMiddleware',
    'django.contrib.sessions.middleware.SessionMiddleware',
    'config.middleware.GeoDefaultLanguageMiddleware',
    'django.middleware.locale.LocaleMiddleware',
    'django.middleware.common.CommonMiddleware',
    'django.middleware.csrf.CsrfViewMiddleware',
    'django.contrib.auth.middleware.AuthenticationMiddleware',
    'django.contrib.messages.middleware.MessageMiddleware',
    'django.middleware.clickjacking.XFrameOptionsMiddleware',
]

ROOT_URLCONF = 'config.urls'

TEMPLATES = [
    {
        'BACKEND': 'django.template.backends.django.DjangoTemplates',
        'DIRS': [BASE_DIR / 'templates'],
        'APP_DIRS': True,
        'OPTIONS': {
            'context_processors': [
                'django.template.context_processors.debug',
                'django.template.context_processors.request',
                'django.contrib.auth.context_processors.auth',
                'django.contrib.messages.context_processors.messages',
                'django.template.context_processors.i18n',
                'config.context_processors.spam_protection',
                'config.context_processors.payment_gateway_info',
                'config.context_processors.general_fund_campaign',
                'core.context_processors.site_settings',
            ],
        },
    },
]

WSGI_APPLICATION = 'config.wsgi.application'

# ══ Database ══
# Local default: SQLite file. On a server set DATABASE_URL, e.g.
#   DATABASE_URL=postgres://user:password@localhost:5432/sohay
#   DATABASE_URL=mysql://user:password@localhost:3306/sohay
# (read through decouple, so it works from the .env file as well as from
# real environment variables)
DATABASES = {
    'default': dj_database_url.parse(
        config('DATABASE_URL', default='') or f"sqlite:///{BASE_DIR / 'db.sqlite3'}",
        conn_max_age=config('DB_CONN_MAX_AGE', default=60, cast=int),
        conn_health_checks=True,
    )
}
if DATABASES['default']['ENGINE'].endswith('postgresql'):
    # Neon's "pooled" connection string goes through PgBouncer in transaction
    # mode, which can't keep server-side cursors open between queries.
    DATABASES['default']['DISABLE_SERVER_SIDE_CURSORS'] = True

# ══ Cache (used by rate limiting, share cards, small lookups) ══
# Default is a file cache, which — unlike Django's in-memory default — is
# shared by every worker process on the same server, so rate limits work.
REDIS_URL = config('REDIS_URL', default='')
# CACHE_BACKEND=db keeps the cache in the database (table django_cache,
# created by `createcachetable`): shared by every container and kept across
# restarts — used on Cloudflare, where a container's own disk is temporary.
CACHE_BACKEND = config('CACHE_BACKEND', default='file')
if TESTING:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache'}}
elif CACHE_BACKEND == 'db':
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.db.DatabaseCache', 'LOCATION': 'django_cache'}}
elif REDIS_URL:
    CACHES = {'default': {'BACKEND': 'django.core.cache.backends.redis.RedisCache', 'LOCATION': REDIS_URL}}
else:
    CACHES = {
        'default': {
            'BACKEND': 'django.core.cache.backends.filebased.FileBasedCache',
            'LOCATION': config('CACHE_DIR', default='') or str(BASE_DIR / 'var' / 'cache'),
            'OPTIONS': {'MAX_ENTRIES': 5000},
        }
    }

AUTH_PASSWORD_VALIDATORS = [
    {'NAME': 'django.contrib.auth.password_validation.UserAttributeSimilarityValidator'},
    {'NAME': 'django.contrib.auth.password_validation.MinimumLengthValidator', 'OPTIONS': {'min_length': 8}},
    {'NAME': 'django.contrib.auth.password_validation.CommonPasswordValidator'},
    {'NAME': 'django.contrib.auth.password_validation.NumericPasswordValidator'},
]

LANGUAGE_CODE = 'bn'
TIME_ZONE = 'Asia/Dhaka'
USE_I18N = True
USE_TZ = True

LANGUAGES = [
    ('bn', 'বাংলা'),
    ('en', 'English'),
]

LOCALE_PATHS = [BASE_DIR / 'locale']

# ══ Static & media files ══
STATIC_URL = '/static/'
STATICFILES_DIRS = [BASE_DIR / 'static']
STATIC_ROOT = BASE_DIR / 'staticfiles'

MEDIA_URL = '/media/'
MEDIA_ROOT = Path(config('MEDIA_ROOT', default='') or str(BASE_DIR / 'media'))

# Uploaded files on Cloudflare R2 (campaign photos, receipts, ID-card
# photos…) when its four values are set; otherwise the media/ folder.
# Django uploads through R2's S3 API; visitors get the files at /media/...
# from the Cloudflare Worker, which reads the same bucket (binding MEDIA),
# so the bucket stays private and no public R2 address is needed.
def _r2_account_id(raw):
    # Accepts the bare id or the whole https://<id>.r2.cloudflarestorage.com address
    import re
    match = re.search(r'([0-9a-f]{32})', raw.strip().lower())
    return match.group(1) if match else raw.strip()


R2_ACCOUNT_ID = _r2_account_id(config('R2_ACCOUNT_ID', default=''))
R2_ACCESS_KEY_ID = config('R2_ACCESS_KEY_ID', default='').strip()
R2_SECRET_ACCESS_KEY = config('R2_SECRET_ACCESS_KEY', default='').strip()
R2_BUCKET_NAME = config('R2_BUCKET_NAME', default='').strip()
USE_R2 = bool(R2_ACCOUNT_ID and R2_ACCESS_KEY_ID and R2_SECRET_ACCESS_KEY and R2_BUCKET_NAME) and not TESTING
if USE_R2:
    # R2 rejects some of the newer default checksum headers of boto3.
    os.environ.setdefault('AWS_REQUEST_CHECKSUM_CALCULATION', 'when_required')
    os.environ.setdefault('AWS_RESPONSE_CHECKSUM_VALIDATION', 'when_required')
    DEFAULT_FILE_STORAGE_CONFIG = {
        'BACKEND': 'core.storage.R2MediaStorage',
        'OPTIONS': {
            'bucket_name': R2_BUCKET_NAME,
            'access_key': R2_ACCESS_KEY_ID,
            'secret_key': R2_SECRET_ACCESS_KEY,
            'endpoint_url': f'https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com',
            'region_name': 'auto',
            'signature_version': 's3v4',
            'default_acl': None,
            'file_overwrite': False,
            'querystring_auth': False,
        },
    }
else:
    DEFAULT_FILE_STORAGE_CONFIG = {'BACKEND': 'django.core.files.storage.FileSystemStorage'}

# WhiteNoise serves /static/ itself on any host (no nginx rule needed).
# Run `python manage.py collectstatic` after every deploy.
STORAGES = {
    'default': DEFAULT_FILE_STORAGE_CONFIG,
    'staticfiles': {
        'BACKEND': (
            'django.contrib.staticfiles.storage.StaticFilesStorage'
            if (DEBUG or TESTING)
            else 'whitenoise.storage.CompressedStaticFilesStorage'
        ),
    },
}

# Uploaded images (campaign photos etc.) are best served by the web server
# (nginx / Apache / the host's static-files panel). On very simple hosts with
# no such option, set SERVE_MEDIA=True and Django will serve them itself.
SERVE_MEDIA = config('SERVE_MEDIA', default=DEBUG, cast=bool)

FILE_UPLOAD_MAX_MEMORY_SIZE = 5 * 1024 * 1024
DATA_UPLOAD_MAX_MEMORY_SIZE = 6 * 1024 * 1024
MAX_IMAGE_UPLOAD_MB = config('MAX_IMAGE_UPLOAD_MB', default=5, cast=int)

DEFAULT_AUTO_FIELD = 'django.db.models.BigAutoField'

# ══ Accounts ══
LOGIN_URL = '/accounts/login/'
LOGIN_REDIRECT_URL = '/accounts/dashboard/'
LOGOUT_REDIRECT_URL = '/'
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24  # 1 day

# ══ HTTPS / proxy ══
# Behind nginx/Apache/a load balancer that terminates HTTPS, set
# USE_X_FORWARDED_PROTO=True so Django knows the request was secure.
if config('USE_X_FORWARDED_PROTO', default=False, cast=bool):
    SECURE_PROXY_SSL_HEADER = ('HTTP_X_FORWARDED_PROTO', 'https')

# Which request header holds the visitor's real IP (for rate limiting).
# Leave empty to use REMOTE_ADDR (correct when nothing sits in front of
# Django). With nginx: CLIENT_IP_HEADER=HTTP_X_REAL_IP and
# `proxy_set_header X-Real-IP $remote_addr;`. For X-Forwarded-For set
# CLIENT_IP_HEADER=HTTP_X_FORWARDED_FOR and NUM_PROXIES to the number of
# proxies you control — the client-supplied part of the header is ignored.
CLIENT_IP_HEADER = config('CLIENT_IP_HEADER', default='')
NUM_PROXIES = config('NUM_PROXIES', default=1, cast=int)

if not DEBUG and not TESTING:
    SECURE_SSL_REDIRECT = config('SECURE_SSL_REDIRECT', default=True, cast=bool)
    # Cloudflare's health check talks to the container directly over http.
    SECURE_REDIRECT_EXEMPT = [r'^healthz/$']
    SESSION_COOKIE_SECURE = True
    CSRF_COOKIE_SECURE = True
    LANGUAGE_COOKIE_SECURE = True
    # Start small; raise to 31536000 (1 year) once HTTPS is confirmed stable.
    SECURE_HSTS_SECONDS = config('SECURE_HSTS_SECONDS', default=3600, cast=int)
    SECURE_HSTS_INCLUDE_SUBDOMAINS = config('SECURE_HSTS_INCLUDE_SUBDOMAINS', default=False, cast=bool)
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = 'same-origin'
X_FRAME_OPTIONS = 'DENY'
SESSION_COOKIE_HTTPONLY = True

# ══ Email ══
# Until EMAIL_HOST is set, emails (verification links, password resets,
# receipts) are written to the log instead of being sent.
EMAIL_HOST = config('EMAIL_HOST', default='')
EMAIL_PORT = config('EMAIL_PORT', default=587, cast=int)
EMAIL_HOST_USER = config('EMAIL_HOST_USER', default='')
EMAIL_HOST_PASSWORD = config('EMAIL_HOST_PASSWORD', default='')
EMAIL_USE_TLS = config('EMAIL_USE_TLS', default=True, cast=bool)
EMAIL_USE_SSL = config('EMAIL_USE_SSL', default=False, cast=bool)
EMAIL_TIMEOUT = 15
EMAIL_BACKEND = config(
    'EMAIL_BACKEND',
    default='django.core.mail.backends.smtp.EmailBackend' if EMAIL_HOST
    else 'core.mail.LogOnlyEmailBackend',
)
DEFAULT_FROM_EMAIL = config('DEFAULT_FROM_EMAIL', default='সহায়.bd <no-reply@localhost>')
SERVER_EMAIL = config('SERVER_EMAIL', default=DEFAULT_FROM_EMAIL)

# People who get an email with the traceback whenever the site errors:
# ADMINS=Munna:munna@example.com,Other:other@example.com
ADMINS = [tuple(item.split(':', 1)) for item in config('ADMINS', default='', cast=Csv()) if ':' in item]

# ══ Logging ══
LOG_LEVEL = config('LOG_LEVEL', default='INFO')
LOG_FILE = config('LOG_FILE', default='')
LOGGING = {
    'version': 1,
    'disable_existing_loggers': False,
    'formatters': {
        'standard': {'format': '%(asctime)s %(levelname)s %(name)s: %(message)s'},
    },
    'filters': {
        'require_debug_false': {'()': 'django.utils.log.RequireDebugFalse'},
    },
    'handlers': {
        'console': {'class': 'logging.StreamHandler', 'formatter': 'standard'},
        'mail_admins': {
            'class': 'django.utils.log.AdminEmailHandler',
            'level': 'ERROR',
            'filters': ['require_debug_false'],
        },
    },
    'root': {'handlers': ['console'], 'level': LOG_LEVEL},
    'loggers': {
        'django': {'handlers': ['console'], 'level': 'INFO', 'propagate': False},
        'django.request': {'handlers': ['console', 'mail_admins'], 'level': 'ERROR', 'propagate': False},
        'django.security': {'handlers': ['console', 'mail_admins'], 'level': 'WARNING', 'propagate': False},
    },
}
if LOG_FILE:
    LOGGING['handlers']['file'] = {
        'class': 'logging.handlers.RotatingFileHandler',
        'filename': LOG_FILE,
        'maxBytes': 5 * 1024 * 1024,
        'backupCount': 5,
        'formatter': 'standard',
        'encoding': 'utf-8',
    }
    LOGGING['root']['handlers'].append('file')
    for name in ('django', 'django.request', 'django.security'):
        LOGGING['loggers'][name]['handlers'].append('file')
if TESTING:
    LOGGING['root']['level'] = 'CRITICAL'
    for name in LOGGING['loggers']:
        LOGGING['loggers'][name]['level'] = 'CRITICAL'

# ══ Blog rich-text editor (CKEditor 5) ══
# Only staff (admin) users can upload images through the editor.
CKEDITOR_5_FILE_UPLOAD_PERMISSION = "staff"
CKEDITOR_5_MAX_FILE_SIZE = 5  # MB

CKEDITOR_5_CONFIGS = {
    'extends': {
        'blockToolbar': [
            'paragraph', 'heading1', 'heading2', 'heading3',
            '|', 'bulletedList', 'numberedList', '|', 'blockQuote',
        ],
        'toolbar': {
            'items': [
                'heading', '|',
                'bold', 'italic', 'underline', 'strikethrough', '|',
                'link', 'blockQuote', 'insertImage', 'mediaEmbed', '|',
                'bulletedList', 'numberedList', 'todoList', '|',
                'insertTable', 'horizontalLine', '|',
                'outdent', 'indent', '|',
                'removeFormat', 'sourceEditing',
            ],
            'shouldNotGroupWhenFull': True,
        },
        'image': {
            'toolbar': [
                'imageTextAlternative', '|',
                'imageStyle:alignLeft', 'imageStyle:alignCenter', 'imageStyle:alignRight', 'imageStyle:side',
            ],
            'styles': ['full', 'side', 'alignLeft', 'alignCenter', 'alignRight'],
        },
        'table': {
            'contentToolbar': ['tableColumn', 'tableRow', 'mergeTableCells', 'tableProperties', 'tableCellProperties'],
        },
        'heading': {
            'options': [
                {'model': 'paragraph', 'title': 'Paragraph', 'class': 'ck-heading_paragraph'},
                {'model': 'heading1', 'view': 'h2', 'title': 'Heading 1', 'class': 'ck-heading_heading1'},
                {'model': 'heading2', 'view': 'h3', 'title': 'Heading 2', 'class': 'ck-heading_heading2'},
                {'model': 'heading3', 'view': 'h4', 'title': 'Heading 3', 'class': 'ck-heading_heading3'},
            ]
        },
    },
}

# ══ Donations ══
DONATION_MIN_AMOUNT = config('DONATION_MIN_AMOUNT', default=10, cast=int)
DONATION_MAX_AMOUNT = config('DONATION_MAX_AMOUNT', default=1000000, cast=int)

# ══ Payment Gateway ══
# 'manual' (default): donor sends money to the displayed bKash/Nagad/Rocket
#   number and types the TrxID; an admin verifies it in the admin panel.
# 'aamarpay' / 'sslcommerz': donor is redirected to the gateway's hosted
#   page and the donation is auto-verified after a server-to-server check.
#   Only takes effect once that gateway's credentials below are filled in —
#   otherwise the site keeps using the manual flow.
ACTIVE_PAYMENT_GATEWAY = config('ACTIVE_PAYMENT_GATEWAY', default='manual')

AAMARPAY_STORE_ID = config('AAMARPAY_STORE_ID', default='')
AAMARPAY_SIGNATURE_KEY = config('AAMARPAY_SIGNATURE_KEY', default='')
AAMARPAY_SANDBOX = config('AAMARPAY_SANDBOX', default=True, cast=bool)

SSLCOMMERZ_STORE_ID = config('SSLCOMMERZ_STORE_ID', default='')
SSLCOMMERZ_STORE_PASSWORD = config('SSLCOMMERZ_STORE_PASSWORD', default='')
SSLCOMMERZ_SANDBOX = config('SSLCOMMERZ_SANDBOX', default=True, cast=bool)

# ══ SMS Gateway ══
# 'console' (default): SMS are only written to the log — nothing is sent.
# 'http': works with almost every Bangladeshi SMS provider (BulkSMSBD,
#   Alpha SMS, SSL Wireless, MiMSMS, ...) — fill in the provider's API URL
#   and parameter names below. See core/sms/http.py and .env.example.
# SMS Gateway BD (smsgateway.com.bd) — the same account and keys as
# SellPunch/Edumi. With both keys set, SMS go out through it automatically.
SMS_GATEWAY_CLIENT_ID = config('SMS_GATEWAY_CLIENT_ID', default='').strip()
SMS_GATEWAY_API_KEY = config('SMS_GATEWAY_API_KEY', default='').strip()
SMS_BACKEND = 'console' if TESTING else config(
    'SMS_BACKEND', default='smsgatewaybd' if (SMS_GATEWAY_CLIENT_ID and SMS_GATEWAY_API_KEY) else 'console')
SMS_API_KEY = config('SMS_API_KEY', default='')
SMS_SENDER_ID = config('SMS_SENDER_ID', default='')
SMS_HTTP_URL = config('SMS_HTTP_URL', default='')
SMS_HTTP_METHOD = config('SMS_HTTP_METHOD', default='POST')
SMS_HTTP_PARAMS = config('SMS_HTTP_PARAMS', default='{}')  # JSON with {to}, {message}, {api_key}, {sender_id}
SMS_HTTP_SEND_AS_JSON = config('SMS_HTTP_SEND_AS_JSON', default=False, cast=bool)
SMS_HTTP_SUCCESS_TEXT = config('SMS_HTTP_SUCCESS_TEXT', default='')
SMS_NUMBER_FORMAT = config('SMS_NUMBER_FORMAT', default='880')  # '880' -> 8801XXXXXXXXX, '01' -> 01XXXXXXXXX, '+880'

# What to send automatically when an admin verifies a donation.
NOTIFY_DONOR_SMS_ON_VERIFY = config('NOTIFY_DONOR_SMS_ON_VERIFY', default=True, cast=bool)
NOTIFY_DONOR_EMAIL_ON_VERIFY = config('NOTIFY_DONOR_EMAIL_ON_VERIFY', default=True, cast=bool)

# ══ Backups (python manage.py backup_site) ══
BACKUP_DIR = config('BACKUP_DIR', default='') or str(BASE_DIR / 'var' / 'backups')
BACKUP_KEEP_DAYS = config('BACKUP_KEEP_DAYS', default=14, cast=int)

# ══ Scheduled jobs on Cloudflare ══
# The Worker's daily cron calls /internal/cron/daily/ with this secret (the
# Worker and the container both get it from the same Cloudflare Secret).
CRON_SECRET = config('CRON_SECRET', default='').strip() or derived_secret('cron')

if TESTING:
    import warnings
    warnings.filterwarnings('ignore', message='No directory at', module='whitenoise.base')
