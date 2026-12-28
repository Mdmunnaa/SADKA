import uuid
from datetime import timedelta

from django.conf import settings
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import Q
from django.utils import timezone

from campaigns.models import Campaign


class Donation(models.Model):
    PAYMENT_METHOD_CHOICES = [
        ('bkash', 'বিকাশ'),
        ('nagad', 'নগদ'),
        ('rocket', 'রকেট'),
        ('online', 'অনলাইন পেমেন্ট'),
        ('bank', 'ব্যাংক'),
        ('cash', 'নগদ অর্থ'),
    ]
    # Methods a donor can pick themselves in the donate modal.
    DONOR_PAYMENT_METHODS = ('bkash', 'nagad', 'rocket')

    STATUS_PENDING = 'pending'
    STATUS_VERIFIED = 'verified'
    STATUS_REJECTED = 'rejected'
    STATUS_FAILED = 'failed'
    STATUS_CANCELLED = 'cancelled'
    STATUS_CHOICES = [
        (STATUS_PENDING, 'যাচাই বাকি'),
        (STATUS_VERIFIED, 'যাচাইকৃত'),
        (STATUS_REJECTED, 'বাতিল (ভুয়া/মেলেনি)'),
        (STATUS_FAILED, 'পেমেন্ট ব্যর্থ'),
        (STATUS_CANCELLED, 'দাতা বাতিল করেছেন'),
    ]

    # PROTECT: a campaign with donations can't be deleted by accident —
    # financial records must never disappear. Pause/complete it instead.
    campaign = models.ForeignKey(Campaign, on_delete=models.PROTECT, related_name='donations')
    transaction_id = models.UUIDField(default=uuid.uuid4, editable=False, unique=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='donations', verbose_name='দাতার অ্যাকাউন্ট',
        help_text='লগইন অবস্থায় দান করলে বা ইমেইল যাচাইয়ের পর স্বয়ংক্রিয়ভাবে যুক্ত হয়',
    )
    donor_name = models.CharField(max_length=200, blank=True, default='')
    donor_phone = models.CharField(max_length=20, blank=True)
    donor_email = models.EmailField(blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(1)])
    payment_method = models.CharField(max_length=20, choices=PAYMENT_METHOD_CHOICES, default='bkash')
    payment_reference = models.CharField(max_length=100, blank=True, help_text="Transaction/Reference নম্বর")
    is_anonymous = models.BooleanField(default=False)

    # `status` is the single source of truth. `is_verified` mirrors
    # status == 'verified' (kept because many queries/templates filter on it)
    # and is maintained automatically in save().
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default=STATUS_PENDING,
                              verbose_name='অবস্থা')
    is_verified = models.BooleanField(default=False, editable=False)
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
        related_name='verified_donations', editable=False, verbose_name='যাচাই করেছেন',
    )
    verified_at = models.DateTimeField(null=True, blank=True, editable=False, verbose_name='যাচাইয়ের সময়')

    gateway = models.CharField(max_length=20, blank=True, default='manual', editable=False)
    # The gateway's own unique id for the successful payment — unique, so one
    # real payment can never be replayed to verify a second donation.
    gateway_val_id = models.CharField(max_length=100, null=True, blank=True, unique=True, editable=False)
    notified_at = models.DateTimeField(null=True, blank=True, editable=False)

    message = models.TextField(blank=True, max_length=500)
    admin_note = models.TextField(blank=True, verbose_name='Admin নোট')
    created_at = models.DateTimeField(auto_now_add=True)

    @classmethod
    def from_db(cls, db, field_names, values):
        instance = super().from_db(db, field_names, values)
        instance._loaded = {
            'status': instance.__dict__.get('status'),
            'is_verified': instance.__dict__.get('is_verified'),
            'campaign_id': instance.__dict__.get('campaign_id'),
        }
        return instance

    @property
    def original_campaign_id(self):
        return getattr(self, '_loaded', {}).get('campaign_id')

    @property
    def was_verified(self):
        return bool(getattr(self, '_loaded', {}).get('is_verified'))

    def _sync_status_flags(self):
        loaded = getattr(self, '_loaded', None)
        if loaded and self.status == loaded['status'] and self.is_verified != loaded['is_verified']:
            # Old-style code toggled is_verified directly — follow it.
            self.status = self.STATUS_VERIFIED if self.is_verified else self.STATUS_PENDING
        elif not loaded and self.is_verified and self.status == self.STATUS_PENDING:
            self.status = self.STATUS_VERIFIED
        self.is_verified = self.status == self.STATUS_VERIFIED
        if self.is_verified and not self.verified_at:
            self.verified_at = timezone.now()

    def save(self, *args, **kwargs):
        self.donor_email = (self.donor_email or '').strip().lower()
        self.payment_reference = normalize_reference(self.payment_reference)
        self._sync_status_flags()
        update_fields = kwargs.get('update_fields')
        if update_fields is not None and ('status' in update_fields or 'is_verified' in update_fields):
            kwargs['update_fields'] = set(update_fields) | {'status', 'is_verified', 'verified_at'}
        super().save(*args, **kwargs)
        # Refresh the snapshot so a second save() in the same request
        # compares against what's now in the database.
        self._loaded = {'status': self.status, 'is_verified': self.is_verified, 'campaign_id': self.campaign_id}

    @property
    def display_name(self):
        if self.is_anonymous:
            return "একজন শুভাকাঙ্ক্ষী"
        return self.donor_name or "অজ্ঞাত দাতা"

    @property
    def duplicate_reference_qs(self):
        """Other donations that used the same TrxID with the same method."""
        if not self.payment_reference:
            return Donation.objects.none()
        return Donation.objects.filter(
            payment_method=self.payment_method,
            payment_reference=self.payment_reference,
        ).exclude(pk=self.pk)

    def __str__(self):
        return f"{self.display_name} - ৳{self.amount} ({self.campaign.title})"

    class Meta:
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['campaign', 'is_verified'], name='donation_campaign_verified'),
            models.Index(fields=['donor_email'], name='donation_email'),
            models.Index(fields=['created_at'], name='donation_created'),
            models.Index(fields=['status'], name='donation_status'),
        ]
        constraints = [
            # One bKash/Nagad/Rocket TrxID can only ever back ONE verified donation.
            models.UniqueConstraint(
                fields=['payment_method', 'payment_reference'],
                condition=Q(is_verified=True) & ~Q(payment_reference=''),
                name='uniq_verified_payment_reference',
            ),
        ]


