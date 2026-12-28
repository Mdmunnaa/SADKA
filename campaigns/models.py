import io
import os
import re
import unicodedata

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import InMemoryUploadedFile
from django.db import IntegrityError, models, transaction
from django.db.models import Case, CharField, Count, Q, Sum, Value, When
from django.db.models.functions import Cast, Concat
from django.utils import timezone
from PIL import Image, ImageOps


def unicode_safe_slugify(value):
    """
    Django's own slugify(..., allow_unicode=True) is broken for Bengali (and
    other Indic scripts): it removes any character not matched by Python's
    regex `\\w`, and combining vowel signs (matras) like ে/ি/ৈ/ো are Unicode
    category 'Mn'/'Mc', which `\\w` does NOT match. That silently strips
    every vowel sign, e.g.:

        slugify("রহিমের চিকিৎসা সহায়তা", allow_unicode=True)
        -> "রহমর-চকৎস-সহযত"     (WRONG — vowels gone, unreadable)

    This version keeps letters, digits, and combining marks:

        unicode_safe_slugify("রহিমের চিকিৎসা সহায়তা")
        -> "রহিমের-চিকিৎসা-সহায়তা"   (correct)

    NOTE: the admin's `prepopulated_fields` JavaScript has the same bug, so
    campaign/blog admins deliberately do NOT use it — the slug is generated
    here in save() when left blank.
    """
    value = unicodedata.normalize('NFKC', str(value))
    kept = []
    for ch in value:
        cat = unicodedata.category(ch)
        if cat[0] in ('L', 'N') or cat in ('Mn', 'Mc') or ch in ' -_':
            kept.append(ch)
    value = ''.join(kept).strip().lower()
    value = re.sub(r'[-\s]+', '-', value)
    return value.strip('-_')


# ══ Image uploads ══

ALLOWED_IMAGE_EXTENSIONS = ('jpg', 'jpeg', 'png', 'webp')


def validate_image_upload(file):
    """Rejects non-image extensions and files over MAX_IMAGE_UPLOAD_MB.
    (Django's ImageField form field already checks the content is a real
    image.) Files that are already stored are left alone, so a missing old
    file can never block editing a campaign."""
    if getattr(file, '_committed', False):
        return
    ext = os.path.splitext(file.name or '')[1].lower().lstrip('.')
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValidationError('শুধু JPG, PNG বা WEBP ছবি আপলোড করা যাবে।')
    max_mb = getattr(settings, 'MAX_IMAGE_UPLOAD_MB', 5)
    size = getattr(file, 'size', 0) or 0
    if size > max_mb * 1024 * 1024:
        raise ValidationError(f'ছবির সাইজ সর্বোচ্চ {max_mb} MB হতে পারবে।')


def resize_image(image_field, max_width=1200, max_height=1200, quality=80):
    """
    Resize and compress an uploaded image to keep file sizes small.
    Photos become JPEG; images with transparency (logos etc.) stay PNG.
    Returns a new InMemoryUploadedFile ready to assign back to the field,
    or the original field if it can't be processed.
    """
    if not image_field:
        return image_field

    try:
        image_field.seek(0)
        img = Image.open(image_field)
        img.load()
        img = ImageOps.exif_transpose(img)  # phone photos: apply rotation tag
    except Exception:
        return image_field

    has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)

    if img.width > max_width or img.height > max_height:
        img.thumbnail((max_width, max_height), Image.LANCZOS)

    buffer = io.BytesIO()
    base_name = os.path.splitext(os.path.basename(image_field.name))[0]
    if has_alpha:
        img = img.convert('RGBA')
        img.save(buffer, format='PNG', optimize=True)
        new_name, content_type = f"{base_name}.png", 'image/png'
    else:
        img = img.convert('RGB')
        img.save(buffer, format='JPEG', quality=quality, optimize=True)
        new_name, content_type = f"{base_name}.jpg", 'image/jpeg'
    size = buffer.tell()
    buffer.seek(0)

    return InMemoryUploadedFile(buffer, None, new_name, content_type, size, None)


def _process_new_image(field_file, **kwargs):
    """Resize a freshly uploaded image (not one already stored)."""
    if field_file and not getattr(field_file, '_committed', True):
        return resize_image(field_file, **kwargs)
    return field_file


def unique_slug_for(model, base_slug, fallback):
    base_slug = (base_slug or fallback)[:240]
    slug = base_slug
    counter = 1
    while model.objects.filter(slug=slug).exists():
        slug = f"{base_slug}-{counter}"
        counter += 1
    return slug


