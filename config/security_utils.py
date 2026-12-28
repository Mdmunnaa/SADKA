"""
Small shared helpers used by more than one part of config/ (middleware,
spam protection, rate limiting) — kept here so none of them duplicates the
others' logic.
"""
from django.conf import settings
from django.utils.http import url_has_allowed_host_and_scheme


def get_client_ip(request):
    """
    The visitor's real IP address, for rate limiting and geo lookup.

    X-Forwarded-For can NOT simply be trusted: anyone can send that header
    with any value, and its *first* entry is exactly the part the visitor
    controls. So:
      - CLIENT_IP_HEADER empty (default): use REMOTE_ADDR — correct when
        nothing sits between the visitor and Django.
      - CLIENT_IP_HEADER=HTTP_X_REAL_IP (nginx `proxy_set_header X-Real-IP
        $remote_addr;`): use that header, which your own proxy overwrites.
      - CLIENT_IP_HEADER=HTTP_X_FORWARDED_FOR: take the entry added by the
        outermost proxy you control (NUM_PROXIES from the right), never the
        client-supplied left part.
    """
    header = getattr(settings, 'CLIENT_IP_HEADER', '')
    remote = request.META.get('REMOTE_ADDR', '')
    if not header:
        return remote
    value = request.META.get(header, '')
    if not value:
        return remote
    if header == 'HTTP_X_FORWARDED_FOR':
        parts = [p.strip() for p in value.split(',') if p.strip()]
        num = max(int(getattr(settings, 'NUM_PROXIES', 1)), 1)
        if len(parts) >= num:
            return parts[-num]
        return remote
    return value.strip()


def safe_redirect_target(request, candidate, fallback):
    """Return `candidate` only if it points back to this site (blocks the
    `?next=https://evil.example` open-redirect trick), else `fallback`."""
    if candidate and url_has_allowed_host_and_scheme(
        candidate,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        return candidate
    return fallback
