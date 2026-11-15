from django.contrib.auth.models import AbstractUser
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
