from decimal import Decimal

from django.conf import settings
from django.core.exceptions import ObjectDoesNotExist
from django.core.validators import MinValueValidator
from django.db import models, transaction
from django.utils import timezone

from members.models import Member


class Category(models.Model):
    """A giving category, e.g. Tithe or Combined Offering. The Administrator sets these up."""

    name = models.CharField(max_length=60, unique=True)
    code = models.CharField(max_length=12, unique=True,
                            help_text='Short code, also used as the M-Pesa account reference, e.g. TITHE')
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ['name']
        verbose_name_plural = 'categories'

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.code = self.code.strip().upper()
        super().save(*args, **kwargs)


class Contribution(models.Model):
    """One tithe or offering. Records are never deleted: a mistake is voided with a reason."""

    class Method(models.TextChoices):
        CASH = 'cash', 'Cash'
        MPESA = 'mpesa', 'M-Pesa'

    receipt_number = models.CharField(max_length=20, unique=True, null=True, blank=True, editable=False)
    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name='contributions')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='contributions')
    amount = models.DecimalField(max_digits=10, decimal_places=2,
                                 validators=[MinValueValidator(Decimal('0.01'))])
    date_given = models.DateField(default=timezone.localdate)
    method = models.CharField(max_length=5, choices=Method.choices, default=Method.CASH)
    mpesa_code = models.CharField(max_length=20, blank=True)
    notes = models.CharField(max_length=200, blank=True)

    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    is_void = models.BooleanField(default=False)
    void_reason = models.CharField(max_length=200, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                  on_delete=models.SET_NULL, related_name='+')
    voided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-date_given', '-id']

    def __str__(self):
        return f'{self.receipt_number}: {self.member.full_name} {self.amount}'

    def save(self, *args, **kwargs):
        with transaction.atomic():
            super().save(*args, **kwargs)
            if not self.receipt_number:
                self.receipt_number = f'RCT-{self.date_given.year}-{self.pk:05d}'
                super().save(update_fields=['receipt_number'])

    def void(self, user, reason):
        """Cancel this record. If it came from an M-Pesa payment, that payment goes back to 'needs matching'."""
        with transaction.atomic():
            self.is_void = True
            self.void_reason = reason
            self.voided_by = user
            self.voided_at = timezone.now()
            self.save(update_fields=['is_void', 'void_reason', 'voided_by', 'voided_at'])
            try:
                payment = self.mpesa_payment
            except ObjectDoesNotExist:
                return
            payment.contribution = None
            payment.status = MpesaPayment.Status.UNMATCHED
            payment.reason = f'Earlier match voided: {reason}'
            payment.save(update_fields=['contribution', 'status', 'reason'])


class MpesaPayment(models.Model):
    """An M-Pesa payment received by the church, waiting to be (or already) matched to a member."""

    class Status(models.TextChoices):
        MATCHED = 'matched', 'Matched'
        UNMATCHED = 'unmatched', 'Needs matching'

    transaction_code = models.CharField(max_length=20, unique=True)
    phone = models.CharField(max_length=20, blank=True)
    payer_name = models.CharField(max_length=100, blank=True)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    paid_at = models.DateTimeField()
    account_reference = models.CharField(max_length=40, blank=True)

    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNMATCHED)
    reason = models.CharField(max_length=200, blank=True)   # why it could not be matched automatically
    contribution = models.OneToOneField(Contribution, null=True, blank=True,
                                        on_delete=models.SET_NULL, related_name='mpesa_payment')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-paid_at']

    def __str__(self):
        return f'{self.transaction_code} ({self.amount})'


class Remittance(models.Model):
    """Money the church sends on, e.g. tithe passed to the Conference. Voided, never deleted."""

    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='remittances')
    amount = models.DecimalField(max_digits=12, decimal_places=2,
                                 validators=[MinValueValidator(Decimal('0.01'))])
    date_sent = models.DateField(default=timezone.localdate)
    sent_to = models.CharField(max_length=100, default='Conference')
    reference = models.CharField(max_length=60, blank=True, help_text='Bank slip or M-Pesa code')
    notes = models.CharField(max_length=200, blank=True)

    recorded_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                    on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    is_void = models.BooleanField(default=False)
    void_reason = models.CharField(max_length=200, blank=True)
    voided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                  on_delete=models.SET_NULL, related_name='+')
    voided_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-date_sent', '-id']

    def __str__(self):
        return f'{self.date_sent} {self.category.name} {self.amount} to {self.sent_to}'

    def void(self, user, reason):
        self.is_void = True
        self.void_reason = reason
        self.voided_by = user
        self.voided_at = timezone.now()
        self.save(update_fields=['is_void', 'void_reason', 'voided_by', 'voided_at'])


class StkRequest(models.Model):
    """A payment prompt (M-Pesa Express) sent to a member's phone, and what became of it."""

    class Status(models.TextChoices):
        PENDING = 'pending', 'Waiting for the member'
        PAID = 'paid', 'Paid'
        FAILED = 'failed', 'Failed'
        CANCELLED = 'cancelled', 'Cancelled by the member'

    member = models.ForeignKey(Member, on_delete=models.PROTECT, related_name='stk_requests')
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name='+')
    amount = models.PositiveIntegerField()
    phone = models.CharField(max_length=15)
    checkout_request_id = models.CharField(max_length=80, unique=True)
    merchant_request_id = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    result_desc = models.CharField(max_length=200, blank=True)
    mpesa_receipt = models.CharField(max_length=20, blank=True)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True,
                                     on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.member.full_name} KES {self.amount} ({self.get_status_display()})'

    @property
    def looks_expired(self):
        """No answer after 3 minutes: the prompt has probably timed out on the phone."""
        return self.status == self.Status.PENDING and timezone.now() - self.created_at > timezone.timedelta(minutes=3)
