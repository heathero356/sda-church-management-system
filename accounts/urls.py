from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('login/', auth_views.LoginView.as_view(redirect_authenticated_user=True), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),

    # One dashboard per role
    path('dashboard/member/', views.member_dashboard, name='dashboard_member'),
    path('dashboard/clerk/', views.clerk_dashboard, name='dashboard_clerk'),
    path('dashboard/treasurer/', views.treasurer_dashboard, name='dashboard_treasurer'),
    path('dashboard/pastor/', views.pastor_dashboard, name='dashboard_pastor'),
    path('dashboard/administrator/', views.admin_dashboard, name='dashboard_admin'),
]
