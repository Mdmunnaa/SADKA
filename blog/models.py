import html as html_lib
import re

from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone
from django_ckeditor_5.fields import CKEditor5Field

from campaigns.models import Campaign, _process_new_image, unicode_safe_slugify, unique_slug_for, validate_image_upload

from .sanitize import clean_html

# Statuses that become public once published_at has passed.
PUBLIC_STATUSES = ('published', 'scheduled')


class BlogCategory(models.Model):
    name = models.CharField(max_length=100, verbose_name='নাম')
    slug = models.SlugField(unique=True, blank=True, max_length=150, allow_unicode=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug_for(BlogCategory, unicode_safe_slugify(self.name), 'category')
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "ব্লগ ক্যাটাগরি"
        verbose_name_plural = "ব্লগ ক্যাটাগরিসমূহ"
        ordering = ['name']


class BlogTag(models.Model):
    name = models.CharField(max_length=50, unique=True, verbose_name='নাম')
    slug = models.SlugField(unique=True, blank=True, max_length=80, allow_unicode=True)

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug_for(BlogTag, unicode_safe_slugify(self.name), 'tag')
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name

    class Meta:
        verbose_name = "ট্যাগ"
        verbose_name_plural = "ট্যাগসমূহ"
        ordering = ['name']


class PublishedPostManager(models.Manager):
    """Returns only posts that should currently be visible to the public
    (status is 'published' AND published_at is not in the future)."""
    def get_queryset(self):
        return super().get_queryset().filter(
            status__in=PUBLIC_STATUSES,
            published_at__isnull=False,
            published_at__lte=timezone.now(),
        )


class BlogPost(models.Model):
    STATUS_CHOICES = [
        ('draft', 'খসড়া'),
        ('published', 'প্রকাশিত'),
        ('scheduled', 'নির্ধারিত সময়ে প্রকাশ হবে (নিচে প্রকাশের সময় দিন)'),
    ]

    # ── Content ──
    title = models.CharField(max_length=255, verbose_name='শিরোনাম (বাংলা)')
    title_en = models.CharField(max_length=255, blank=True, verbose_name='Title (English)',
                                 help_text='ঐচ্ছিক — English ভার্সনে দেখাতে চাইলে দিন, অথবা নিচের "Translate to English" action ব্যবহার করুন')
    slug = models.SlugField(unique=True, blank=True, max_length=255, allow_unicode=True)

    excerpt = models.CharField(max_length=300, verbose_name='সংক্ষিপ্ত বিবরণ',
                                help_text='লিস্টিং পেজ ও সার্চ ইঞ্জিনে (SEO) এই লেখাটি দেখাবে')
    excerpt_en = models.CharField(max_length=300, blank=True, verbose_name='Excerpt (English)',
                                   help_text='স্বয়ংক্রিয় অনুবাদ — admin action দিয়ে ভরা যায়')
    content = CKEditor5Field('বিস্তারিত লেখা', config_name='extends')
    content_en = CKEditor5Field('বিস্তারিত লেখা (English)', config_name='extends', blank=True,
                                 help_text='স্বয়ংক্রিয় অনুবাদ — admin action দিয়ে ভরা যায়, পরে ঠিক করে নেওয়া যায়')

    featured_image = models.ImageField(upload_to='blog/', blank=True, null=True, verbose_name='কভার ছবি',
                                       validators=[validate_image_upload])

    # ── Organization ──
    category = models.ForeignKey(BlogCategory, on_delete=models.SET_NULL, null=True, blank=True,
                                  related_name='posts', verbose_name='ক্যাটাগরি')
    tags = models.ManyToManyField(BlogTag, blank=True, related_name='posts', verbose_name='ট্যাগসমূহ')
    author_name = models.CharField(max_length=100, default='সহায়.bd টিম', verbose_name='লেখক')

    # ── Publishing ──
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='draft', verbose_name='অবস্থা')
    published_at = models.DateTimeField(
        null=True, blank=True, verbose_name='প্রকাশের সময়',
        help_text='ফাঁকা রাখলে, "প্রকাশিত" করে সেভ করার সময় এখনকার সময় বসে যাবে। ভবিষ্যতের কোনো সময় দিলে, সেই সময়ের আগে পোস্টটি সাইটে দেখাবে না।',
    )

    # ── Fundraising tie-in ──
    related_campaign = models.ForeignKey(
        Campaign, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='blog_posts', verbose_name='সম্পর্কিত ক্যাম্পেইন',
        help_text='এই পোস্টের Donate বাটনগুলো এই ক্যাম্পেইনের দিকে নির্দেশ করবে (না দিলে, সবচেয়ে জরুরি/ফিচার্ড ক্যাম্পেইন দেখাবে)',
    )

    # ── SEO overrides (optional) ──
    meta_title = models.CharField(max_length=255, blank=True, verbose_name='Meta Title',
                                   help_text='ফাঁকা রাখলে পোস্টের শিরোনামই ব্যবহার হবে')
    meta_description = models.CharField(max_length=300, blank=True, verbose_name='Meta Description',
                                         help_text='ফাঁকা রাখলে সংক্ষিপ্ত বিবরণ ব্যবহার হবে')

    views_count = models.PositiveIntegerField(default=0, editable=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    objects = models.Manager()
    published = PublishedPostManager()

    def clean(self):
        if self.status == 'scheduled' and not self.published_at:
            raise ValidationError({'published_at': 'নির্ধারিত পোস্টের জন্য প্রকাশের সময় দিতে হবে।'})

    def save(self, *args, **kwargs):
        if not self.slug:
            self.slug = unique_slug_for(BlogPost, unicode_safe_slugify(self.title), 'post')

        # Auto-stamp published_at the first time a post goes live, so editors
        # don't have to remember to set it manually.
        if self.status == 'published' and not self.published_at:
            self.published_at = timezone.now()

        # Strip anything dangerous from the rich-text HTML (see sanitize.py).
        self.content = clean_html(self.content)
        self.content_en = clean_html(self.content_en)

        self.featured_image = _process_new_image(self.featured_image, max_width=1200, max_height=800, quality=80)

        super().save(*args, **kwargs)

    @property
    def is_visible(self):
        """Whether this post should currently be shown to the public."""
        if self.status not in PUBLIC_STATUSES or not self.published_at:
            return False
        return self.published_at <= timezone.now()

    @property
    def reading_time(self):
        """Rough reading-time estimate (~200 words/minute), works fine for
        mixed Bengali/English content since it's just whitespace word count."""
        plain_text = re.sub(r'<[^>]+>', ' ', self.content or '')
        word_count = len(plain_text.split())
        return max(1, round(word_count / 200))

    def display_title(self, language='bn'):
        if language == 'en' and self.title_en:
            return self.title_en
        return self.title

    def display_excerpt(self, language='bn'):
        if language == 'en' and self.excerpt_en:
            return self.excerpt_en
        return self.excerpt

    def display_content(self, language='bn'):
        if language == 'en' and self.content_en:
            return self.content_en
        return self.content

    def get_meta_title(self, language='bn'):
        if language == 'en' and self.title_en:
            return self.title_en
        return self.meta_title or self.title

    def get_meta_description(self, language='bn'):
        if language == 'en' and self.excerpt_en:
            return self.excerpt_en
        return self.meta_description or self.excerpt

    def auto_translate_to_english(self):
        """Translates title/excerpt/content to English using Google Translate
        (via deep-translator) and saves them into the _en fields. Fails
        silently and returns False if the translation service is unavailable
        (e.g. no internet access), so this never breaks the site — it's meant
        to be triggered manually from the admin, same pattern as Campaign's
        auto_translate_to_english()."""
        try:
            from deep_translator import GoogleTranslator
            translator = GoogleTranslator(source='bn', target='en')

            if self.title:
                self.title_en = translator.translate(self.title)[:255]
            if self.excerpt:
                self.excerpt_en = translator.translate(self.excerpt)[:300]
            if self.content:
                self.content_en = self._translate_html_blocks(self.content, translator)

            self.content_en = clean_html(self.content_en)
            BlogPost.objects.filter(pk=self.pk).update(
                title_en=self.title_en, excerpt_en=self.excerpt_en, content_en=self.content_en)
            return True
        except Exception:
            import logging
            logging.getLogger(__name__).exception('Blog post %s translation failed', self.pk)
            return False

    @staticmethod
    def _translate_html_blocks(html, translator):
        """Translates the text inside each top-level block tag (h1-h4, p, li,
        blockquote) while preserving the surrounding tag structure, so basic
        rich-text formatting (headings, paragraphs, lists, quotes) survives
        translation instead of collapsing into one flat translated blob."""
        block_pattern = re.compile(r'<(h[1-4]|p|li|blockquote)([^>]*)>(.*?)</\1>', re.DOTALL)

        def _translate_one(match):
            tag, attrs, inner = match.group(1), match.group(2), match.group(3)
            plain_text = re.sub(r'<[^>]+>', ' ', inner).strip()
            if not plain_text:
                return match.group(0)
            try:
                translated = translator.translate(html_lib.unescape(plain_text)[:4500]) or ''
                # Translated text is plain text — escape it before putting it
                # back into HTML.
                return f"<{tag}{attrs}>{html_lib.escape(translated)}</{tag}>"
            except Exception:
                return match.group(0)

        return block_pattern.sub(_translate_one, html)

    def __str__(self):
        return self.title

    class Meta:
        ordering = ['-published_at', '-created_at']
        verbose_name = 'ব্লগ পোস্ট'
        verbose_name_plural = 'ব্লগ পোস্টসমূহ'


class Comment(models.Model):
    """A comment on a blog post. Only logged-in donor accounts can comment
    (enforced in the view, not here) — this keeps discussion tied to real
    accounts rather than anonymous drive-by comments."""

    post = models.ForeignKey(BlogPost, on_delete=models.CASCADE, related_name='comments')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blog_comments')
    content = models.TextField(max_length=1000, verbose_name='মন্তব্য')

    # Soft moderation: comments show immediately (so the conversation feels
    # alive without Munna having to approve every single one), but he can
    # untick this in admin to hide anything spammy/inappropriate after the fact.
    is_approved = models.BooleanField(
        default=True, verbose_name='দৃশ্যমান',
        help_text='আপত্তিকর বা স্প্যাম মন্তব্য লুকাতে আনচেক করুন',
    )
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def commenter_name(self):
        profile = getattr(self.user, 'donor_profile', None)
        if profile:
            return profile.display_name
        return self.user.get_full_name() or self.user.username

    def __str__(self):
        return f"{self.commenter_name} → {self.post.title[:30]}"

    class Meta:
        ordering = ['-created_at']
        verbose_name = 'মন্তব্য'
        verbose_name_plural = 'মন্তব্যসমূহ'
