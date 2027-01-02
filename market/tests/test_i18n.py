from django.test import TestCase, override_settings

from market import localize, ratelimit
from market.tests.test_chatbot import ChatbotFixtureMixin
from market.tests.utils import make_staff, signed_in_client


class LocalisationTestMixin:
    def set_tamil(self, client=None):
        (client or self.client).cookies[localize.COOKIE_NAME] = "ta"


class LanguageSwitchTests(LocalisationTestMixin, TestCase):
    def test_english_is_the_default(self):
        r = self.client.get("/")
        self.assertContains(r, '<html lang="en">')
        self.assertContains(r, "Harvest-time price forecasts for Tamil Nadu")
        self.assertContains(r, "?lang=ta")
        self.assertNotIn("nt-lang", r.cookies)

    def test_query_switches_to_tamil_and_sets_cookie(self):
        r = self.client.get("/?lang=ta")
        self.assertContains(r, '<html lang="ta">')
        self.assertContains(r, "தமிழ்நாடு")
        self.assertEqual(r.cookies[localize.COOKIE_NAME].value, "ta")

    def test_cookie_keeps_tamil_and_query_switches_back(self):
        self.set_tamil()
        r = self.client.get("/")
        self.assertContains(r, '<html lang="ta">')
        self.assertContains(r, "?lang=en")
        r = self.client.get("/?lang=en")
        self.assertContains(r, '<html lang="en">')
        self.assertEqual(r.cookies[localize.COOKIE_NAME].value, "en")

    def test_switch_keeps_query_parameters(self):
        r = self.client.get("/?district=Salem&soil=red&lang=ta")
        html = r.content.decode()
        self.assertIn("district=Salem", html)
        self.assertIn("soil=red", html)
        self.assertIn("lang=en", html)

    def test_language_switch_works_without_javascript(self):
        html = self.client.get("/").content.decode()
        self.assertNotIn("i18n.js", html)
        start = html.index('class="lang-switch"')
        tag = html[html.rfind("<a", 0, start):html.index(">", start)]
        self.assertIn('href="/?lang=ta"', tag)

    def test_login_links_are_in_the_navigation_but_not_as_home_cards(self):
        r = self.client.get("/")
        for text, href in (("Farmer login", 'href="/account/"'),
                           ("Edit my details", 'href="/account/edit/"'),
                           ("Staff login", 'href="/staff/login/"'),
                           ("Staff sign up (invite code)", 'href="/staff/join/"'),
                           ("Register for SMS alerts", 'href="/register/"')):
            self.assertContains(r, text)
            self.assertContains(r, href)
        self.assertNotContains(r, "Login and registration")
        self.assertNotContains(r, 'class="access-grid"')
        r = self.client.get("/?lang=ta")
        self.assertContains(r, "விவசாயி உள்நுழைவு")
        self.assertContains(r, "பணியாளர் உள்நுழைவு")
        self.assertNotContains(r, "உள்நுழைவும் பதிவும்")