def donor_identity(prefix=''):
    """A DB expression giving one value per *person* (best effort): the
    account if logged in, else phone, else email, else the donation itself.
    Used to count real donors instead of number of donations."""
    p = prefix
    return Case(
        When(**{f'{p}user__isnull': False}, then=Concat(Value('u:'), Cast(f'{p}user_id', CharField()))),
        When(~Q(**{f'{p}donor_phone': ''}), then=Concat(Value('p:'), f'{p}donor_phone')),
        When(~Q(**{f'{p}donor_email': ''}), then=Concat(Value('e:'), f'{p}donor_email')),
        default=Concat(Value('d:'), Cast(f'{p}id', CharField())),
        output_field=CharField(),
    )


class Category(models.Model):
    name = models.CharField(max_length=100)
    icon = models.CharField(max_length=50, default='heart')  # Bootstrap icon name

    def __str__(self):
        return self.name

    class Meta:
        verbose_name_plural = "Categories"


class CampaignQuerySet(models.QuerySet):
    def with_donor_counts(self):
        """Annotates `n_donors` so listing pages don't run one COUNT query
        per campaign card."""
        return self.annotate(
            n_donors=Count(
                donor_identity('donations__'),
                filter=Q(donations__is_verified=True),
                distinct=True,
            )
        )

    def accepting_donations(self):
        today = timezone.localdate()
        return self.filter(status__in=Campaign.DONATABLE_STATUSES).filter(
            Q(deadline__isnull=True) | Q(deadline__gte=today)
        )


class Campaign(models.Model):
    STATUS_CHOICES = [
        ('active', 'চলমান'),
        ('completed', 'সম্পন্ন'),
        ('urgent', 'জরুরি'),
        ('paused', 'বিরতি'),
    ]
    DONATABLE_STATUSES = ('active', 'urgent')

    title = models.CharField(max_length=255)
    slug = models.SlugField(unique=True, blank=True, max_length=255, allow_unicode=True,
                            help_text='খালি রাখলে শিরোনাম থেকে স্বয়ংক্রিয়ভাবে (বাংলা-সহ) তৈরি হবে')
    category = models.ForeignKey(Category, on_delete=models.SET_NULL, null=True, blank=True)
    description = models.TextField()
    short_description = models.CharField(max_length=300, blank=True)
    image = models.ImageField(upload_to='campaigns/', blank=True, null=True, validators=[validate_image_upload])
    target_amount = models.DecimalField(max_digits=12, decimal_places=2)
    raised_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0,
                                        help_text='যাচাইকৃত দানের যোগফল — স্বয়ংক্রিয়ভাবে হিসাব হয়')
    bkash_number = models.CharField(max_length=20, blank=True, help_text="বিকাশ নম্বর")
    nagad_number = models.CharField(max_length=20, blank=True, help_text="নগদ নম্বর")
    rocket_number = models.CharField(max_length=20, blank=True, help_text="রকেট নম্বর")
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='active', db_index=True)
    is_featured = models.BooleanField(default=False)
    location = models.CharField(max_length=200, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    deadline = models.DateField(null=True, blank=True)

    # Auto-translated English fields (filled via admin action, can be edited by hand)
    title_en = models.CharField(max_length=255, blank=True, help_text="স্বয়ংক্রিয় অনুবাদ — admin-এ 'Translate to English' action ব্যবহার করুন")
    description_en = models.TextField(blank=True, help_text="স্বয়ংক্রিয় অনুবাদ")
    short_description_en = models.CharField(max_length=350, blank=True, help_text="স্বয়ংক্রিয় অনুবাদ")

    objects = CampaignQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug_for(Campaign, unicode_safe_slugify(self.title), 'campaign')
        self.image = _process_new_image(self.image, max_width=1200, max_height=1200, quality=80)
        super().save(*args, **kwargs)
        from django.core.cache import cache
        cache.delete_many(['ctx:general-fund', 'home:stats'])

    @property
    def progress_percent(self):
        if self.target_amount and self.target_amount > 0:
            percent = (self.raised_amount / self.target_amount) * 100
            return min(int(percent), 100)
        return 0

    @property
    def donor_count(self):
        """Number of distinct verified donors (not number of donations)."""
        if hasattr(self, 'n_donors'):
            return self.n_donors
        return self.donations.filter(is_verified=True).aggregate(
            n=Count(donor_identity(), distinct=True)
        )['n'] or 0

    @property
    def remaining_amount(self):
        return max(self.target_amount - self.raised_amount, 0)

    @property
    def days_remaining(self):
        """Days left until deadline (in Bangladesh time), or None if no deadline."""
        if not self.deadline:
            return None
        return (self.deadline - timezone.localdate()).days

    @property
    def is_deadline_passed(self):
        days = self.days_remaining
        return days is not None and days < 0

    @property
    def is_accepting_donations(self):
        return self.status in self.DONATABLE_STATUSES and not self.is_deadline_passed

    @property
    def total_spent(self):
        return self.expenses.filter(is_public=True).aggregate(t=Sum('amount'))['t'] or 0

    @property
    def balance(self):
        return self.raised_amount - self.total_spent

    def display_title(self, language='bn'):
        """English translation if available and language is 'en', otherwise the original Bangla."""
        if language == 'en' and self.title_en:
            return self.title_en
        return self.title

    def display_description(self, language='bn'):
        if language == 'en' and self.description_en:
            return self.description_en
        return self.description

    def display_short_description(self, language='bn'):
        if language == 'en' and self.short_description_en:
            return self.short_description_en
        if language == 'en' and self.description_en:
            return self.description_en
        return self.short_description or self.description

    def auto_translate_to_english(self):
        """Translates title/description/short_description to English using Google Translate
        (via deep-translator) and saves them into the _en fields. Returns False (and logs)
        if the translation service is unavailable — it's triggered manually from the admin."""
        import logging
        try:
            from deep_translator import GoogleTranslator
            translator = GoogleTranslator(source='bn', target='en')

            if self.title:
                self.title_en = translator.translate(self.title)[:255]
            if self.description:
                # Google Translate has a ~5000 char limit per request
                self.description_en = translator.translate(self.description[:4500])
            if self.short_description:
                self.short_description_en = translator.translate(self.short_description)[:350]

            Campaign.objects.filter(pk=self.pk).update(
                title_en=self.title_en,
                description_en=self.description_en,
                short_description_en=self.short_description_en,
            )
            return True
        except Exception:
            logging.getLogger(__name__).exception('Campaign %s translation failed', self.pk)
            return False

    def __str__(self):
        return self.title

    class Meta:
        ordering = ['-is_featured', '-created_at']


class CampaignUpdate(models.Model):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name='updates')
    title = models.CharField(max_length=255)
    content = models.TextField()
    image = models.ImageField(upload_to='updates/', blank=True, null=True, validators=[validate_image_upload])
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.image = _process_new_image(self.image, max_width=1200, max_height=1200, quality=80)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.campaign.title} - {self.title}"

    class Meta:
        ordering = ['-created_at']


