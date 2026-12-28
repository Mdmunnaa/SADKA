from django.contrib import admin
from django.shortcuts import redirect
from django.urls import reverse
from django.utils.html import format_html

from .models import SiteSettings, SMSLog, Trustee


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    """Single settings page — the list view jumps straight into the form."""
    fieldsets = (
        ('প্রতিষ্ঠান', {'fields': ('org_name', 'org_name_en', 'tagline')}),
        ('যোগাযোগ (খালি রাখলে সাইটে দেখাবে না)', {
            'fields': ('contact_email', 'contact_phone', 'whatsapp_number', 'facebook_url', 'youtube_url',
                       'office_address', 'office_hours'),
        }),
        ('ট্রাস্ট নিবন্ধন', {
            'fields': ('trust_name', 'registration_no', 'registration_date', 'registration_authority'),
            'description': 'রেজিস্ট্রেশন নম্বর না দেওয়া পর্যন্ত "পরিচালনা পর্ষদ" ও "তহবিল ব্যবহার নীতি" পাতায় '
                           '"নিবন্ধন প্রক্রিয়াধীন" দেখাবে। নিবন্ধন হলে শুধু এখানে তথ্যগুলো বসিয়ে সেভ করুন।',
        }),
        ('তহবিল ব্যবহার নীতি', {'fields': ('admin_cost_cap_percent', 'annual_audit_report', 'audit_report_year')}),
        ('নতুন ক্যাম্পেইনের ডিফল্ট পেমেন্ট নম্বর', {
            'fields': ('default_bkash_number', 'default_nagad_number', 'default_rocket_number'),
        }),
    )

    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = SiteSettings.load()
        return redirect(reverse('admin:core_sitesettings_change', args=[obj.pk]))


@admin.register(Trustee)
class TrusteeAdmin(admin.ModelAdmin):
    list_display = ['name', 'role', 'order', 'is_active']
    list_editable = ['order', 'is_active']


@admin.register(SMSLog)
class SMSLogAdmin(admin.ModelAdmin):
    list_display = ['created_at', 'to', 'purpose', 'backend', 'success_badge', 'short_message']
    list_filter = ['success', 'purpose', 'backend']
    search_fields = ['to', 'message']
    date_hierarchy = 'created_at'

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    @admin.display(description='অবস্থা', boolean=False)
    def success_badge(self, obj):
        if obj.backend == 'console':
            return format_html('<span style="color:#6b7280;">লগে লেখা (পাঠানো হয়নি)</span>')
        return format_html('<span style="color:{};">{}</span>', '#15803d' if obj.success else '#b91c1c',
                           'পাঠানো হয়েছে' if obj.success else 'ব্যর্থ')

    @admin.display(description='মেসেজ')
    def short_message(self, obj):
        return obj.message[:60] + ('…' if len(obj.message) > 60 else '')
