from datetime import date
from urllib.parse import quote

from django.test import TestCase

from market import chatbot
from market.models import Crop, CropSeason, CropSoil, Forecast, ForecastRun, Recommendation


class ChatbotFixtureMixin:
    @classmethod
    def setUpTestData(cls):
        cls.ragi = Crop.objects.create(name="Ragi(Finger Millet)", display_name="Ragi (Finger Millet)",
                                       avg_growth_days=110, is_forecastable=True)
        cls.maize = Crop.objects.create(name="Maize", display_name="Maize", avg_growth_days=100,
                                        is_forecastable=True)
        CropSeason.objects.create(crop=cls.ragi, name="Rabi", sow_start_month=9, sow_end_month=11)
        CropSoil.objects.create(crop=cls.ragi, soil="red", fit="best")
        CropSoil.objects.create(crop=cls.maize, soil="red", fit="poor")
        cls.forecast_run = ForecastRun.objects.create(data_through=date(2026, 11, 1), horizon_months=12)
        cls.rec = Recommendation.objects.create(
            run=cls.forecast_run, crop=cls.ragi, district="Salem", rank=1, season="Rabi",
            sow_month=date(2026, 12, 1), harvest_month=date(2027, 3, 1),
            expected_price=3400, baseline_price=3090, gain_pct=10.0)
        cls.state_rec = Recommendation.objects.create(
            run=cls.forecast_run, crop=cls.maize, district="", rank=1, season="Rabi",
            sow_month=date(2026, 12, 1), harvest_month=date(2027, 3, 1),
            expected_price=2300, baseline_price=2100, gain_pct=9.5)
        for crop in (cls.ragi, cls.maize):
            for district in ("Salem", ""):
                Forecast.objects.create(
                    run=cls.forecast_run, crop=crop, district=district, metric=Forecast.Metric.PRICE,
                    target_month=date(2027, 3, 1), value=3000, lower=2800, upper=3200,
                    arima_order="(1,0,1)", aic=100, backtest_mape=12)


class RuleEngineTests(ChatbotFixtureMixin, TestCase):
    def test_greeting_and_empty_question_return_welcome(self):
        for question in ("", "   ", "Hi", "Hello there", "vanakkam"):
            r = chatbot.answer(question)
            self.assertEqual(r["intent"], "welcome")
            self.assertIn("fixed rules", r["reply"])
            self.assertTrue(r["suggestions"])

    def test_picks_by_district_and_soil_use_live_forecast(self):
        r = chatbot.answer("Best crops in Salem on red soil?")
        self.assertEqual(r["intent"], "picks")
        reply = r["reply"]
        self.assertIn("Ragi (Finger Millet)", reply)
        self.assertIn("3,400", reply)
        self.assertIn("+10%", reply)
        self.assertIn("best fit for red soil", reply)
        self.assertNotIn("Maize", reply)        # poorly suited to red soil, so excluded
        self.assertIn("not guarantees", reply)
        self.assertEqual(r["links"][0]["url"], "/?district=Salem&soil=red#forecasts")
        self.assertIn("Best crops for my district", [s for s in chatbot.DEFAULT_SUGGESTIONS] + r["suggestions"])

    def test_picks_fall_back_to_statewide_when_district_has_no_forecast(self):
        r = chatbot.answer("Which crop should I plant in Madurai?")
        self.assertEqual(r["intent"], "picks")
        self.assertIn("Madurai does not have enough local market history", r["reply"])
        self.assertIn("Maize", r["reply"])
        self.assertIn("/?district=Madurai#forecasts", r["links"][0]["url"])

    def test_picks_without_any_forecast_run(self):
        ForecastRun.objects.all().delete()
        r = chatbot.answer("What should I sow now?")
        self.assertEqual(r["intent"], "picks_empty")
        self.assertIn("not been published yet", r["reply"])

    def test_crop_info_returns_growing_time_seasons_and_soils(self):
        r = chatbot.answer("Tell me about ragi")
        self.assertEqual(r["intent"], "crop")
        self.assertIn("Ragi (Finger Millet)", r["reply"])
        self.assertIn("110 days", r["reply"])
        self.assertIn("Rabi (Sep-Nov)", r["reply"])
        self.assertIn("best on red soil", r["reply"].lower())
        self.assertEqual(r["links"][0]["url"], "/#crops")

    def test_covered_crops_lists_forecastable_crops(self):
        r = chatbot.answer("What crops do you cover?")
        self.assertEqual(r["intent"], "crops")
        self.assertIn("Ragi (Finger Millet)", r["reply"])
        self.assertIn("Maize", r["reply"])

    def test_register_and_privacy_answers(self):
        r = chatbot.answer("How do I get SMS alerts?")
        self.assertEqual(r["intent"], "register")
        self.assertIn("/register/", r["reply"])
        self.assertEqual(r["links"][0]["url"], "/register/")

        for question in ("How do I stop SMS?", "Please delete my data", "unsubscribe"):
            r = chatbot.answer(question)
            self.assertEqual(r["intent"], "privacy", question)
            self.assertIn("50 days", r["reply"])
            self.assertIn("verify", r["reply"])
            self.assertIn("/account/", r["reply"])        # self-service form
            self.assertNotIn("/staff/", r["reply"])       # no admin links exposed to the public
            self.assertIn("/account/", [link["url"] for link in r["links"]])

        r = chatbot.answer("Thanks!")
        self.assertEqual(r["intent"], "thanks")

    def test_how_it_works_explains_arima_and_limits(self):
        r = chatbot.answer("How does the forecast work?")
        self.assertEqual(r["intent"], "how_it_works")
        self.assertIn("ARIMA", r["reply"])
        self.assertIn("not guarantees", r["reply"])
        urls = [link["url"] for link in r["links"]]
        self.assertIn("/how-it-works/", urls)
        self.assertIn("/how-it-works/#limits", urls)

    def test_unknown_question_gets_fallback_and_long_input_is_rejected(self):
        r = chatbot.answer("What will the weather be tomorrow?")
        self.assertEqual(r["intent"], "fallback")
        self.assertIn("did not understand", r["reply"])
        self.assertTrue(r["suggestions"])
        r = chatbot.answer("x" * 501)
        self.assertEqual(r["intent"], "too_long")

    def test_assistant_never_writes_to_the_database(self):
        before = (Crop.objects.count(), CropSeason.objects.count(), CropSoil.objects.count(),
                  ForecastRun.objects.count(), Recommendation.objects.count())
        for question in ("Tell me about ragi", "Best crops in Salem on red soil", "How do I get SMS alerts?",
                         "delete my data", "nonsense question"):
            chatbot.answer(question)
        after = (Crop.objects.count(), CropSeason.objects.count(), CropSoil.objects.count(),
                 ForecastRun.objects.count(), Recommendation.objects.count())
        self.assertEqual(before, after)


