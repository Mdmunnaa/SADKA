from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path('register/',            views.donor_register,     name='donor_register'),
    path('login/',               views.donor_login,        name='donor_login'),
    path('logout/',              views.donor_logout,       name='donor_logout'),
    path('dashboard/',           views.donor_dashboard,    name='donor_dashboard'),
    path('profile/edit/',        views.donor_profile_edit, name='donor_profile_edit'),
    path('delete/',              views.delete_account,     name='delete_account'),
    path('receipt/<int:pk>/',    views.donation_receipt,   name='donation_receipt'),

    # Email verification
    path('verify-email/<uidb64>/<token>/', views.verify_email, name='verify_email'),
    path('verify-email/resend/', views.resend_verification, name='resend_verification'),

    # Password reset ("পাসওয়ার্ড ভুলে গেছেন?")
    path('password-reset/', views.RateLimitedPasswordResetView.as_view(), name='password_reset'),
    path('password-reset/sent/', auth_views.PasswordResetDoneView.as_view(
        template_name='accounts/password_reset_done.html'), name='password_reset_done'),
    path('password-reset/<uidb64>/<token>/', views.VerifyingPasswordResetConfirmView.as_view(),
         name='password_reset_confirm'),
    path('password-reset/done/', auth_views.PasswordResetCompleteView.as_view(
        template_name='accounts/password_reset_complete.html'), name='password_reset_complete'),
]
