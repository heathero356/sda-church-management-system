from django.urls import path

from . import views

urlpatterns = [
    path('', views.session_list, name='session_list'),
    path('new/', views.session_create, name='session_create'),
    path('report/', views.attendance_report, name='attendance_report'),
    path('follow-up/', views.attendance_followup, name='attendance_followup'),
    path('<int:pk>/', views.session_detail, name='session_detail'),
    path('<int:pk>/take/', views.session_take, name='session_take'),
    path('<int:pk>/finalise/', views.session_finalise, name='session_finalise'),
    path('<int:pk>/reopen/', views.session_reopen, name='session_reopen'),
]
