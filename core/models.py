from django.core.cache import cache
from django.db import models

from campaigns.models import validate_image_upload

SITE_SETTINGS_CACHE_KEY = 'core:site-settings:v1'


class SiteSettings(models.Model):
    """
    One row of organisation-wide information, edited from the admin panel
    (সাইট সেটিংস) — contact details, Trust registration, fund-use policy.

    Anything left blank is simply not shown on the site (no "[বসান]"
    placeholders), and the trustees/transparency pages show a clear
    "নিবন্ধন প্রক্রিয়াধীন" notice until the registration number is filled in.
    """
    org_name = models.CharField('প্রতিষ্ঠানের নাম (বাংলা)', max_length=150, default='সহায়.bd')
    org_name_en = models.CharField('প্রতিষ্ঠানের নাম (English)', max_length=150, default='Sohay.bd',
                                   help_text='রসিদ ও English ভার্সনে দেখাবে')
    tagline = models.CharField('ট্যাগলাইন', max_length=200, blank=True, default='সমাজের পাশে, সবসময়')

    # ── Contact ──
    contact_email = models.EmailField('যোগাযোগের ইমেইল', blank=True)
    contact_phone = models.CharField('যোগাযোগের ফোন', max_length=30, blank=True)
    whatsapp_number = models.CharField('WhatsApp নম্বর', max_length=30, blank=True)
    facebook_url = models.URLField('Facebook পেজ', blank=True)
    youtube_url = models.URLField('YouTube চ্যানেল', blank=True)
    office_address = models.TextField('অফিসের ঠিকানা', blank=True)
    office_hours = models.CharField('অফিস সময়', max_length=200, blank=True,
                                    help_text='যেমন: রবি–বৃহস্পতি, সকাল ৯টা – বিকাল ৫টা')

    # ── Trust registration (fill in once registration is complete) ──
    trust_name = models.CharField('ট্রাস্টের নিবন্ধিত নাম', max_length=200, blank=True)
    registration_no = models.CharField('রেজিস্ট্রেশন নম্বর', max_length=100, blank=True,
                                       help_text='এটা পূরণ না করা পর্যন্ত সাইটে "নিবন্ধন প্রক্রিয়াধীন" দেখাবে')
    registration_date = models.DateField('রেজিস্ট্রেশনের তারিখ', null=True, blank=True)
    registration_authority = models.CharField('নিবন্ধনকারী কর্তৃপক্ষ', max_length=200, blank=True,
                                              help_text='যেমন: সাব-রেজিস্ট্রি অফিস, সাভার, ঢাকা')

    # ── Fund-use policy (transparency page) ──
    admin_cost_cap_percent = models.PositiveSmallIntegerField(
        'প্রশাসনিক খরচের সর্বোচ্চ সীমা (%)', null=True, blank=True,
        help_text='খালি থাকলে নীতিটি "চূড়ান্ত হচ্ছে" হিসেবে দেখাবে')
    annual_audit_report = models.FileField('সর্বশেষ বার্ষিক অডিট রিপোর্ট (PDF)', upload_to='reports/',
                                           blank=True, null=True)
    audit_report_year = models.CharField('অডিট রিপোর্টের বছর', max_length=20, blank=True)

    # ── Default payment numbers for new campaigns ──
    default_bkash_number = models.CharField('ডিফল্ট বিকাশ নম্বর', max_length=20, blank=True)
    default_nagad_number = models.CharField('ডিফল্ট নগদ নম্বর', max_length=20, blank=True)
    default_rocket_number = models.CharField('ডিফল্ট রকেট নম্বর', max_length=20, blank=True)

    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'সাইট সেটিংস'
        verbose_name_plural = 'সাইট সেটিংস'

    def __str__(self):
        return 'সাইট সেটিংস'

    @property
    def is_registered(self):
        return bool(self.registration_no.strip())

    def save(self, *args, **kwargs):
        self.pk = 1  # singleton
        super().save(*args, **kwargs)
        cache.delete(SITE_SETTINGS_CACHE_KEY)

    def delete(self, *args, **kwargs):
        pass  # never delete the singleton

    @classmethod
    def load(cls):
        obj = cache.get(SITE_SETTINGS_CACHE_KEY)
        if obj is None:
            obj, _ = cls.objects.get_or_create(pk=1)
            cache.set(SITE_SETTINGS_CACHE_KEY, obj, 300)
        return obj


class Trustee(models.Model):
    name = models.CharField('নাম', max_length=150)
    role = models.CharField('পদ', max_length=150, help_text='যেমন: Chairperson / Managing Trustee')
    bio = models.TextField('সংক্ষিপ্ত পরিচিতি', blank=True)
    photo = models.ImageField('ছবি', upload_to='trustees/', blank=True, null=True,
                              validators=[validate_image_upload])
    order = models.PositiveSmallIntegerField('ক্রম', default=0)
    is_active = models.BooleanField('সাইটে দেখাবে', default=True)

    class Meta:
        ordering = ['order', 'id']
        verbose_name = 'ট্রাস্টি'
        verbose_name_plural = 'ট্রাস্টি বৃন্দ'

    def __str__(self):
        return f"{self.name} ({self.role})"


class SMSLog(models.Model):
    """Every SMS the site tried to send — so you can see what went out,
    what failed, and roughly how much the SMS provider will bill."""
    to = models.CharField('নম্বর', max_length=20)
    message = models.TextField('মেসেজ')
    purpose = models.CharField('উদ্দেশ্য', max_length=50, blank=True)
    backend = models.CharField(max_length=30)
    success = models.BooleanField('সফল', default=False)
    response = models.TextField('প্রোভাইডারের উত্তর', blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'SMS লগ'
        verbose_name_plural = 'SMS লগ'

    def __str__(self):
        return f"{self.to} — {'✓' if self.success else '✗'} {self.created_at:%d %b %Y %H:%M}"
