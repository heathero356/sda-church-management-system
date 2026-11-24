from django.urls import path

from . import views

urlpatterns = [
    path('', views.announcement_list, name='announcement_list'),
    path('new/', views.announcement_create, name='announcement_create'),
    path('<int:pk>/', views.announcement_detail, name='announcement_detail'),
    path('<int:pk>/edit/', views.announcement_edit, name='announcement_edit'),
    path('<int:pk>/publish/', views.announcement_publish, name='announcement_publish'),
    path('<int:pk>/pin/', views.announcement_pin, name='announcement_pin'),
    path('<int:pk>/unpublish/', views.announcement_unpublish, name='announcement_unpublish'),

    path('events/', views.event_list, name='event_list'),
    path('events/new/', views.event_create, name='event_create'),
    path('events/<int:pk>/', views.event_detail, name='event_detail'),
    path('events/<int:pk>/edit/', views.event_edit, name='event_edit'),
    path('events/<int:pk>/cancel/', views.event_cancel, name='event_cancel'),
    path('events/<int:pk>/register/', views.event_register, name='event_register'),
    path('events/<int:pk>/unregister/', views.event_unregister, name='event_unregister'),
    path('events/<int:pk>/remind/', views.event_reminder, name='event_reminder'),
    path('events/<int:pk>/checkin/<int:reg_pk>/', views.event_checkin, name='event_checkin'),
    path('events/<int:pk>/registrations.csv', views.event_registrations_csv, name='event_registrations_csv'),

    path('sent/', views.message_history, name='message_history'),
]
