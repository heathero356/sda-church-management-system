from django.conf import settings
from django.db import models
from django.utils import timezone

from members.models import Department, Member


class Announcement(models.Model):
    """A message from the Pastor/Elder to the whole church or to one department."""

    title = models.CharField(max_length=120)
    body = models.TextField(max_length=3000)
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name='announcements',
                                   help_text='Leave empty to send to the whole church.')
    expires_on = models.DateField(null=True, blank=True,
                                  help_text='After this date the announcement is hidden. Leave empty to keep it.')

    is_pinned = models.BooleanField(default=False, help_text='Pinned announcements are shown first.')
    is_published = models.BooleanField(default=False)
    published_at = models.DateTimeField(null=True, blank=True)
    published_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-is_pinned', '-created_at']

    def __str__(self):
        return self.title

    @property
    def is_expired(self):
        return bool(self.expires_on and self.expires_on < timezone.localdate())

    @property
    def audience_label(self):
        return self.department.name if self.department else 'Whole church'


class Event(models.Model):
    """A church or department event that members can register for."""

    title = models.CharField(max_length=120)
    description = models.TextField(max_length=2000, blank=True)
    location = models.CharField(max_length=150, blank=True)
    starts_at = models.DateTimeField()
    department = models.ForeignKey(Department, null=True, blank=True, on_delete=models.PROTECT,
                                   related_name='events', help_text='Leave empty for a whole-church event.')
    needs_registration = models.BooleanField(default=True, help_text='Members register for the event on the site.')
    capacity = models.PositiveIntegerField(null=True, blank=True,
                                           help_text='Maximum number of people. Leave empty for no limit.')
    is_public = models.BooleanField(default=True, help_text='Show on the public homepage.')
    is_cancelled = models.BooleanField(default=False)

    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['starts_at']

    def __str__(self):
        return f'{self.title} ({self.starts_at:%Y-%m-%d})'

    @property
    def is_upcoming(self):
        return self.starts_at >= timezone.now()

    @property
    def registered_count(self):
        return self.registrations.count()

    @property
    def is_full(self):
        return self.capacity is not None and self.registered_count >= self.capacity

    @property
    def audience_label(self):
        return self.department.name if self.department else 'Whole church'

    def registration_problem(self):
        """Why nobody can register right now, or None if registration is open."""
        if self.is_cancelled:
            return 'This event has been cancelled.'
        if not self.needs_registration:
            return 'No registration is needed for this event.'
        if not self.is_upcoming:
            return 'This event has already taken place.'
        if self.is_full:
            return 'This event is full.'
        return None


class EventRegistration(models.Model):
    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name='registrations')
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='event_registrations')
    created_at = models.DateTimeField(auto_now_add=True)
    attended = models.BooleanField(default=False)
    checked_in_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['created_at']
        constraints = [models.UniqueConstraint(fields=['event', 'member'], name='one_registration_per_member')]

    def __str__(self):
        return f'{self.member.full_name} -> {self.event.title}'


class Notification(models.Model):
    """A record of one email or SMS the system tried to send to one member."""

    class Channel(models.TextChoices):
        EMAIL = 'email', 'Email'
        SMS = 'sms', 'SMS'

    class Status(models.TextChoices):
        SENT = 'sent', 'Sent'
        FAILED = 'failed', 'Failed'

    subject = models.CharField(max_length=200)
    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='notifications')
    channel = models.CharField(max_length=5, choices=Channel.choices)
    destination = models.CharField(max_length=100)
    status = models.CharField(max_length=6, choices=Status.choices)
    detail = models.CharField(max_length=200, blank=True)

    announcement = models.ForeignKey(Announcement, null=True, blank=True, on_delete=models.SET_NULL,
                                     related_name='notifications')
    event = models.ForeignKey(Event, null=True, blank=True, on_delete=models.SET_NULL, related_name='notifications')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                   on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.get_channel_display()} to {self.member.full_name}: {self.status}'
