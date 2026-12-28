from functools import wraps

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.sitemaps.views import sitemap
from django.urls import include, path, re_path, register_converter
from django.views.generic import TemplateView
from django.views.static import serve as static_serve

from blog.sitemaps import BlogSitemap
from campaigns.converters import UnicodeSlugConverter
from campaigns.dashboard_views import admin_dashboard, audit_report
from campaigns.sitemaps import CampaignSitemap, StaticViewSitemap
from core.views import cron_daily, healthz

# Registered once, here, before any app urls (which use it) are included.
register_converter(UnicodeSlugConverter, 'uslug')

admin.site.site_header = "সহায় - Admin Panel"
admin.site.site_title = "সহায় Admin"
admin.site.index_title = "ড্যাশবোর্ড"


def _rate_limited_admin_login(view):
    """Same failed-login limits as the donor login (per IP and per username),
    so the admin password can't be guessed by brute force."""
    from accounts.views import login_attempt_blocked, record_failed_login

    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if request.method == 'POST':
            username = request.POST.get('username', '')
            if login_attempt_blocked(request, username):
                messages.error(request, 'অনেকবার ভুল চেষ্টা হয়েছে। ১৫ মিনিট পর আবার চেষ্টা করুন।')
                request.method = 'GET'  # just show the login form again
                return view(request, *args, **kwargs)
            response = view(request, *args, **kwargs)
            if response.status_code != 302:  # login failed (form re-rendered)
                record_failed_login(request, username)
            return response
        return view(request, *args, **kwargs)
    return wrapper


admin.site.login = _rate_limited_admin_login(admin.site.login)

sitemaps = {
    'campaigns': CampaignSitemap,
    'blog': BlogSitemap,
    'static': StaticViewSitemap,
}

urlpatterns = [
    path('healthz/', healthz, name='healthz'),
    path('internal/cron/daily/', cron_daily, name='cron_daily'),
    path(settings.ADMIN_URL, admin.site.urls),
    path('i18n/', include('django.conf.urls.i18n')),
    path('ckeditor5/', include('django_ckeditor_5.urls')),
    path('dashboard/', admin_dashboard, name='admin_dashboard'),
    path('dashboard/audit-report/', audit_report, name='audit_report'),
    path('sitemap.xml', sitemap, {'sitemaps': sitemaps}, name='django.contrib.sitemaps.views.sitemap'),
    path('robots.txt', TemplateView.as_view(template_name='robots.txt', content_type='text/plain'), name='robots_txt'),
    path('accounts/', include('accounts.urls')),
    path('', include('campaigns.urls')),
    path('', include('donations.urls')),
    path('', include('blog.urls')),
]

# Uploaded files. Prefer letting nginx/Apache/the host serve /media/ (see
# README); SERVE_MEDIA=True makes Django do it on hosts with no such option.
# With R2 (Cloudflare) the Worker serves /media/ from the bucket instead.
if settings.SERVE_MEDIA and not settings.USE_R2:
    urlpatterns += [
        re_path(r'^media/(?P<path>.*)$', static_serve, {'document_root': settings.MEDIA_ROOT}),
    ]

handler404 = 'campaigns.views.custom_404'
handler500 = 'campaigns.views.custom_500'