class Expense(models.Model):
    """Money spent from a campaign — shown publicly on the campaign page
    ("খরচের হিসাব") and on the transparency page, with the receipt photo."""
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name='expenses',
                                 verbose_name='ক্যাম্পেইন')
    title = models.CharField(max_length=255, verbose_name='খরচের খাত',
                             help_text='যেমন: ওষুধ কেনা, হাসপাতালের বিল, ত্রাণ সামগ্রী')
    amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='পরিমাণ (৳)')
    spent_on = models.DateField(default=timezone.localdate, verbose_name='খরচের তারিখ')
    receipt_image = models.ImageField(upload_to='expenses/', blank=True, null=True,
                                      validators=[validate_image_upload],
                                      verbose_name='রশিদ/ভাউচারের ছবি')
    note = models.TextField(blank=True, verbose_name='বিবরণ')
    is_public = models.BooleanField(default=True, verbose_name='সাইটে দেখাবে',
                                    help_text='আনচেক করলে শুধু admin দেখবে (যেমন: ব্যক্তিগত তথ্যসহ রশিদ)')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True,
                                   blank=True, editable=False, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        self.receipt_image = _process_new_image(self.receipt_image, max_width=1600, max_height=1600, quality=82)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.campaign.title} — {self.title} (৳{self.amount})"

    class Meta:
        ordering = ['-spent_on', '-created_at']
        verbose_name = 'খরচ'
        verbose_name_plural = 'খরচের হিসাব'


class Comment(models.Model):
    campaign = models.ForeignKey(Campaign, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(
        'auth.User', on_delete=models.CASCADE, null=True, blank=True,
        related_name='campaign_comments',
        help_text='যেই যাচাইকৃত দাতা অ্যাকাউন্ট থেকে মন্তব্যটি করা হয়েছে',
    )
    name = models.CharField(max_length=100, default='অজ্ঞাত')
    message = models.TextField(max_length=1000)
    is_approved = models.BooleanField(default=True, help_text="অনুপযুক্ত মন্তব্য হলে আনচেক করুন")
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.name}: {self.message[:40]}"

    class Meta:
        ordering = ['-created_at']
        verbose_name = "মন্তব্য"
        verbose_name_plural = "মন্তব্যসমূহ"


