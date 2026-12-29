"""Shared helpers for the market test suite."""
import time

from django.contrib.auth.models import User
from django.test import Client

from market.models import StaffProfile
from market.staff import _totp_value, new_secret

PASSWORD = "Nilam-Bridge-7421!"


def make_staff(email="owner@example.com", role="owner", secret=None, last_step=0):
    """Create an admin account directly in the database (no invite flow)."""
    privileged = role == "owner"
    user = User.objects.create_user(email, email, PASSWORD, is_staff=privileged, is_superuser=privileged)
    secret = secret or new_secret()
    StaffProfile.objects.create(user=user, role=role, totp_secret=secret, last_step=last_step)
    return user, secret


def totp_now(secret, offset=0):
    """The 6-digit code for the current 30-second step (offset=1 -> next step)."""
    return _totp_value(secret, int(time.time() // 30) + offset)


def signed_in_client(user):
    """A test client that has already passed the authenticator step for `user`."""
    client = Client()
    client.force_login(user)
    session = client.session
    session["mfa"] = user.pk
    session.save()
    return client
