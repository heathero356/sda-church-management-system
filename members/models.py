import datetime

from django.conf import settings
from django.db import models, transaction


class Department(models.Model):
    """A church department / ministry, e.g. Youth, Women's Ministry, Pathfinders."""

    name = models.CharField(max_length=80, unique=True)
    description = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        return self.name


class Member(models.Model):
    """One church member. Attendance, giving and communication will all link to this record."""

    class Gender(models.TextChoices):
        MALE = 'M', 'Male'
        FEMALE = 'F', 'Female'

    class MaritalStatus(models.TextChoices):
        SINGLE = 'single', 'Single'
        MARRIED = 'married', 'Married'
        WIDOWED = 'widowed', 'Widowed'
        DIVORCED = 'divorced', 'Divorced'

    class Status(models.TextChoices):
        ACTIVE = 'active', 'Active'
        INACTIVE = 'inactive', 'Inactive'
        TRANSFERRED = 'transferred', 'Transferred out'
        DECEASED = 'deceased', 'Deceased'

    # Generated automatically on first save, e.g. SDA-0001
    member_number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)

    first_name = models.CharField(max_length=60)
    last_name = models.CharField(max_length=60)
    gender = models.CharField(max_length=1, choices=Gender.choices)
    date_of_birth = models.DateField(null=True, blank=True)
    marital_status = models.CharField(max_length=10, choices=MaritalStatus.choices,
                                      default=MaritalStatus.SINGLE)

    phone = models.CharField(max_length=16)
    email = models.EmailField(blank=True)
    residence = models.CharField(max_length=150, blank=True)

    joined_date = models.DateField(default=datetime.date.today)
    baptism_date = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.ACTIVE)

    # Ministry / department membership
    departments = models.ManyToManyField(Department, blank=True, related_name='members')

    # Optional link to a login account, so a member can sign in and update their own details later
    user = models.OneToOneField(settings.AUTH_USER_MODEL, null=True, blank=True,
                                on_delete=models.SET_NULL, related_name='member_profile')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['last_name', 'first_name']

    def __str__(self):
        return f'{self.full_name} ({self.member_number})'

    @property
    def full_name(self):
        return f'{self.first_name} {self.last_name}'

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            if not self.member_number:
                self.member_number = f'SDA-{self.pk:04d}'
                super().save(update_fields=['member_number'])


class Transfer(models.Model):
    """A membership transfer. Keeps the history required by the SDA Church Manual."""

    class Direction(models.TextChoices):
        OUT = 'out', 'Transfer out'
        IN = 'in', 'Transfer in'

    member = models.ForeignKey(Member, on_delete=models.CASCADE, related_name='transfers')
    direction = models.CharField(max_length=3, choices=Direction.choices)
    # The other church: the destination for a transfer out, the origin for a transfer in
    church = models.CharField(max_length=150)
    transfer_date = models.DateField(default=datetime.date.today)
    reason = models.CharField(max_length=200, blank=True)
    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-transfer_date', '-id']

    def __str__(self):
        return f'{self.get_direction_display()}: {self.member.full_name} ({self.church})'

    @property
    def reference(self):
        return f'TL-{self.transfer_date.year}-{self.pk:04d}'