def normalize_reference(value):
    """'  8n7hd 9xyz ' -> '8N7HD9XYZ' so the same TrxID typed two different
    ways is still recognised as the same."""
    return ''.join((value or '').split()).upper()


class RecurringReminder(models.Model):
    FREQUENCY_CHOICES = [
        ('monthly', 'মাসিক'),
        ('weekly', 'সাপ্তাহিক'),
    ]
    FREQUENCY_DAYS = {'monthly': 30, 'weekly': 7}

    campaign = models.ForeignKey(Campaign, on_delete=models.SET_NULL, related_name='reminders', null=True, blank=True,
                                 help_text="খালি রাখলে general reminder (নির্দিষ্ট কোনো ক্যাম্পেইন না)")
    name = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=20, blank=True)
    email = models.EmailField(blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2, help_text="প্রতিবার কত টাকা দিতে চান")
    frequency = models.CharField(max_length=20, choices=FREQUENCY_CHOICES, default='monthly')
    is_active = models.BooleanField(default=True)
    last_reminded_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def is_due(self, now=None):
        now = now or timezone.now()
        since = self.last_reminded_at or self.created_at
        return self.is_active and since + timedelta(days=self.FREQUENCY_DAYS.get(self.frequency, 30)) <= now

    def __str__(self):
        target = self.campaign.title if self.campaign else "সাধারণ সদকা"
        return f"{self.name or self.phone or self.email} — ৳{self.amount}/{self.get_frequency_display()} ({target})"

    class Meta:
        ordering = ['-created_at']
        verbose_name = "রিকারিং রিমাইন্ডার"
        verbose_name_plural = "রিকারিং রিমাইন্ডার"
