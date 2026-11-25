from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path('', views.home, name='home'),
    path('login/', views.SecureLoginView.as_view(), name='login'),
    path('logout/', auth_views.LogoutView.as_view(), name='logout'),
    path('password/change/', views.ChangePasswordView.as_view(), name='password_change'),
    # Forgot-your-password (self-service, by email link)
    path('password/forgot/', views.ForgotPasswordView.as_view(), name='password_reset'),
    path('password/forgot/sent/', views.ForgotPasswordDoneView.as_view(), name='password_reset_done'),
    path('password/reset/<uidb64>/<token>/', views.ResetPasswordConfirmView.as_view(), name='password_reset_confirm'),
    path('password/reset/complete/', views.ResetPasswordCompleteView.as_view(), name='password_reset_complete'),

    path('users/', views.user_list, name='user_list'),
    path('users/<int:pk>/unlock/', views.unlock_account, name='unlock_account'),
    path('users/<int:pk>/toggle-active/', views.toggle_active, name='toggle_active'),
    path('church-details/', views.church_details_edit, name='church_details_edit'),
    path('users/<int:pk>/reset-password/', views.reset_password, name='reset_password'),

    # One dashboard per role
    path('dashboard/member/', views.member_dashboard, name='dashboard_member'),
    path('dashboard/clerk/', views.clerk_dashboard, name='dashboard_clerk'),
    path('dashboard/treasurer/', views.treasurer_dashboard, name='dashboard_treasurer'),
    path('dashboard/pastor/', views.pastor_dashboard, name='dashboard_pastor'),
    path('dashboard/administrator/', views.admin_dashboard, name='dashboard_admin'),
]
