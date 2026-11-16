from django.contrib import admin

from .models import Category


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    """Giving categories are set up here. Giving records are NOT editable in the admin site."""
    list_display = ('name', 'code', 'is_active')
    list_filter = ('is_active',)
