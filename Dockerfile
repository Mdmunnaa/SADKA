# ============================================================
# সহায়.bd (SADKA) — Cloudflare Containers-এর ইমেজ
# Cloudflare-এ চালানোর ধাপ: cloudflare/README.md
# ============================================================
FROM python:3.13-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

# Requirements first: when only code changes, this layer comes from cache.
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Collect CSS/JS/images for WhiteNoise. No database needed for this step.
RUN DEBUG=False SECRET_KEY=collectstatic-only python manage.py collectstatic --no-input -v 0 \
    && useradd --create-home --uid 10001 app \
    && mkdir -p /app/var && chown -R app:app /app

USER app
EXPOSE 8080

CMD ["sh", "deploy/container-start.sh"]
