"""
Default email backend until a real SMTP server is configured (EMAIL_HOST):
writes each email's recipients, subject and text to the log — links such as
email-verification or password-reset can be copied from there while
testing — but leaves out attachments, so PDF receipts don't flood the log.
"""
import logging

from django.core.mail.backends.base import BaseEmailBackend

logger = logging.getLogger('email')


class LogOnlyEmailBackend(BaseEmailBackend):
    def send_messages(self, email_messages):
        for message in email_messages:
            logger.info(
                "[EMAIL not sent — set EMAIL_HOST to send] to=%s subject=%s attachments=%d\n%s",
                ', '.join(message.recipients()), message.subject, len(message.attachments),
                (message.body or '')[:2000],
            )
        return len(email_messages)
