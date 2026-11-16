from django.urls import path

from . import views

urlpatterns = [
    # Treasurer
    path('', views.finance_home, name='finance_home'),
    path('giving/', views.contribution_list, name='contribution_list'),
    path('giving/new/', views.contribution_create, name='contribution_create'),
    path('giving/<int:pk>/', views.contribution_detail, name='contribution_detail'),
    path('giving/<int:pk>/void/', views.contribution_void, name='contribution_void'),
    path('mpesa/', views.mpesa_list, name='mpesa_list'),
    path('mpesa/add/', views.mpesa_add, name='mpesa_add'),
    path('mpesa/import/', views.mpesa_import, name='mpesa_import'),
    path('mpesa/import/template/', views.mpesa_import_template, name='mpesa_import_template'),
    path('mpesa/<int:pk>/match/', views.mpesa_match, name='mpesa_match'),

    # A member's own giving
    path('my-giving/', views.my_giving, name='my_giving'),
    path('my-giving/<int:pk>/receipt/', views.my_receipt, name='my_receipt'),
]
