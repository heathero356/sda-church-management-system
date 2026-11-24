from django.contrib import admin

from .models import AuditEntry


@admin.register(AuditEntry)
class AuditEntryAdmin(admin.ModelAdmin):
    """Read-only: nobody can add, change or delete audit lines."""
    list_display = ('created_at', 'username', 'action', 'target_type', 'target_label')
    list_filter = ('action', 'target_type')
    search_fields = ('username', 'target_label')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