class RegistrationHelpTests(ChatbotFixtureMixin, TestCase):
    def test_short_keyword_triggers_help_and_registration(self):
        r = chatbot.answer("help")
        self.assertEqual(r["intent"], "help")
        self.assertIn("Registration", r["reply"])
        for question in ("how register", "how to register", "register", "sign up", "steps"):
            r = chatbot.answer(question)
            self.assertEqual(r["intent"], "register", question)
            self.assertIn("/register/", r["reply"])
            self.assertLess(len(r["reply"].splitlines()), 7)

    def test_every_registration_field_has_a_short_answer(self):
        cases = {
            "What is the phone number format?": ("register_phone", "10-digit"),
            "Which district do I choose?": ("register_district", "Tamil Nadu"),
            "Is village required?": ("register_village", "optional"),
            "How much land should I enter?": ("register_land", "acres"),
            "Which soil type?": ("register_soil", "Not sure"),
            "What water source?": ("register_irrigation", "water source"),
            "Which crops should I tick?": ("register_crops", "optional"),
            "What do the terms checkboxes mean?": ("register_terms", "SMS alerts"),
            "Step 1": ("register_step1", "About you"),
            "Step 2": ("register_step2", "Your land"),
            "Step 3": ("register_step3", "Terms and consent"),
            "What happens after registering?": ("after_register", "confirmation"),
            "My number is already registered": ("account_edit", "NilamTech team"),
        }
        for question, (intent, text) in cases.items():
            r = chatbot.answer(question)
            self.assertEqual(r["intent"], intent, question)
            self.assertIn(text, r["reply"], question)
            self.assertLess(len(r["reply"].splitlines()), 7, question)   # short, not paragraphs

    def test_soil_and_crop_questions_still_go_to_the_right_intent(self):
        self.assertEqual(chatbot.answer("Which soil is best for ragi?")["intent"], "crop")
        self.assertEqual(chatbot.answer("What crops do you cover?")["intent"], "crops")

    def test_tamil_questions_get_tamil_answers(self):
        for question in ("எப்படி பதிவு செய்வது?", "மொபைல் எண்", "மாவட்டம்", "மண்", "உதவி"):
            r = chatbot.answer(question)
            self.assertRegex(r["reply"], r"[\u0b80-\u0bff]", question)
            self.assertLess(len(r["reply"].splitlines()), 8, question)
        self.assertEqual(chatbot.answer("எப்படி பதிவு செய்வது?")["intent"], "register")
        self.assertEqual(chatbot.answer("மொபைல் எண்")["intent"], "register_phone")
        self.assertEqual(chatbot.answer("உதவி")["intent"], "help")
        self.assertTrue(all("\u0b80" <= s[0] <= "\u0bff" for s in chatbot.answer("மண்")["suggestions"]))


class AssistantViewTests(ChatbotFixtureMixin, TestCase):
    def test_get_page_shows_welcome_form_and_quick_questions(self):
        r = self.client.get("/assistant/")
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Ask NilamTech")
        self.assertContains(r, "does not store your conversation")
        self.assertContains(r, "Best crops for my district")
        self.assertContains(r, 'name="csrfmiddlewaretoken"')
        self.assertContains(r, 'maxlength="500"')

    def test_get_with_question_renders_answer(self):
        r = self.client.get("/assistant/?q=" + quote("Best crops in Salem on red soil"))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Ragi (Finger Millet)")
        self.assertContains(r, "You asked:")

    def test_ajax_post_returns_json_for_widget(self):
        r = self.client.post("/assistant/", {"message": "Tell me about ragi"},
                             HTTP_X_REQUESTED_WITH="XMLHttpRequest")
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertEqual(set(data), {"reply", "intent", "suggestions", "links"})
        self.assertEqual(data["intent"], "crop")
        self.assertIn("110 days", data["reply"])
        self.assertIsInstance(data["links"], list)
        self.assertIsInstance(data["suggestions"], list)

    def test_plain_post_renders_page_with_answer(self):
        r = self.client.post("/assistant/", {"message": "How do I get SMS alerts?"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "register once at /register/")
        self.assertContains(r, 'value="How do I get SMS alerts?"')

    def test_plain_post_empty_message_returns_welcome(self):
        r = self.client.post("/assistant/", {"message": "  "})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "fixed rules")

    def test_every_public_page_has_the_chat_widget(self):
        for url in ("/", "/how-it-works/", "/register/", "/account/", "/terms/", "/assistant/"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertContains(r, "data-chat-form", msg_prefix=url)
            self.assertContains(r, "data-chat-open", msg_prefix=url)
