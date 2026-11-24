from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


@admin.register(User)
class ChurchUserAdmin(UserAdmin):
    list_display = ('username', 'first_name', 'last_name', 'role', 'is_active')
    list_filter = ('role', 'is_active')
    fieldsets = UserAdmin.fieldsets + (('Church role', {'fields': ('role', 'must_change_password')}),)
    add_fieldsets = UserAdmin.add_fieldsets + (('Church role', {'fields': ('role', 'must_change_password')}),)
