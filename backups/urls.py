from django.urls import path

from . import views

urlpatterns = [
    path('', views.backup_home, name='backup_home'),
    path('create/', views.backup_create, name='backup_create'),
    path('upload-restore/', views.backup_upload_restore, name='backup_upload_restore'),
    path('<str:name>/download/', views.backup_download, name='backup_download'),
    path('<str:name>/restore/', views.backup_restore, name='backup_restore'),
]