NID_RE = re.compile(r'^(\d{10}|\d{13}|\d{17})$')


def validate_nid(value):
    if not NID_RE.match(value or ''):
        raise ValidationError('NID নম্বর ১০, ১৩ বা ১৭ ডিজিটের হতে হবে।')


class Volunteer(models.Model):
    STATUS_CHOICES = [
        ('pending', 'বিচারাধীন'),
        ('approved', 'অনুমোদিত'),
        ('rejected', 'প্রত্যাখ্যাত'),
    ]

    # Linked to the same login system donors use (accounts app) — a person
    # applies while logged into their own account, so they can later log
    # back in to check status and download their ID card.
    user = models.OneToOneField(
        'auth.User', on_delete=models.CASCADE, null=True, blank=True,
        related_name='volunteer_profile', verbose_name='অ্যাকাউন্ট',
    )

    # Auto-assigned only once a volunteer is approved (see save()) — this is
    # the number printed on the ID card and looked up on the public verify page.
    volunteer_id = models.CharField(
        max_length=30, unique=True, blank=True, null=True,
        verbose_name='ভলান্টিয়ার আইডি',
    )
    photo = models.ImageField(
        upload_to='volunteers/', blank=True, null=True, validators=[validate_image_upload],
        verbose_name='ছবি (ID card ও verify পেজে দেখাবে)',
    )

    name = models.CharField(max_length=200, verbose_name='পুরো নাম')
    phone = models.CharField(max_length=20, verbose_name='মোবাইল নম্বর')
    email = models.EmailField(blank=True, verbose_name='ইমেইল (ঐচ্ছিক)')
    profession = models.CharField(max_length=200, verbose_name='পেশা')
    address = models.TextField(verbose_name='বর্তমান ঠিকানা')
    nid = models.CharField(max_length=30, verbose_name='NID / জাতীয় পরিচয়পত্র নম্বর', validators=[validate_nid])
    why_volunteer = models.TextField(
        blank=True,
        verbose_name='কেন ভলান্টিয়ার হতে চান?',
        help_text='সংক্ষেপে লিখুন (ঐচ্ছিক)'
    )
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='pending')
    created_at = models.DateTimeField(auto_now_add=True)
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name='অনুমোদনের তারিখ')
    note = models.TextField(blank=True, verbose_name='Admin নোট')

    @property
    def masked_nid(self):
        nid = self.nid or ''
        return ('•' * max(len(nid) - 4, 0)) + nid[-4:]

    def save(self, *args, **kwargs):
        self.photo = _process_new_image(self.photo, max_width=600, max_height=600, quality=85)

        # Auto-assign a permanent volunteer_id the first time status becomes
        # 'approved'. Once assigned it's never regenerated, so an ID card or
        # verify-page link never silently points to the wrong person.
        if self.status == 'approved' and not self.volunteer_id:
            if not self.approved_at:
                self.approved_at = timezone.now()
            # Two admins approving at the same moment could pick the same
            # next number — retry with the following number if so.
            for _ in range(5):
                self.volunteer_id = self._generate_volunteer_id()
                try:
                    with transaction.atomic():
                        super().save(*args, **kwargs)
                    return
                except IntegrityError:
                    if not Volunteer.objects.filter(volunteer_id=self.volunteer_id).exclude(pk=self.pk).exists():
                        raise
                    kwargs.pop('force_insert', None)
            raise IntegrityError('Could not allocate a unique volunteer ID')

        super().save(*args, **kwargs)

    @staticmethod
    def _generate_volunteer_id():
        year = timezone.localdate().year
        prefix = f"SHY-V-{year}-"
        last = Volunteer.objects.filter(
            volunteer_id__startswith=prefix
        ).order_by('-volunteer_id').first()
        next_num = 1
        if last and last.volunteer_id:
            try:
                next_num = int(last.volunteer_id.rsplit('-', 1)[-1]) + 1
            except ValueError:
                next_num = 1
        return f"{prefix}{next_num:04d}"

    @property
    def is_active_volunteer(self):
        return self.status == 'approved'

    def __str__(self):
        return f"{self.name} ({self.phone}) — {self.get_status_display()}"

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'ভলান্টিয়ার'
        verbose_name_plural = 'ভলান্টিয়ারসমূহ'
        permissions = [
            ('view_volunteer_nid', 'ভলান্টিয়ারের পূর্ণ NID দেখতে পারবে'),
        ]
