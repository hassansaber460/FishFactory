"""Regression tests for FishFactory AI Assistant intent classification (do not auto-run)."""

from django.contrib.auth import get_user_model
from django.test import TestCase

from assistant.services.intent import classify_intent
from assistant.services.nlu import analyze_message


class AssistantIntentRegressionTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="ai_tester",
            full_name="مختبر المساعد",
            password="pass12345",
            is_staff=True,
        )

    def _classify(self, text: str) -> dict:
        nlu = analyze_message(text, prev_context={})
        return classify_intent(nlu, prev_context={}, user=self.user)

    def test_receiving_batch_intents_are_distinct(self):
        self.assertEqual(self._classify("عاوز أسجل دفعة استلام جديدة")["intent"], "CREATE_ACTION")
        self.assertEqual(self._classify("سجل استلام جديد")["intent"], "CREATE_ACTION")
        self.assertEqual(self._classify("كام دفعة استلام عندنا؟")["intent"], "DB_QUERY")
        self.assertEqual(self._classify("كم عدد دفعات الاستلام؟")["intent"], "DB_QUERY")
        self.assertEqual(self._classify("إزاي أسجل دفعة استلام؟")["intent"], "SYSTEM_GUIDE")
        self.assertEqual(self._classify("افتح صفحة الاستلام")["intent"], "NAVIGATION_REQUEST")
        self.assertEqual(self._classify("عاوز أشوف آخر دفعة استلام")["intent"], "DB_QUERY")
        self.assertEqual(self._classify("عاوز أعدل بيانات دفعة استلام")["intent"], "UPDATE_ACTION")
        self.assertEqual(self._classify("احذف دفعة الاستلام")["intent"], "DELETE_ACTION")

    def test_english_action_intents(self):
        self.assertEqual(self._classify("I want to create a new receiving batch")["intent"], "CREATE_ACTION")
        self.assertEqual(self._classify("Open the receiving page")["intent"], "NAVIGATION_REQUEST")
        self.assertEqual(self._classify("How do I register a new supplier?")["intent"], "SYSTEM_GUIDE")
        self.assertEqual(self._classify("How many employees do we have?")["intent"], "DB_QUERY")

    def test_ambiguity_and_clarification_resolution(self):
        from assistant.services.ambiguity import detect_ambiguity, resolve_pending_clarification

        nlu1 = analyze_message("عرض فواتير الحجز.", prev_context={})
        amb = detect_ambiguity(nlu1)
        self.assertIsNotNone(amb)
        self.assertEqual(amb["topic"], "reservation_vs_proforma")

        nlu2 = analyze_message("أقصد حجز كمية سمك لعميل.", prev_context={"pending_clarification": amb})
        chosen = resolve_pending_clarification(nlu2, amb)
        self.assertIsNotNone(chosen)
        self.assertEqual(chosen["id"], "stock_reservation")

        for reply_text in (
            "حجوزات كميات/بالتات السمك للعملاء",
            "الأول",
            "أيوه، حجز الكميات",
            "حجز البالتات للعملاء",
            "أقصد حجز السمك قبل الصرف",
        ):
            r_nlu = analyze_message(reply_text, prev_context={"pending_clarification": amb})
            r_chosen = resolve_pending_clarification(r_nlu, amb)
            self.assertIsNotNone(r_chosen, f"Failed to resolve: {reply_text}")
            self.assertEqual(r_chosen["id"], "stock_reservation", f"Wrong option for: {reply_text}")

        nlu_inv = analyze_message("فواتير", prev_context={})
        amb_inv = detect_ambiguity(nlu_inv)
        self.assertIsNotNone(amb_inv)
        self.assertEqual(amb_inv["topic"], "invoice_type_disambiguation")
