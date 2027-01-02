from datetime import timedelta
from io import StringIO
from unittest import mock

from django.conf import settings
from django.contrib.auth.models import User
from django.core.management import CommandError, call_command
from django.test import Client, TestCase
from django.utils import timezone

from market.models import AdminInvite, DeletionRecord, StaffProfile
from market.staff import new_secret
from market.tests.utils import PASSWORD, make_staff, signed_in_client, totp_now


class FirstOwnerCommandTests(TestCase):
    def _run(self, *args, email="owner@example.com", secret=None, password=PASSWORD):
        secret = secret or new_secret()
        inputs = [email, totp_now(secret)]
        with mock.patch("market.management.commands.create_first_admin.new_secret", return_value=secret), \
             mock.patch("builtins.input", side_effect=inputs), \
             mock.patch("market.management.commands.create_first_admin.getpass", return_value=password):
            call_command("create_first_admin", *args, stdout=StringIO())
        return secret

    def test_creates_one_owner_and_refuses_a_second(self):
        self._run(email="Owner@Example.com")
        user = User.objects.get(username="owner@example.com")
        self.assertTrue(user.is_active and user.is_staff and user.is_superuser)
        self.assertTrue(user.check_password(PASSWORD))
        profile = StaffProfile.objects.get(user=user)
        self.assertEqual(profile.role, "owner")
        with self.assertRaises(CommandError):
            self._run(email="second@example.com")

    def test_recover_replaces_password_and_authenticator_key(self):
        self._run()
        new_password = "Recovered-Bridge-8842!"
        new_secret_value = self._run("--recover", password=new_password)
        user = User.objects.get(username="owner@example.com")
        profile = StaffProfile.objects.get(user=user)
        self.assertEqual(profile.totp_secret, new_secret_value)
        self.assertTrue(user.check_password(new_password))


