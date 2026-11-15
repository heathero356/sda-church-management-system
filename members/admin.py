from django.contrib import admin

from .models import Department


@admin.register(Department)
class DepartmentAdmin(admin.ModelAdmin):
    """Departments / ministries are set up here. Member records are NOT editable in the admin site."""
    list_display = ('name', 'description')
    search_fields = ('name',)
