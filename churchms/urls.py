from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path('admin/', admin.site.urls),
    path('members/', include('members.urls')),
    path('finance/', include('finance.urls')),
    path('attendance/', include('attendance.urls')),
    path('communications/', include('communications.urls')),
    path('reports/', include('reports.urls')),
    path('audit/', include('audit.urls')),
    path('backups/', include('backups.urls')),
    path('hooks/', include('finance.hook_urls')),
    path('', include('accounts.urls')),
]
