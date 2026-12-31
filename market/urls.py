from django.urls import path

from . import staff, views

app_name = "market"
urlpatterns = [
    path("staff/", staff.home),
    path("staff/login/", staff.sign_in),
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
    path("registered/", views.RegisteredView.as_view(), name="registered"),
    path("account/", views.DataRequestView.as_view(), name="data_request"),
    path("account/recover/<str:token>/", views.recover_account, name="recover_account"),
    path("terms/", views.TermsView.as_view(), name="terms"),
    path("credits/", views.CreditsView.as_view(), name="credits"),
    path("assistant/", views.AssistantView.as_view(), name="assistant"),
    path("tasks/purge-expired-data/", views.purge_expired_task, name="purge_task"),
]
