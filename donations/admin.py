from django.contrib import admin, messages
from django.db.models import Count, Exists, OuterRef, Q
from django.utils.html import format_html

from .models import Donation, RecurringReminder
from .services import DuplicateReference, set_donation_status, verify_donation

STATUS_COLORS = {
    Donation.STATUS_PENDING: '#d97706',
    Donation.STATUS_VERIFIED: '#15803d',
    Donation.STATUS_REJECTED: '#b91c1c',
    Donation.STATUS_FAILED: '#6b7280',
    Donation.STATUS_CANCELLED: '#6b7280',
}


class DuplicateReferenceFilter(admin.SimpleListFilter):
    title = 'একই TrxID'
    parameter_name = 'dup_ref'

    def lookups(self, request, model_admin):
        return [('yes', 'একই TrxID একাধিকবার ব্যবহৃত')]

    def queryset(self, request, queryset):
        if self.value() == 'yes':
            dupes = (Donation.objects.exclude(payment_reference='')
                     .values('payment_method', 'payment_reference')
                     .annotate(n=Count('id')).filter(n__gt=1))
            q = Q(pk__in=[])
            for d in dupes:
                q |= Q(payment_method=d['payment_method'], payment_reference=d['payment_reference'])
            return queryset.filter(q)
        return queryset


