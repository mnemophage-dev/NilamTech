from getpass import getpass

from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password
from django.core.management.base import BaseCommand, CommandError

from market.models import StaffProfile
from market.staff import new_secret, totp_step


class Command(BaseCommand):
    help = "Create the first Owner. --recover resets an existing Owner's password and authenticator."

    def add_arguments(self, parser):
        parser.add_argument("--recover", action="store_true")

    def handle(self, *args, recover, **opts):
        if StaffProfile.objects.filter(role="owner").exists() and not recover:
            raise CommandError("An Owner already exists. Ask them for an invite.")
        email = input("Email: ").strip().lower()
        user = User.objects.filter(username=email).first()
        if recover and not (user and StaffProfile.objects.filter(user=user, role="owner").exists()):
            raise CommandError("No Owner with that email.")
        user = user or User(username=email, email=email)
        password = getpass("Password: ")
        validate_password(password, user)
        secret = new_secret()
        self.stdout.write(f"Add this setup key to your authenticator app: {secret}")
        step = totp_step(secret, input("6-digit code: "))
        if not step:
            raise CommandError("Wrong code; nothing was saved.")
        user.set_password(password)
        user.is_active = user.is_staff = user.is_superuser = True
        user.save()
        StaffProfile.objects.update_or_create(user=user, defaults={
            "role": "owner", "totp_secret": secret, "last_step": step, "failures": 0, "locked_until": None})
        self.stdout.write("Owner ready. Sign in at /staff/login/")
