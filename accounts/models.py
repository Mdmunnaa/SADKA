from django.contrib.auth.models import User
from django.db import models
from django.db.models import Sum


class DonorProfile(models.Model):
    """Extra info linked to Django's built-in User model."""
    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name='donor_profile')
    phone = models.CharField(max_length=20, blank=True)
    address = models.TextField(blank=True)
    avatar_url = models.URLField(blank=True)
    # Only after the person clicks the link we email them do we know the
    # address is really theirs — and only then are donations made as a guest
    # with that email attached to this account (see donations.services).
    email_verified = models.BooleanField('ইমেইল যাচাইকৃত', default=False)
    email_verified_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    @property
    def display_name(self):
        return self.user.get_full_name() or self.user.username

    @property
    def total_donated(self):
        return self.user.donations.filter(is_verified=True).aggregate(t=Sum('amount'))['t'] or 0

    @property
    def donation_count(self):
        return self.user.donations.filter(is_verified=True).count()

    def __str__(self):
        return f"{self.display_name} ({self.user.email})"

    class Meta:
        verbose_name = 'ডোনার প্রোফাইল'
        verbose_name_plural = 'ডোনার প্রোফাইলসমূহ'