class PublicPageTranslationTests(LocalisationTestMixin, ChatbotFixtureMixin, TestCase):
    def setUp(self):
        self.set_tamil()

    def test_home_page_is_tamil(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, '<html lang="ta">')
        self.assertContains(r, "அறுவடைக்கால விலை முன்கணிப்பு")
        self.assertContains(r, "தமிழ்நாடு")

    def test_how_it_works_and_terms_are_tamil(self):
        for url, text in (("/how-it-works/", "ARIMA"), ("/terms/", "விதிமுறைகள்")):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertContains(r, '<html lang="ta">', msg_prefix=url)
            self.assertContains(r, text, msg_prefix=url)

    def test_credits_page_is_tamil_and_has_switch(self):
        r = self.client.get("/credits/")
        self.assertContains(r, '<html lang="ta">')
        self.assertContains(r, "பங்களிப்பாளர்கள்")
        self.assertContains(r, "?lang=en")

    def test_register_form_labels_options_and_errors_are_tamil(self):
        r = self.client.get("/register/")
        self.assertContains(r, "உங்கள் பெயர்")
        self.assertContains(r, "செம்மண்")
        self.assertContains(r, "தமிழ்")
        r = self.client.post("/register/", {
            "name": "", "phone": "bad", "language": "en", "district": "",
            "land_area": "", "land_unit": "acre", "soil_type": "",
            "irrigation": "", "accept_terms": "", "sms_consent": "",
        })
        self.assertContains(r, "உங்கள் பெயரை உள்ளிடவும்.")
        self.assertContains(r, "சரியான கைபேசி எண்ணை உள்ளிடவும்")
        self.assertContains(r, "இந்தப் புலம் அவசியம்.")

    def test_account_and_edit_pages_are_tamil(self):
        for url in ("/account/", "/account/edit/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertContains(r, '<html lang="ta">', msg_prefix=url)
            self.assertContains(r, "SMS", msg_prefix=url)
            self.assertNotContains(r, "Stop messages or delete your data", msg_prefix=url)

    def test_english_remains_unchanged_for_same_pages(self):
        self.client.cookies[localize.COOKIE_NAME] = "en"
        r = self.client.get("/register/")
        self.assertContains(r, "Your name")
        self.assertContains(r, "Red soil")
        self.assertNotContains(r, "உங்கள் பெயர்")

    def test_staff_pages_stay_english_and_hide_public_language_switch(self):
        owner, _ = make_staff("owner@example.com", "owner")
        c = signed_in_client(owner)
        self.set_tamil(c)
        r = c.get("/staff/")
        self.assertContains(r, '<html lang="en">')
        self.assertContains(r, "Staff - NilamTech")
        self.assertNotContains(r, "lang-switch")


class AssistantLocalisationTests(LocalisationTestMixin, ChatbotFixtureMixin, TestCase):
    def test_assistant_page_is_tamil(self):
        self.set_tamil()
        r = self.client.get("/assistant/")
        self.assertContains(r, '<html lang="ta">')
        self.assertContains(r, "உதவியாளர்")
        self.assertContains(r, "உங்கள் உரையாடலைச் சேமிக்காது")

    def test_ajax_reply_follows_site_language_not_question_language(self):
        self.set_tamil()
        r = self.client.post("/assistant/", {"message": "best crops in Salem on red soil"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertRegex(data["reply"], r"[\u0b80-\u0bff]")
        self.assertNotIn("not guarantees", data["reply"])
        self.assertTrue(any("\u0b80" <= s[0] <= "\u0bff" for s in data["suggestions"]))
        self.assertEqual(data["links"][0]["label"], "முழுப் பரிந்துரைகளையும் காண்க")

    def test_plain_post_in_tamil_uses_tamil_reply_and_labels(self):
        self.set_tamil()
        r = self.client.post("/assistant/", {"message": "how to register"})
        self.assertContains(r, '<html lang="ta">')
        self.assertContains(r, "பதிவு இலவசம்")
        self.assertContains(r, "SMS தகவலுக்குப் பதிவு செய்க")

    def test_english_site_keeps_english_assistant_reply(self):
        r = self.client.post("/assistant/", {"message": "how to register"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        data = r.json()
        self.assertIn("register once at /register/", data["reply"])

    @override_settings(RATE_LIMITS={"assistant": (1, 60)})
    def test_rate_limit_text_is_tamil(self):
        ratelimit.reset("assistant")
        self.set_tamil()
        self.client.post("/assistant/", {"message": "hello"},
                         HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        r = self.client.post("/assistant/", {"message": "hello"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.status_code, 429)
        self.assertRegex(r.json()["reply"], r"[\u0b80-\u0bff]")
        ratelimit.reset("assistant")


class LocalizeHelperTests(TestCase):
    def test_tr_translates_only_in_tamil(self):
        self.assertEqual(localize.tr("Enter your name.", "en"), "Enter your name.")
        self.assertEqual(localize.tr("Enter your name.", "ta"), "உங்கள் பெயரை உள்ளிடவும்.")

    def test_unknown_technical_terms_are_left_alone(self):
        self.assertEqual(localize.translate_core("ARIMA"), "ARIMA")
        self.assertEqual(localize.translate_core("Auto-Regressive + Integrated + Moving Average = ARIMA."),
                         "Auto-Regressive + Integrated + Moving Average = ARIMA.")
