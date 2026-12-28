"""
Endpoints used by the Cloudflare Worker (cloudflare/src/index.ts):

  /healthz/              — "is the server up?" Cloudflare checks it before
                           sending traffic; never touches the database.
  /internal/cron/daily/  — once a day: recurring-sadaqah reminders and
                           clearing expired sessions. Needs the CRON_SECRET
                           header; without it the page doesn't exist (404).

Anywhere else, run the same jobs with cron:
    python manage.py send_recurring_reminders
    python manage.py clearsessions
"""
import hmac
import io
import logging

from django.conf import settings
from django.core.management import call_command
from django.http import Http404, HttpResponse, JsonResponse
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

logger = logging.getLogger(__name__)


@never_cache
def healthz(request):
    return HttpResponse('ok', content_type='text/plain')


def _check_cron_secret(request):
    secret = getattr(settings, 'CRON_SECRET', '')
    given = request.headers.get('X-Cron-Secret', '')
    if not secret or not hmac.compare_digest(secret.encode(), given.encode()):
        raise Http404


DAILY_COMMANDS = ('send_recurring_reminders', 'clearsessions')


@csrf_exempt
@require_POST
def cron_daily(request):
    _check_cron_secret(request)
    results = {}
    for name in DAILY_COMMANDS:
        out = io.StringIO()
        try:
            call_command(name, stdout=out, stderr=out)
            results[name] = out.getvalue().strip()[-500:] or 'ok'
        except Exception as exc:  # one failing job must not stop the others
            logger.exception('daily cron: %s failed', name)
            results[name] = f'error: {exc}'
    return JsonResponse(results)
