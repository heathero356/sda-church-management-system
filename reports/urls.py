from django.urls import path

from . import views

urlpatterns = [
    path('overview/', views.church_overview, name='church_overview'),
    path('quarterly/', views.quarterly_report, name='quarterly_report'),
    path('export/', views.export_page, name='members_export_page'),
    path('export/download/', views.members_export, name='members_export'),
]
