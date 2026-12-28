"""
Send recurring-sadaqah reminders that are due (monthly: 30 days, weekly:
7 days after the previous reminder / signup). Run once a day:

    python manage.py send_recurring_reminders

e.g. cron:  0 10 * * *  cd /path/to/site && venv/bin/python manage.py send_recurring_reminders
or the host's "Scheduled tasks" panel (PythonAnywhere, cPanel cron jobs).
"""
from django.core.management.base import BaseCommand
from django.utils import timezone

from core.notify import send_reminder
from donations.models import RecurringReminder


class Command(BaseCommand):
    help = 'Send due recurring sadaqah reminders by SMS/email.'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true', help='Only list who would be reminded.')
        parser.add_argument('--limit', type=int, default=500, help='Max reminders per run (default 500).')

    def handle(self, *args, dry_run=False, limit=500, **options):
        now = timezone.now()
        due = [r for r in RecurringReminder.objects.filter(is_active=True).select_related('campaign')
               if r.is_due(now)][:limit]
        sent = 0
        for reminder in due:
            if dry_run:
                self.stdout.write(f'would remind: {reminder}')
                continue
            if send_reminder(reminder):
                sent += 1
            # Move the clock forward either way, so a permanently broken
            # number isn't retried (and billed) every single day.
            reminder.last_reminded_at = now
            reminder.save(update_fields=['last_reminded_at'])
        self.stdout.write(self.style.SUCCESS(
            f'{len(due)} due, {sent} sent' + (' (dry run)' if dry_run else '')))