@admin.register(Donation)
class DonationAdmin(admin.ModelAdmin):
    list_display = ['display_name', 'campaign', 'amount', 'payment_method', 'reference_with_warning',
                    'status_badge', 'donor_phone', 'created_at']
    list_filter = ['status', DuplicateReferenceFilter, 'payment_method', 'gateway', 'campaign']
    search_fields = ['donor_name', 'donor_phone', 'donor_email', 'payment_reference', 'transaction_id']
    list_select_related = ['campaign']
    date_hierarchy = 'created_at'
    actions = ['verify_selected', 'reject_selected', 'mark_pending_selected']
    readonly_fields = ['transaction_id', 'created_at', 'user', 'verified_by', 'verified_at',
                       'gateway', 'gateway_val_id', 'notified_at', 'duplicate_warning']

    fieldsets = (
        ('ডোনার তথ্য', {
            'fields': ('user', 'donor_name', 'donor_phone', 'donor_email', 'is_anonymous', 'message')
        }),
        ('পেমেন্ট তথ্য', {
            'fields': ('campaign', 'amount', 'payment_method', 'payment_reference', 'duplicate_warning', 'status',
                       'admin_note')
        }),
        ('যাচাই ও সিস্টেম', {
            'fields': ('verified_by', 'verified_at', 'notified_at', 'gateway', 'gateway_val_id',
                       'transaction_id', 'created_at'),
            'classes': ('collapse',),
        }),
    )

    def get_queryset(self, request):
        # One query for the "same TrxID used elsewhere" warning on every row.
        same_ref = Donation.objects.filter(
            payment_method=OuterRef('payment_method'), payment_reference=OuterRef('payment_reference'),
        ).exclude(pk=OuterRef('pk'))
        return super().get_queryset(request).annotate(_has_dup=Exists(same_ref))

    # Financial records are never deleted by staff — reject them instead.
    def has_delete_permission(self, request, obj=None):
        return request.user.is_superuser

    @admin.display(description='অবস্থা', ordering='status')
    def status_badge(self, obj):
        return format_html(
            '<span style="background:{};color:#fff;padding:2px 8px;border-radius:999px;font-size:11px;">{}</span>',
            STATUS_COLORS.get(obj.status, '#6b7280'), obj.get_status_display(),
        )

    @admin.display(description='TrxID / Reference', ordering='payment_reference')
    def reference_with_warning(self, obj):
        if not obj.payment_reference:
            return '—'
        has_dup = getattr(obj, '_has_dup', None)
        if has_dup is None:
            has_dup = obj.duplicate_reference_qs.exists()
        if has_dup:
            return format_html('<span style="color:#b91c1c;font-weight:700;" title="এই TrxID অন্য দানেও ব্যবহৃত">⚠ {}</span>',
                               obj.payment_reference)
        return obj.payment_reference

    @admin.display(description='সতর্কতা')
    def duplicate_warning(self, obj):
        if not obj.pk or not obj.payment_reference:
            return '—'
        others = obj.duplicate_reference_qs
        if not others.exists():
            return '✓ এই TrxID অন্য কোনো দানে নেই'
        verified = others.filter(is_verified=True).exists()
        return format_html(
            '<b style="color:#b91c1c;">⚠ এই TrxID আরও {} টি দানে ব্যবহৃত হয়েছে{}।</b>',
            others.count(), ' — এর মধ্যে একটি আগেই যাচাইকৃত, এটি যাচাই করা যাবে না' if verified else '',
        )

    def save_model(self, request, obj, form, change):
        becoming_verified = obj.status == Donation.STATUS_VERIFIED and not obj.was_verified
        if becoming_verified:
            if obj.payment_reference and obj.duplicate_reference_qs.filter(is_verified=True).exists():
                obj.status = Donation.STATUS_PENDING
                self.message_user(request, f'TrxID {obj.payment_reference} দিয়ে আগেই আরেকটি দান যাচাই করা হয়েছে — '
                                           'এটি "যাচাই বাকি" অবস্থায় রাখা হলো।', level=messages.ERROR)
            else:
                obj.verified_by = request.user
        elif obj.status != Donation.STATUS_VERIFIED:
            obj.verified_at = None
            # For a rejection, remember who rejected it; otherwise clear.
            if obj.status == Donation.STATUS_REJECTED and 'status' in form.changed_data:
                obj.verified_by = request.user
            elif obj.status != Donation.STATUS_REJECTED:
                obj.verified_by = None
        super().save_model(request, obj, form, change)
        # raised_amount is recalculated automatically (donations/signals.py).

    @admin.action(description='✅ নির্বাচিত দানগুলো যাচাই (verify) করুন')
    def verify_selected(self, request, queryset):
        done, dup = 0, []
        for donation in queryset.select_related('campaign'):
            try:
                if verify_donation(donation, by_user=request.user):
                    done += 1
            except DuplicateReference:
                dup.append(donation.payment_reference)
        if done:
            self.message_user(request, f'{done} টি দান যাচাই করা হয়েছে।', level=messages.SUCCESS)
        if dup:
            self.message_user(request, f'{len(dup)} টি দান যাচাই করা হয়নি — TrxID আগেই অন্য দানে যাচাইকৃত: '
                                       f'{", ".join(dup[:10])}', level=messages.ERROR)

    @admin.action(description='❌ নির্বাচিত দানগুলো বাতিল (ভুয়া/মেলেনি) করুন')
    def reject_selected(self, request, queryset):
        n = sum(1 for d in queryset if set_donation_status(d, Donation.STATUS_REJECTED, by_user=request.user))
        self.message_user(request, f'{n} টি দান বাতিল করা হয়েছে।', level=messages.WARNING)

    @admin.action(description='↩ নির্বাচিত দানগুলো আবার "যাচাই বাকি" করুন')
    def mark_pending_selected(self, request, queryset):
        n = sum(1 for d in queryset if set_donation_status(d, Donation.STATUS_PENDING))
        self.message_user(request, f'{n} টি দান "যাচাই বাকি" করা হয়েছে।')


@admin.register(RecurringReminder)
class RecurringReminderAdmin(admin.ModelAdmin):
    list_display = ['__str__', 'campaign', 'amount', 'frequency', 'is_active', 'last_reminded_at', 'created_at']
    list_filter = ['frequency', 'is_active', 'campaign']
    search_fields = ['name', 'phone', 'email']
    list_editable = ['is_active']
    readonly_fields = ['created_at', 'last_reminded_at']
