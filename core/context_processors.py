from .models import SiteSettings


def site_settings(request):
    """{{ site }} in every template — contact info, Trust registration etc.
    Cached for 5 minutes (and cleared whenever it's saved in admin)."""
    try:
        return {'site': SiteSettings.load()}
    except Exception:  # e.g. table not migrated yet
        return {'site': None}
