from django.contrib import admin
from django.utils.html import format_html

from .models import Campaign, CampaignUpdate, Category, Comment, Expense, Volunteer


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ['name', 'icon']


class CampaignUpdateInline(admin.TabularInline):
    model = CampaignUpdate
    extra = 1
    fields = ['title', 'content', 'image', 'image_preview']
    readonly_fields = ['image_preview']

    def image_preview(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="height:60px;border-radius:6px;object-fit:cover;" />', obj.image.url)
        return "—"
    image_preview.short_description = "প্রিভিউ"


class ExpenseInline(admin.TabularInline):
    model = Expense
    extra = 0
    fields = ['spent_on', 'title', 'amount', 'receipt_image', 'is_public']
    show_change_link = True


@admin.register(Campaign)
class CampaignAdmin(admin.ModelAdmin):
    list_display = ['thumbnail', 'title', 'translation_status', 'category', 'status', 'target_amount', 'raised_amount', 'progress_percent', 'is_featured', 'created_at']
    list_display_links = ['title']
    list_filter = ['status', 'category', 'is_featured']
    search_fields = ['title', 'description']
    list_editable = ['status', 'is_featured']
    # NOTE: no prepopulated_fields for slug — Django admin's JavaScript
    # strips Bengali vowel signs ("রহিমের চিকিৎসা" -> "রহমর-চকৎস"). Leave the
    # slug blank and Campaign.save() builds a correct Bengali slug.
    inlines = [CampaignUpdateInline, ExpenseInline]
    readonly_fields = ['raised_amount', 'spent_summary', 'created_at', 'updated_at', 'image_preview_large']
    actions = ['translate_to_english']

    fieldsets = (
        ('মূল তথ্য', {
            'fields': ('title', 'slug', 'category', 'status', 'is_featured')
        }),
        ('বিবরণ', {
            'fields': ('short_description', 'description', 'image', 'image_preview_large', 'location')
        }),
        ('English Translation (স্বয়ংক্রিয়)', {
            'fields': ('title_en', 'short_description_en', 'description_en'),
            'classes': ('collapse',),
            'description': 'এই ফিল্ডগুলো "Translate to English" action দিয়ে স্বয়ংক্রিয়ভাবে পূরণ হয়। চাইলে সরাসরি এডিটও করতে পারবেন।'
        }),
        ('অর্থ সংক্রান্ত', {
            'fields': ('target_amount', 'raised_amount', 'spent_summary', 'deadline')
        }),
        ('পেমেন্ট নম্বর', {
            'fields': ('bkash_number', 'nagad_number', 'rocket_number')
        }),
    )

    def get_changeform_initial_data(self, request):
        # New campaigns start with the organisation's default payment numbers
        # (set once in সাইট সেটিংস).
        initial = super().get_changeform_initial_data(request)
        from core.models import SiteSettings
        site = SiteSettings.load()
        initial.setdefault('bkash_number', site.default_bkash_number)
        initial.setdefault('nagad_number', site.default_nagad_number)
        initial.setdefault('rocket_number', site.default_rocket_number)
        return initial

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in instances:
            if isinstance(obj, Expense) and not obj.created_by_id:
                obj.created_by = request.user
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()

    @admin.display(description='খরচ / অবশিষ্ট')
    def spent_summary(self, obj):
        if not obj.pk:
            return '—'
        spent = obj.total_spent
        return f"খরচ ৳{spent:,.0f} · অবশিষ্ট ৳{obj.raised_amount - spent:,.0f}"

    def thumbnail(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="height:45px;width:70px;border-radius:6px;object-fit:cover;" />', obj.image.url)
        return format_html('<div style="height:45px;width:70px;border-radius:6px;background:#f3f4f6;display:flex;align-items:center;justify-content:center;color:#9ca3af;font-size:11px;">No Image</div>')
    thumbnail.short_description = "ছবি"

    def image_preview_large(self, obj):
        if obj.image:
            return format_html('<img src="{}" style="max-height:220px;border-radius:10px;border:1px solid #d1d5db;" />', obj.image.url)
        return "এখনো কোনো ছবি আপলোড করা হয়নি"
    image_preview_large.short_description = "ছবির প্রিভিউ"

    def translation_status(self, obj):
        if obj.title_en:
            return format_html('<span style="color:#15803d;font-weight:700;">✓ EN</span>')
        return format_html('<span style="color:#9ca3af;">— বাংলা শুধু</span>')
    translation_status.short_description = "অনুবাদ"

    def translate_to_english(self, request, queryset):
        success_count = 0
        fail_count = 0
        for campaign in queryset:
            if campaign.auto_translate_to_english():
                success_count += 1
            else:
                fail_count += 1

        if success_count:
            self.message_user(request, f"{success_count} টি ক্যাম্পেইন সফলভাবে English-এ অনুবাদ হয়েছে।")
        if fail_count:
            self.message_user(
                request,
                f"{fail_count} টি ক্যাম্পেইন অনুবাদ করা যায়নি (সম্ভবত ইন্টারনেট/translation সার্ভিস সমস্যা)। পরে আবার চেষ্টা করুন।",
                level='WARNING'
            )
    translate_to_english.short_description = "🌐 Translate selected campaigns to English"


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = ['name', 'campaign', 'user', 'message_short', 'is_approved', 'created_at']
    list_filter = ['is_approved', 'campaign']
    search_fields = ['name', 'message']
    list_editable = ['is_approved']
    readonly_fields = ['created_at', 'user']

    def message_short(self, obj):
        return obj.message[:60] + ('...' if len(obj.message) > 60 else '')
    message_short.short_description = "মন্তব্য"


@admin.register(Expense)
class ExpenseAdmin(admin.ModelAdmin):
    list_display = ['spent_on', 'campaign', 'title', 'amount', 'has_receipt', 'is_public', 'created_by']
    list_filter = ['is_public', 'campaign']
    search_fields = ['title', 'note', 'campaign__title']
    date_hierarchy = 'spent_on'
    list_select_related = ['campaign', 'created_by']

    @admin.display(boolean=True, description='রশিদ')
    def has_receipt(self, obj):
        return bool(obj.receipt_image)

    def save_model(self, request, obj, form, change):
        if not obj.created_by_id:
            obj.created_by = request.user
        super().save_model(request, obj, form, change)


@admin.register(Volunteer)
class VolunteerAdmin(admin.ModelAdmin):
    list_display = ['name', 'phone', 'volunteer_id', 'profession', 'address_short', 'status', 'created_at']
    list_filter = ['status']
    list_editable = ['status']
    ordering = ['-created_at']

    def _can_see_nid(self, request):
        return request.user.has_perm('campaigns.view_volunteer_nid')

    def get_search_fields(self, request):
        fields = ['name', 'phone', 'email', 'volunteer_id']
        if self._can_see_nid(request):
            fields.append('nid')
        return fields

    def get_readonly_fields(self, request, obj=None):
        ro = ['created_at', 'volunteer_id', 'approved_at', 'photo_preview', 'user']
        if not self._can_see_nid(request):
            ro.append('nid_masked')
        return ro

    def get_fieldsets(self, request, obj=None):
        nid_field = 'nid' if self._can_see_nid(request) else 'nid_masked'
        return (
            ('ব্যক্তিগত তথ্য', {
                'fields': ('user', 'name', 'phone', 'email', 'profession', 'address', nid_field)
            }),
            ('ছবি (ID card ও verify পেজে দেখাবে)', {
                'fields': ('photo', 'photo_preview'),
            }),
            ('আবেদন', {
                'fields': ('why_volunteer',)
            }),
            ('অ্যাডমিন সিদ্ধান্ত', {
                'fields': ('status', 'note', 'created_at', 'approved_at', 'volunteer_id'),
                'description': 'Status "অনুমোদিত" করে সেভ করলে Volunteer ID স্বয়ংক্রিয়ভাবে তৈরি হবে। '
                               'ID card এ ছবি দেখাতে চাইলে অনুমোদনের আগে/সাথে ছবি আপলোড করুন।',
            }),
        )

    @admin.display(description='NID')
    def nid_masked(self, obj):
        return f"{obj.masked_nid}  (পুরো নম্বর দেখার অনুমতি নেই)"

    @admin.display(description='ঠিকানা')
    def address_short(self, obj):
        return obj.address[:40] + '…' if len(obj.address) > 40 else obj.address

    @admin.display(description='প্রিভিউ')
    def photo_preview(self, obj):
        if obj.photo:
            return format_html('<img src="{}" style="max-width:150px;border-radius:8px;" />', obj.photo.url)
        return "(কোনো ছবি আপলোড করা হয়নি)"

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if obj.status == 'approved' and not obj.photo:
            self.message_user(
                request,
                f"{obj.name} অনুমোদিত হয়েছে (ID: {obj.volunteer_id}), কিন্তু কোনো ছবি আপলোড করা হয়নি — "
                f"ID card এ ছবির জায়গায় '?' দেখাবে। ছবি যোগ করে আবার সেভ করুন।",
                level='WARNING',
            )
