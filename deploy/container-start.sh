#!/bin/sh
# Start command of the Cloudflare container (Dockerfile CMD).
# 1) Database changes (migrate), the shared cache table, staff roles and the
#    first admin account — each is quick and does nothing when already done.
#    A failure is logged but the site still starts.
# 2) The site itself (gunicorn on port 8080).
#    --keep-alive 75: keep Cloudflare's connection open longer than its own
#    idle timeout, so a request never lands on a socket gunicorn just closed.
python manage.py migrate --no-input || echo "migrate failed — see the log above"
python manage.py createcachetable || echo "createcachetable failed"
python manage.py setup_roles > /dev/null || echo "setup_roles failed"
python manage.py ensure_admin || echo "ensure_admin failed"

exec gunicorn config.wsgi:application \
    --bind 0.0.0.0:8080 \
    --preload \
    --workers "${WEB_WORKERS:-2}" --threads 4 --worker-class gthread \
    --timeout 60 --graceful-timeout 20 \
    --keep-alive 75 \
    --forwarded-allow-ips "*" \
    --access-logfile -
