"""
Media storage on Cloudflare R2.

Django writes and reads files through R2's S3-compatible API (django-storages).
Visitors are given plain /media/<name> links: the Cloudflare Worker answers
those straight from the same bucket through its R2 binding (cloudflare/src/
index.ts), with edge caching. So the bucket never has to be made public and
the site needs no separate media domain.
"""
from urllib.parse import urljoin

from django.conf import settings
from django.utils.encoding import filepath_to_uri
from storages.backends.s3 import S3Storage


class R2MediaStorage(S3Storage):
    def url(self, name, parameters=None, expire=None, http_method=None):
        return urljoin(settings.MEDIA_URL, filepath_to_uri(name))
