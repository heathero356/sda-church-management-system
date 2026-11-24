from django.conf import settings
from django.db import models


class AuditEntry(models.Model):
    """One line in the audit log. Entries are only ever added, never edited or deleted.

    The log says WHO did WHAT to WHICH record and WHEN. It deliberately holds no names,
    amounts or other personal details, so the Administrator can read it without seeing
    membership or financial data.
    """

    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                             related_name='+')
    username = models.CharField(max_length=150, blank=True)          # kept even if the account is later removed
    action = models.CharField(max_length=30)
    target_type = models.CharField(max_length=40, blank=True)
    target_label = models.CharField(max_length=120, blank=True)
    detail = models.CharField(max_length=200, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ['-created_at', '-id']
        verbose_name_plural = 'audit entries'

    def __str__(self):
        return f'{self.created_at:%Y-%m-%d %H:%M} {self.username or "system"} {self.action} {self.target_type} {self.target_label}'
