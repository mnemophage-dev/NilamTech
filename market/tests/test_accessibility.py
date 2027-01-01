from django.contrib.staticfiles import finders
from django.test import TestCase

from market.models import Crop
from market.tests.utils import make_staff, signed_in_client


class DisplayOptionsTests(TestCase):
    def test_every_public_page_has_display_option_controls(self):
        for url in ("/", "/how-it-works/", "/register/", "/account/", "/terms/", "/assistant/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertContains(r, 'aria-label="Display options"', msg_prefix=url)
            self.assertContains(r, "data-theme-toggle", msg_prefix=url)
            self.assertContains(r, "data-contrast-toggle", msg_prefix=url)
            self.assertContains(r, 'data-textsize="up"', msg_prefix=url)   # text-size controls still there

    def test_controls_are_buttons_with_a_pressed_state(self):
        html = self.client.get("/").content.decode()
        for attr in ("data-theme-toggle", "data-contrast-toggle"):
            i = html.index(attr)
            start = html.rfind("<button", 0, i)
            tag = html[start:html.index(">", i) + 1]
            self.assertIn('type="button"', tag, attr)
            self.assertIn('aria-pressed="false"', tag, attr)

    def test_prepaint_script_reads_saved_preferences_and_system_settings(self):
        r = self.client.get("/")
        self.assertContains(r, "localStorage.getItem")
        for token in ("nt-theme", "nt-contrast", "prefers-color-scheme: dark", "prefers-contrast: more"):
            self.assertContains(r, token)

    def test_document_landmarks_skip_link_and_language(self):
        r = self.client.get("/")
        self.assertContains(r, 'class="skip-link" href="#main-content"')
        self.assertContains(r, '<main id="main-content">')
        self.assertContains(r, '<html lang="en">')
        self.assertContains(r, '<span lang="ta">')

    def test_tamil_crop_name_is_marked_as_tamil(self):
        Crop.objects.create(name="Ragi(Finger Millet)", display_name="Ragi (Finger Millet)",
                            display_name_ta="\u0b95\u0bc7\u0bb4\u0bcd\u0bb5\u0bb0\u0b95\u0bc1",
                            avg_growth_days=110, is_forecastable=True)
        r = self.client.get("/")
        self.assertContains(r, '<p class="ta" lang="ta">\u0b95\u0bc7\u0bb4\u0bcd\u0bb5\u0bb0\u0b95\u0bc1</p>')

    def test_staff_pages_keep_display_options_but_hide_the_public_chat_widget(self):
        owner, _ = make_staff("owner@example.com", "owner")
        c = signed_in_client(owner)
        r = c.get("/staff/")
        self.assertContains(r, "data-theme-toggle")
        self.assertNotContains(r, "data-chat-form")


class StylesheetAndScriptTests(TestCase):
    def _asset(self, name):
        path = finders.find(name)
        self.assertIsNotNone(path, name)
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def test_dark_and_high_contrast_themes_are_defined(self):
        css = self._asset("market/style.css")
        for marker in ('html[data-theme="dark"]', 'html[data-contrast="high"]',
                       'html[data-contrast="high"][data-theme="dark"]'):
            self.assertIn(marker, css)
        self.assertIn("prefers-reduced-motion: reduce", css)

    def test_high_contrast_does_not_rely_on_colour_alone(self):
        css = self._asset("market/style.css")
        # links underlined, distinct border styles for state, focus ring, and dark variant overrides
        for token in ("text-decoration: underline !important", "border-style: dashed",
                      ":focus-visible", "html[data-contrast=\"high\"][data-theme=\"dark\"] .btn:hover"):
            self.assertIn(token, css)

    def test_script_wires_all_display_controls(self):
        js = self._asset("market/app.js")
        for token in ("data-theme-toggle", "data-contrast-toggle", "nt-theme", "nt-contrast"):
            self.assertIn(token, js)

    def test_no_js_registration_wizard_hides_js_only_buttons(self):
        css = self._asset("market/style.css")
        self.assertIn("html:not(.js) [data-next], html:not(.js) [data-prev] { display: none; }", css)
        r = self.client.get("/register/")
        self.assertContains(r, "<noscript>")
        self.assertContains(r, "data-next")
