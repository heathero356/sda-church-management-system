from django.urls import path

from . import mpesa_live, reports, views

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

    # Reports, remittances, reconciliation and statements
    path('report/', reports.finance_report, name='finance_report'),
    path('remittances/', reports.remittance_list, name='remittance_list'),
    path('remittances/new/', reports.remittance_create, name='remittance_create'),
    path('remittances/<int:pk>/void/', reports.remittance_void, name='remittance_void'),
    path('reconciliation/', reports.reconciliation, name='reconciliation'),
    path('statements/', reports.statement_search, name='statement_search'),
    path('statements/<int:pk>/', reports.member_statement, name='member_statement'),

    # Live M-Pesa (payment prompts)
    path('prompts/', mpesa_live.prompt_list, name='prompt_list'),
    path('prompts/send/', mpesa_live.prompt_member, name='prompt_member'),
    path('prompts/<int:pk>/check/', mpesa_live.prompt_check, name='prompt_check'),
    path('prompts/<int:pk>/', mpesa_live.stk_wait, name='stk_wait'),
    path('give-online/', mpesa_live.give_online, name='give_online'),
    path('mpesa-setup/', mpesa_live.daraja_status, name='daraja_status'),
    path('mpesa-setup/test/', mpesa_live.daraja_test, name='daraja_test'),
    path('mpesa-setup/register/', mpesa_live.daraja_register, name='daraja_register'),

    # A member's own giving
    path('my-giving/', views.my_giving, name='my_giving'),
    path('my-giving/statement/', reports.my_statement, name='my_statement'),
    path('my-giving/<int:pk>/receipt/', views.my_receipt, name='my_receipt'),
]
