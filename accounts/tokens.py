from django.contrib.auth.tokens import PasswordResetTokenGenerator


class EmailVerificationTokenGenerator(PasswordResetTokenGenerator):
    """Same proven mechanism Django uses for password-reset links, with its
    own salt. The link stops working once the email is verified or changed."""
    key_salt = 'accounts.tokens.EmailVerificationTokenGenerator'

    def _make_hash_value(self, user, timestamp):
        profile = getattr(user, 'donor_profile', None)
        verified = profile.email_verified if profile else False
        return f"{user.pk}{user.email}{verified}{timestamp}"


email_verification_token = EmailVerificationTokenGenerator()
