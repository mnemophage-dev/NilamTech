from django.urls import path

from . import staff, views

app_name = "market"
urlpatterns = [
    path("staff/", staff.home),
    path("staff/login/", staff.sign_in),
    path("staff/forgot/", staff.forgot_password),
    path("staff/logout/", staff.sign_out),
    path("staff/join/", staff.join),
    path("staff/admins/", staff.admins),
    path("staff/farmers/", staff.farmers),
    path("staff/messages/", staff.messages),
    path("staff/data/", staff.data),
    path("staff/data/<int:pk>/", staff.review),

    path("", views.HomeView.as_view(), name="home"),
    path("how-it-works/", views.HowItWorksView.as_view(), name="how_it_works"),
    path("register/", views.RegisterView.as_view(), name="register"),
    path("register/verify/<int:pk>/", views.verify_register_otp, name="verify_register_otp"),
    path("registered/", views.RegisteredView.as_view(), name="registered"),
    path("account/", views.DataRequestView.as_view(), name="data_request"),
    path("account/verify/<int:pk>/", views.verify_account_otp, name="verify_account_otp"),
    path("account/recover/<str:token>/", views.recover_account, name="recover_account"),
    path("account/edit/", views.EditStartView.as_view(), name="edit_start"),
    path("account/edit/verify/<int:pk>/", views.verify_edit_otp, name="verify_edit_otp"),
    path("account/edit/form/", views.EditProfileView.as_view(), name="edit_profile"),
    path("verify/resend/<int:pk>/", views.resend_otp, name="resend_otp"),
    path("terms/", views.TermsView.as_view(), name="terms"),
    path("credits/", views.CreditsView.as_view(), name="credits"),
    path("assistant/", views.AssistantView.as_view(), name="assistant"),
    path("tasks/purge-expired-data/", views.purge_expired_task, name="purge_task"),
    path("tasks/run-forecasts/", views.run_forecasts_task, name="run_forecasts_task"),
    path("tasks/send-alerts/", views.send_alerts_task, name="send_alerts_task"),
    path("tasks/monthly/", views.monthly_task, name="monthly_task"),
    path("sms/status/", views.twilio_status, name="twilio_status"),
    path("sms/inbound/", views.twilio_inbound, name="twilio_inbound"),
]
