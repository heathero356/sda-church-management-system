from django.conf import settings
from django.db import models
from django.utils import timezone

from members.models import Member


class Session(models.Model):
    """A service or meeting where attendance is taken."""

    class Kind(models.TextChoices):
        SERVICE = 'service', 'Sabbath Service'
        SCHOOL = 'school', 'Sabbath School'
        PRAYER = 'prayer', 'Prayer Meeting'
        BOARD = 'board', 'Church Board Meeting'
        OTHER = 'other', 'Other'

    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.SERVICE)
    title = models.CharField(max_length=100, blank=True)
    date = models.DateField(default=timezone.localdate)
    visitors = models.PositiveIntegerField(default=0)       # visitors are counted, not named
    notes = models.CharField(max_length=200, blank=True)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    # Once approved ("finalised") the register is locked and counts in reports
    finalised = models.BooleanField(default=False)
    finalised_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')
    finalised_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-date', '-id']

    def __str__(self):
        return f'{self.name} ({self.date})'

    @property
    def name(self):
        return self.title or self.get_kind_display()

    def eligible_members(self):
        """Members who could have attended: joined by that date and not transferred out or deceased."""
        return Member.objects.exclude(
            status__in=[Member.Status.TRANSFERRED, Member.Status.DECEASED]
        ).filter(joined_date__lte=self.date)


class AttendanceRecord(models.Model):
    """A member who was present. Absence is simply the lack of a record."""

    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name='records')
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='attendance')

    class Meta:
        constraints = [models.UniqueConstraint(fields=['session', 'member'], name='one_record_per_member_per_session')]

    def __str__(self):
        return f'{self.member.full_name} at {self.session}'
