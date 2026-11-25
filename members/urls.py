from django.urls import path

from . import views

urlpatterns = [
    path('', views.member_list, name='member_list'),
    path('me/', views.my_profile, name='my_profile'),
    path('me/edit/', views.my_profile_edit, name='my_profile_edit'),
    path('new/', views.member_create, name='member_create'),
    path('import/', views.member_import, name='member_import'),
    path('import/template/', views.member_import_template, name='member_import_template'),
    path('transfers/<int:pk>/letter/', views.transfer_letter, name='transfer_letter'),
    path('<int:pk>/', views.member_detail, name='member_detail'),
    path('<int:pk>/edit/', views.member_edit, name='member_edit'),
    path('<int:pk>/create-login/', views.member_create_login, name='member_create_login'),
    path('<int:pk>/status/', views.member_status, name='member_status'),
    path('<int:pk>/transfer-out/', views.member_transfer_out, name='member_transfer_out'),
]
