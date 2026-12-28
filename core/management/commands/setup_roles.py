"""
Creates (or updates) staff permission groups, so not every helper has to be
a superuser. Safe to run any number of times:

    python manage.py setup_roles

Then in admin → Users, give a staff member one or more of these groups
(and tick "Staff status").
"""
from django.contrib.auth.models import Group, Permission
from django.core.management.base import BaseCommand

ROLES = {
    'দান যাচাইকারী (Donation verifier)': [
        'donations.view_donation', 'donations.change_donation',
        'donations.view_recurringreminder', 'donations.change_recurringreminder',
        'campaigns.view_campaign', 'accounts.view_donorprofile', 'core.view_smslog',
    ],
    'কন্টেন্ট এডিটর (Content editor)': [
        'campaigns.view_campaign', 'campaigns.add_campaign', 'campaigns.change_campaign',
        'campaigns.view_campaignupdate', 'campaigns.add_campaignupdate', 'campaigns.change_campaignupdate',
        'campaigns.delete_campaignupdate',
        'campaigns.view_category', 'campaigns.add_category', 'campaigns.change_category',
        'campaigns.view_comment', 'campaigns.change_comment',
        'blog.view_blogpost', 'blog.add_blogpost', 'blog.change_blogpost', 'blog.delete_blogpost',
        'blog.view_blogcategory', 'blog.add_blogcategory', 'blog.change_blogcategory',
        'blog.view_blogtag', 'blog.add_blogtag', 'blog.change_blogtag',
        'blog.view_comment', 'blog.change_comment',
    ],
    'হিসাবরক্ষক (Accounts / expenses)': [
        'campaigns.view_campaign', 'campaigns.view_expense', 'campaigns.add_expense', 'campaigns.change_expense',
        'donations.view_donation',
    ],
    'ভলান্টিয়ার ম্যানেজার (Volunteer manager)': [
        'campaigns.view_volunteer', 'campaigns.change_volunteer', 'campaigns.view_volunteer_nid',
    ],
}


class Command(BaseCommand):
    help = 'Create/update staff permission groups.'

    def handle(self, *args, **options):
        for name, perm_codes in ROLES.items():
            group, created = Group.objects.get_or_create(name=name)
            perms = []
            for code in perm_codes:
                app_label, codename = code.split('.')
                try:
                    perms.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
                except Permission.DoesNotExist:
                    self.stderr.write(f'  missing permission {code} (run migrate first?)')
            group.permissions.set(perms)
            self.stdout.write(f"{'created' if created else 'updated'}: {name} ({len(perms)} permissions)")
        self.stdout.write(self.style.SUCCESS('Done.'))
