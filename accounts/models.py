
from django.contrib.auth.models import AbstractUser
from django.core.exceptions import ObjectDoesNotExist
from django.db import models


class User(AbstractUser):
    """Church system user. The role decides what each person may see and do."""

    class Role(models.TextChoices):
        MEMBER = 'member', 'Member'
        CLERK = 'clerk', 'Clerk'
        TREASURER = 'treasurer', 'Treasurer'
        PASTOR = 'pastor', 'Pastor / Elder'
        ADMIN = 'admin', 'Administrator'

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.MEMBER)
    # Set when the Administrator issues a temporary password: the person must choose their own at next sign-in
    must_change_password = models.BooleanField(default=False)

    def __str__(self):
        return f'{self.get_full_name() or self.username} ({self.get_role_display()})'

    @property
    def is_church_admin(self):
        """Administrators (and Django superusers) can open every dashboard."""
        return self.is_superuser or self.role == self.Role.ADMIN

    @property
    def dashboard_url_name(self):
        """URL name of the dashboard this user lands on after signing in."""
        if self.is_church_admin:
            return 'dashboard_admin'
        return f'dashboard_{self.role}'

    @property
    def linked_member(self):
        """The member record linked to this login, or None if the Clerk has not linked one."""
        try:
            return self.member_profile
        except ObjectDoesNotExist:
            return None


class ChurchProfile(models.Model):
    """The church's public details, editable by the Administrator. There is only ever one row.

    Until the Administrator saves this once, the values in churchms/church_details.py are used.
    """

    name = models.CharField(max_length=120)
    address = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=40, blank=True)
    email = models.EmailField(blank=True)
    service_times = models.TextField(blank=True, help_text='One per line, like:  Divine Service | Saturday, 11:00 AM')
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name