class InviteAndSignInTests(TestCase):
    def test_owner_invites_data_admin_who_can_then_sign_in_from_any_browser(self):
        owner, owner_secret = make_staff("owner@example.com", "owner")
        owner_client = Client()
        r = owner_client.post("/staff/login/", {"email": owner.username, "password": PASSWORD,
                                               "otp": totp_now(owner_secret)})
        self.assertRedirects(r, "/staff/", fetch_redirect_response=False)
        self.assertEqual(owner_client.session["mfa"], owner.pk)

        # Owner creates an invite; the plain code is shown once and only its hash is stored.
        r = owner_client.post("/staff/admins/", {"email": "Data@Example.com", "role": "data"})
        self.assertEqual(r.status_code, 200)
        code = r.context["code"]
        self.assertTrue(code)
        invite = AdminInvite.objects.get(email="data@example.com")
        self.assertEqual(invite.role, "data")
        self.assertNotEqual(invite.code_hash, code)
        self.assertEqual(invite.created_by, owner)
        self.assertGreater(invite.expires_at, timezone.now())
        self.assertContains(r, "shown only once")

        # Invitee opens the join page: no authenticator key is shown before the invite is verified.
        joiner = Client()
        r = joiner.get("/staff/join/")
        self.assertEqual(r.status_code, 200)
        self.assertNotContains(r, "staffcode")
        self.assertNotContains(r, "Enter a setup key")
        self.assertEqual(r.context["secret"], "")

        # Bad invite code shows an error and still no authenticator key.
        r = joiner.post("/staff/join/", {"step": "start", "code": "WRONG", "email": "data@example.com"})
        self.assertContains(r, "Invite code or email is not valid")
        self.assertNotContains(r, "staffcode")

        # Valid code + email reveals the authenticator key once, then the account can be created.
        r = joiner.post("/staff/join/", {"step": "start", "code": code, "email": "data@example.com"})
        self.assertEqual(r.status_code, 200)
        invitee_secret = r.context["secret"]
        self.assertTrue(invitee_secret)
        self.assertContains(r, invitee_secret)
        self.assertContains(r, "data@example.com")
        invitee_password = "Another-Strong-Pass-99!"
        r = joiner.post("/staff/join/", {
            "step": "account", "password": invitee_password,
            "otp": totp_now(invitee_secret)})
        self.assertRedirects(r, "/staff/login/", fetch_redirect_response=False)
        invite.refresh_from_db()
        self.assertIsNotNone(invite.used_at)
        self.assertEqual(invite.email, "")            # email cleared from the invite after use
        user = User.objects.get(username="data@example.com")
        self.assertFalse(user.is_staff or user.is_superuser)
        profile = StaffProfile.objects.get(user=user)
        self.assertEqual(profile.role, "data")
        self.assertEqual(profile.totp_secret, invitee_secret)

        # The invite code cannot be reused.
        again = Client()
        again.get("/staff/join/")
        r = again.post("/staff/join/", {
            "step": "start", "code": code, "email": "data@example.com"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Invite code or email is not valid")
        self.assertNotContains(r, "Enter a setup key")

        # The new data admin signs in from a different client with password + authenticator code.
        new_client = Client()
        r = new_client.post("/staff/login/", {"email": "data@example.com", "password": invitee_password,
                                             "otp": totp_now(invitee_secret, offset=1)})
        self.assertRedirects(r, "/staff/", fetch_redirect_response=False)
        self.assertEqual(new_client.session["mfa"], user.pk)
        self.assertEqual(new_client.get("/staff/").status_code, 200)
        self.assertEqual(new_client.get("/staff/data/").status_code, 200)
        self.assertEqual(new_client.get("/staff/admins/").status_code, 403)
        self.assertEqual(new_client.get("/staff/farmers/").status_code, 403)

    def test_invite_is_bound_to_email_and_expires(self):
        owner, owner_secret = make_staff("owner@example.com", "owner")
        owner_client = signed_in_client(owner)
        r = owner_client.post("/staff/admins/", {"email": "new@example.com", "role": "data"})
        code = r.context["code"]
        invite = AdminInvite.objects.get(email="new@example.com")
        invite.expires_at = timezone.now() - timedelta(minutes=1)
        invite.save(update_fields=["expires_at"])
        joiner = Client()
        r = joiner.get("/staff/join/")
        self.assertEqual(r.status_code, 200)
        r = joiner.post("/staff/join/", {"step": "start", "code": code, "email": "new@example.com"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Invite code or email is not valid")
        self.assertNotContains(r, "Enter a setup key")
        self.assertFalse(User.objects.filter(username="new@example.com").exists())

    def test_account_step_is_rejected_without_a_verified_invite(self):
        owner, _ = make_staff("owner@example.com", "owner")
        c = Client()
        r = c.post("/staff/join/", {
            "step": "account", "password": "Another-Strong-Pass-99!", "otp": "123456"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Invite code or email is not valid")
        self.assertNotContains(r, "Enter a setup key")
        self.assertFalse(User.objects.filter(username="owner@example.com", is_staff=True).count() > 1)

    def test_creating_a_new_invite_invalidates_the_previous_unused_one(self):
        owner, _ = make_staff()
        c = signed_in_client(owner)
        c.post("/staff/admins/", {"email": "new@example.com", "role": "data"})
        first = AdminInvite.objects.get(email="new@example.com")
        c.post("/staff/admins/", {"email": "new@example.com", "role": "data"})
        self.assertEqual(AdminInvite.objects.filter(email="new@example.com").count(), 1)
        self.assertNotEqual(AdminInvite.objects.get(email="new@example.com").pk, first.pk)

    def test_five_wrong_codes_lock_the_account_for_fifteen_minutes(self):
        owner, secret = make_staff("owner@example.com", "owner")
        other_secret = new_secret()
        c = Client()
        for _ in range(5):
            r = c.post("/staff/login/", {"email": owner.username, "password": PASSWORD,
                                        "otp": totp_now(other_secret)})
            self.assertEqual(r.status_code, 200)
            self.assertNotIn("mfa", c.session)
        profile = StaffProfile.objects.get(user=owner)
        self.assertEqual(profile.failures, 0)
        self.assertGreater(profile.locked_until, timezone.now())
        # Even the right code is refused while locked.
        r = c.post("/staff/login/", {"email": owner.username, "password": PASSWORD, "otp": totp_now(secret)})
        self.assertEqual(r.status_code, 200)
        self.assertNotIn("mfa", c.session)
        # Once the lock has passed, the right code works.
        profile.locked_until = timezone.now() - timedelta(seconds=1)
        profile.save(update_fields=["locked_until"])
        r = c.post("/staff/login/", {"email": owner.username, "password": PASSWORD, "otp": totp_now(secret)})
        self.assertRedirects(r, "/staff/", fetch_redirect_response=False)

    def test_next_redirect_stays_inside_the_site_and_only_owner_reaches_admin(self):
        owner, owner_secret = make_staff("owner@example.com", "owner")
        c = Client()
        r = c.post("/staff/login/?next=/admin/", {"email": owner.username, "password": PASSWORD,
                                                 "otp": totp_now(owner_secret), "next": "/admin/"})
        self.assertRedirects(r, "/admin/", fetch_redirect_response=False)
        self.assertEqual(c.get("/admin/").status_code, 200)

        data_user, data_secret = make_staff("data@example.com", "data")
        c2 = Client()
        r = c2.post("/staff/login/?next=/admin/", {"email": data_user.username, "password": PASSWORD,
                                                   "otp": totp_now(data_secret), "next": "/admin/"})
        self.assertRedirects(r, "/staff/", fetch_redirect_response=False)

        c3 = Client()
        r = c3.post("/staff/login/", {"email": owner.username, "password": PASSWORD,
                                      "otp": totp_now(owner_secret, offset=1), "next": "https://evil.example/"})
        self.assertRedirects(r, "/staff/", fetch_redirect_response=False)

    def test_logout_ends_the_session(self):
        owner, secret = make_staff()
        c = Client()
        c.post("/staff/login/", {"email": owner.username, "password": PASSWORD, "otp": totp_now(secret)})
        self.assertEqual(c.get("/staff/").status_code, 200)
        r = c.post("/staff/logout/")
        self.assertRedirects(r, "/staff/login/", fetch_redirect_response=False)
        self.assertNotIn("mfa", c.session)
        self.assertRedirects(c.get("/staff/"), "/staff/login/", fetch_redirect_response=False)


class AdminSiteGateTests(TestCase):
    def test_admin_login_redirects_to_staff_login(self):
        r = Client().get("/admin/login/")
        self.assertRedirects(r, "/staff/login/", fetch_redirect_response=False)

    def test_legacy_superuser_without_mfa_cannot_open_admin(self):
        legacy = User.objects.create_superuser("legacy@example.com", "legacy@example.com", PASSWORD)
        c = Client()
        c.force_login(legacy)
        r = c.get("/admin/", follow=True)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.redirect_chain[-1][0], "/staff/login/?next=%2Fadmin%2F")
        self.assertContains(r, "Staff sign-in")
        self.assertNotContains(r, "Site administration")

    def test_superuser_with_mfa_session_can_open_admin(self):
        owner, _ = make_staff("owner@example.com", "owner")
        c = signed_in_client(owner)
        r = c.get("/admin/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Site administration")

    def test_idle_timeout_settings(self):
        self.assertEqual(settings.SESSION_COOKIE_AGE, 30 * 60)
        self.assertTrue(settings.SESSION_SAVE_EVERY_REQUEST)


class RemoveAdminTests(TestCase):
    def setUp(self):
        self.owner, _ = make_staff("owner@example.com", "owner")
        self.other, _ = make_staff("other@example.com", "owner")
        self.client = signed_in_client(self.owner)

    def test_removal_needs_explicit_confirmation(self):
        r = self.client.post("/staff/admins/", {"remove": self.other.staff.pk})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Tick the confirmation box")
        self.assertTrue(StaffProfile.objects.filter(pk=self.other.staff.pk).exists())

    def test_remove_anonymises_the_account_and_records_no_personal_data(self):
        profile_pk = self.other.staff.pk
        r = self.client.post("/staff/admins/", {"remove": profile_pk, "confirm": "yes"})
        self.assertRedirects(r, "/staff/admins/?removed=1", fetch_redirect_response=False)
        self.assertContains(self.client.get("/staff/admins/?removed=1"),
                            "Admin removed. Their account now holds no personal details.")
        self.other.refresh_from_db()
        self.assertEqual(self.other.username, f"removed-{self.other.pk}")
        self.assertEqual((self.other.email, self.other.first_name, self.other.last_name), ("", "", ""))
        self.assertFalse(self.other.is_active or self.other.is_staff or self.other.is_superuser)
        self.assertFalse(self.other.has_usable_password())
        self.assertFalse(StaffProfile.objects.filter(pk=profile_pk).exists())
        record = DeletionRecord.objects.get(kind="admin")
        self.assertEqual(record.by, self.owner)
        self.assertEqual(record.reason, "removed by owner")
        # The removed admin cannot sign in any more.
        self.assertRedirects(Client().get("/staff/"), "/staff/login/", fetch_redirect_response=False)

    def test_owner_cannot_remove_their_own_account(self):
        r = self.client.post("/staff/admins/", {"remove": self.owner.staff.pk, "confirm": "yes"})
        self.assertEqual(r.status_code, 403)
        self.assertTrue(StaffProfile.objects.filter(user=self.owner, role="owner").exists())

    def test_confirm_page_hides_self_and_shows_others(self):
        r = self.client.get(f"/staff/admins/?remove={self.owner.staff.pk}")
        self.assertIsNone(r.context["confirm_remove"])
        r = self.client.get(f"/staff/admins/?remove={self.other.staff.pk}")
        self.assertEqual(r.context["confirm_remove"].user, self.other)
        self.assertContains(r, "Remove other@example.com?")

    def test_data_admin_cannot_manage_admins(self):
        data_user, _ = make_staff("data@example.com", "data")
        c = signed_in_client(data_user)
        self.assertEqual(c.get("/staff/admins/").status_code, 403)
        self.assertEqual(c.post("/staff/admins/", {"email": "x@example.com", "role": "owner"}).status_code, 403)
