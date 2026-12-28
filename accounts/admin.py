from django.contrib import admin
from django.db.models import Count, Q, Sum
from django.utils import timezone

from donations.services import claim_guest_donations

from .models import DonorProfile


@admin.register(DonorProfile)
class DonorProfileAdmin(admin.ModelAdmin):
    list_display = ['display_name', 'user_email', 'phone', 'email_verified', 'total_donated_col',
                    'donation_count_col', 'created_at']
    list_filter = ['email_verified']
    search_fields = ['user__email', 'user__first_name', 'user__last_name', 'phone']
    readonly_fields = ['created_at', 'email_verified_at']
    list_select_related = ['user']
    actions = ['mark_email_verified']

    def get_queryset(self, request):
        # One query for the whole list instead of two per row.
        return super().get_queryset(request).annotate(
            _total=Sum('user__donations__amount', filter=Q(user__donations__is_verified=True)),
            _count=Count('user__donations', filter=Q(user__donations__is_verified=True)),
        )

    @admin.display(description='ইমেইল', ordering='user__email')
    def user_email(self, obj):
        return obj.user.email

    @admin.display(description='মোট দান', ordering='_total')
    def total_donated_col(self, obj):
        return f"৳{obj._total or 0}"

    @admin.display(description='দানের সংখ্যা', ordering='_count')
    def donation_count_col(self, obj):
        return obj._count

    @admin.action(description='ইমেইল যাচাইকৃত হিসেবে চিহ্নিত করুন (ফোনে নিশ্চিত হওয়ার পর)')
    def mark_email_verified(self, request, queryset):
        claimed = 0
        for profile in queryset.select_related('user'):
            if not profile.email_verified:
                profile.email_verified = True
                profile.email_verified_at = timezone.now()
                profile.save(update_fields=['email_verified', 'email_verified_at'])
                claimed += claim_guest_donations(profile.user)
        self.message_user(request, f'হয়েছে। {claimed} টি পুরনো দান সংশ্লিষ্ট অ্যাকাউন্টে যুক্ত হয়েছে।')
