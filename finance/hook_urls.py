from django.urls import path

from . import mpesa_live

# Addresses Safaricom calls. They contain a secret and avoid words Safaricom refuses (like "mpesa").
urlpatterns = [
    path('<str:secret>/stk/', mpesa_live.stk_callback, name='daraja_stk_callback'),
    path('<str:secret>/c2b/confirmation/', mpesa_live.c2b_confirmation, name='daraja_c2b_confirmation'),
    path('<str:secret>/c2b/validation/', mpesa_live.c2b_validation, name='daraja_c2b_validation'),
]
