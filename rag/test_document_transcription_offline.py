import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from rag import answer_service, session_dialogue

QUESTION = "thuốc điều trị phong hàn của ho do ngoại cảm"
SOURCE = {
    "source_label": "SOURCE-1", "document_id": "SRC-05", "version": "v1.0",
    "manifest_id": "MF-0006", "passage_id": "PSG-b5d6d36f7fb879295fe90857",
    "page_or_section": "trang 442", "file_name": "SRC-05_BG-YHCT-Tap1_2005.pdf",
    "chunk_id": "CHK-test", "score": 0.8,
}
PACKAGE = {"query": QUESTION, "context": "[SOURCE-1]\nContent:\nOCR ghi Gừng tươi 82g.",
           "sources": [SOURCE], "result_count": 1}


class DocumentTranscriptionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.context = self.enterContext(patch.object(answer_service, "build_context", return_value=PACKAGE))
        self.llm = self.enterContext(patch.object(answer_service, "chat_with_evidence",
            return_value=("Mục tài liệu có nội dung [SOURCE-1].", "model")))

    def post(self, query, **options):
        r = self.client.post("/rag/answer", json={"query": query, **options})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def test_uses_exact_transcription_and_source_instead_of_ocr_amount(self):
        with patch("rag.document_transcription.source_is_current", return_value=True):
            data = self.post("Cho tôi biết " + QUESTION)
        self.assertEqual(data["status"], "answered")
        for expected in ("Lá tử tô — 20 g", "Gừng tươi — 8 g", "Kinh giới — 8 g",
                         "Lá xương sông — 12 g", "Lá hẹ — 12 g"):
            self.assertIn(expected, data["answer"])
        self.assertNotIn("82", data["answer"])
        self.assertEqual(data["sources"][0]["page_or_section"], "trang 442")
        self.assertEqual(data["citations"], ["SOURCE-1"])
        self.assertFalse(data["medical_verified"])
        self.assertEqual(self.context.call_args.kwargs["passage_id"], SOURCE["passage_id"])
        self.llm.assert_not_called()

    def test_excluded_source_is_not_replaced_by_unrelated_answer(self):
        data = self.post(QUESTION, document_ids=["SRC-06"])
        self.assertEqual(data["status"], "insufficient_context")
        self.assertEqual(data["sources"], [])
        self.context.assert_not_called()
        self.llm.assert_not_called()

    def test_stale_pdf_and_wrong_source_fail_closed(self):
        with patch("rag.document_transcription.source_is_current", return_value=False):
            self.assertEqual(self.post(QUESTION)["status"], "insufficient_context")
        self.context.return_value = {**PACKAGE, "sources": [{**SOURCE, "page_or_section": "trang 209"}]}
        with patch("rag.document_transcription.source_is_current", return_value=True):
            self.assertEqual(self.post(QUESTION)["status"], "insufficient_context")
        self.llm.assert_not_called()

    def test_personal_request_does_not_return_recipe(self):
        data = self.post("Tôi bị ho do ngoại cảm phong hàn, uống thuốc gì?")
        self.assertEqual(data["status"], "insufficient_context")
        self.assertNotIn("20 g", data["answer"])
        self.context.assert_not_called()
        self.llm.assert_not_called()

    def test_textual_source_conflict_respects_explicit_page(self):
        data = self.post(f"{QUESTION} theo trang PDF 209")
        self.assertEqual(data["status"], "insufficient_context")
        self.context.assert_not_called()
        self.llm.assert_not_called()

    def test_personal_context_is_preserved_in_short_followup(self):
        history = [{"role": "user", "content": "Tôi bị ho do ngoại cảm phong hàn, đang hỏi cho mình."}]
        data = self.post("thuốc điều trị", history=history)
        self.assertEqual(data["status"], "insufficient_context")
        self.assertIn("một người cụ thể", data["answer"])
        self.llm.assert_not_called()

    def test_other_pattern_does_not_use_cold_pattern_transcription(self):
        from rag.treatment_lookup import Edition, build_index

        edition = Edition("SRC-05", "v1.0", "MF-0006", "test.pdf", "a" * 64)
        index = build_index([(edition, "trang 442", "HO\nI. ĐỊNH NGHĨA\nII. THỂ BỆNH\n"
                             "1. Ho do ngoại cảm\n1.1. Phong nhiệt\na) Triệu chứng:\n"
                             "b) Điều trị:\nThuốc:\nCúc hoa 8g\nChâm cứu:\n")])
        with (patch("rag.treatment_lookup.load_index", return_value=index),
              patch("rag.treatment_lookup.registered_editions", return_value={edition}),
              patch("rag.treatment_lookup.native_text", return_value="")):
            data = self.post("Thuốc điều trị phong nhiệt của ho do ngoại cảm?")
        self.assertEqual(data["status"], "answered")
        self.assertIn("Cúc hoa", data["answer"])
        self.assertNotIn("Lá tử tô", data["answer"])
        self.llm.assert_not_called()

    def test_session_followup_keeps_pattern(self):
        token = self.client.post("/rag/sessions").json()["session_id"]
        self.addCleanup(self.client.delete, "/rag/session", headers={"X-YHCT-Session": token})
        with patch.object(session_dialogue, "chat_for_session", side_effect=AssertionError("No rewrite needed")), \
                patch("rag.document_transcription.source_is_current", return_value=True):
            self.post("phong hàn ho do ngoại cảm", session_id=token)
            data = self.post("thuốc điều trị", session_id=token)
        self.assertEqual(data["status"], "answered")
        self.assertIn("Gừng tươi — 8 g", data["answer"])
        self.assertIn("phong hàn", data["conversation"]["search_query"].lower())
        self.assertEqual(self.llm.call_count, 1)

    def test_topic_switch_and_ingredient_membership_use_selected_pattern(self):
        from rag.treatment_lookup import Edition, build_index

        edition = Edition("SRC-05", "v1.0", "MF-test", "fixture.pdf", "a" * 64)
        index = build_index([(edition, "trang 442", "HO\nI. ĐỊNH NGHĨA\nII. THỂ BỆNH\n"
                             "1. Ho do ngoại cảm\n1.1. Phong hàn\na) Triệu chứng:\n"
                             "Sợ lạnh.\nMẤT NGỦ\nI. ĐỊNH NGHĨA VÀ NGUYÊN NHÂN\n")])
        token = self.client.post("/rag/sessions").json()["session_id"]
        self.addCleanup(self.client.delete, "/rag/session", headers={"X-YHCT-Session": token})
        with (
            patch.object(session_dialogue, "chat_for_session", return_value='{"intent":"clarify","clarification":"Bạn muốn hỏi bệnh nào?"}'),
            patch("rag.document_transcription.source_is_current", return_value=True),
            patch("rag.treatment_lookup.load_index", return_value=index),
        ):
            self.post("Tôi đang nói về bệnh phong hàn ho do ngoại cảm", session_id=token)
            exact = "phong hàn do ho do ngoại cảm có uống nhân sâm được không?"
            for options in ({"session_id": token}, {}):
                with self.subTest(options=options):
                    ginseng = self.post(exact, **options)
                    self.assertEqual(ginseng.get("ingredient_match"), "absent", ginseng)
                    self.assertIn("nhân sâm", ginseng["answer"])
                    self.assertIn("Lá tử tô", ginseng["answer"])
                    self.assertNotIn("20 g", ginseng["answer"])
                    self.assertEqual(ginseng["sources"][0]["page_or_section"], "trang 442")
            absent = self.post("Trong phong hàn có thể uống bạc hà được không?", session_id=token)
            self.assertEqual(absent.get("ingredient_match"), "absent", absent)
            self.assertIn("Lá tử tô", absent["answer"])
            self.assertNotIn("20 g", absent["answer"])
            present = self.post("Bài thuốc đó có gừng tươi không?", session_id=token)
            self.assertEqual(present.get("ingredient_match"), "present")
            leaf = self.post("Bài thuốc đó có tử tô không?", session_id=token)
            self.assertEqual(leaf.get("ingredient_match"), "present")
            self.assertIn("Lá tử tô", leaf["answer"])
            switch = self.post("Tôi chuyển sang mất ngủ", session_id=token)
            self.assertEqual(switch["conversation"]["topic"].casefold(), "mất ngủ")
            self.assertEqual(switch["conversation"]["conditions"], [])
