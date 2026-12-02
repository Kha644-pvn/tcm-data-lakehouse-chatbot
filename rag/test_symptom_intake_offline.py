import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from rag import answer_service, session_dialogue


SOURCE = {
    "source_label": "SOURCE-1", "document_id": "SRC-05", "version": "v1.0",
    "manifest_id": "MF-0006", "passage_id": "PSG-test", "page_or_section": "trang 442",
    "file_name": "book.pdf", "chunk_id": "CHK-test", "score": 0.8,
}
PACKAGE = {
    "query": "Nguyên nhân của ho do ngoại cảm là gì?",
    "context": "[SOURCE-1]\nContent:\nHo ngoại cảm được sách chia theo nguyên nhân phong hàn hoặc phong nhiệt.",
    "sources": [SOURCE], "result_count": 1,
}


class SymptomIntakeTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.enterContext(patch("rag.document_transcription.source_is_current", return_value=False))
        self.enterContext(patch("rag.symptom_reference.answer_facet", return_value=None))
        self.route_model = self.enterContext(patch.object(session_dialogue, "chat_for_session", return_value="{}"))
        self.retrieve = self.enterContext(patch.object(answer_service, "build_context", return_value=PACKAGE))
        self.evidence_model = self.enterContext(patch.object(answer_service, "chat_with_evidence", return_value=(
            "Tài liệu nêu phong hàn hoặc phong nhiệt [SOURCE-1].", "model",
        )))
        self.token = self.client.post("/rag/sessions").json()["session_id"]
        self.addCleanup(self.client.delete, "/rag/session", headers={"X-YHCT-Session": self.token})

    def ask(self, question, **options):
        response = self.client.post("/rag/answer", json={"query": question, "session_id": self.token, **options})
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def assert_intake(self, data, status):
        self.assertEqual(data["status"], status, data)
        self.assertEqual(data["answer_origin"], "symptom_intake")
        self.assertEqual(data["sources"], [])
        self.assertEqual(data["citations"], [])
        self.assertFalse(data["medical_verified"])
        self.retrieve.assert_not_called()
        self.evidence_model.assert_not_called()

    def test_lay_vietnamese_short_replies_fill_slots_without_guessing_a_disease(self):
        first = self.ask("Dạo này e cứ ho suốt, mệt nữa")
        self.assert_intake(first, "needs_clarification")
        self.assertIn("khi nào", first["answer"])
        second = self.ask("3 hôm rồi ạ")
        self.assert_intake(second, "needs_clarification")
        self.assertIn("ho khan hay có đờm", second["answer"])
        with patch("rag.document_transcription.source_is_current", return_value=False):
            third = self.ask("Ho khan, ko sốt")
        self.assert_intake(third, "insufficient_context")
        self.assertNotIn("Những gì bạn đã mô tả", third["answer"])
        self.assertIn("thăm khám", third["answer"])
        self.route_model.assert_not_called()

    def test_productive_cough_returns_document_comparison_and_no_personal_formula(self):
        from rag.document_transcription import PHONG_HAN

        first = self.ask("Dạo này tôi cảm thấy mệt mỏi trong người và hơi ho")
        self.assert_intake(first, "needs_clarification")
        second = self.ask("Tôi ho từ khoảng 1 tuần trước")
        self.assert_intake(second, "needs_clarification")

        def pinned_context(**options):
            inner = options["passage_id"] == "PSG-a9bc906e061a56304dbda777"
            return {
                "sources": [{
                    **SOURCE, "passage_id": options["passage_id"],
                    "file_name": PHONG_HAN.filename, "page_or_section": "trang 443" if inner else "trang 442",
                }],
            }

        self.retrieve.side_effect = pinned_context
        with patch("rag.document_transcription.source_is_current", return_value=True):
            result = self.ask("Ho có đờm")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["answer_origin"], "symptom_reference")
        self.assertFalse(result["medical_verified"])
        self.assertEqual([source["page_or_section"] for source in result["sources"]], ["trang 442", "trang 443"])
        self.assertIn("Phong hàn", result["answer"])
        self.assertIn("Phong nhiệt", result["answer"])
        self.assertIn("Tỳ dương hư", result["answer"])
        self.assertIn("màu đờm", result["answer"])
        self.assertNotIn("Những gì bạn đã mô tả", result["answer"])
        self.assertNotIn("Lá tử tô", result["answer"])
        self.evidence_model.assert_not_called()
        self.route_model.assert_not_called()

        with patch("rag.document_transcription.source_is_current", return_value=True):
            updated = self.ask("Đờm màu vàng, không sốt")
        self.assertEqual(updated["status"], "answered")
        self.assertNotIn("màu đờm", updated["answer"])
        self.assertNotIn("tình trạng sốt", updated["answer"])
        self.assertIn("cảm giác sợ lạnh", updated["answer"])

        self.retrieve.reset_mock()
        self.assert_intake(self.ask("Thuốc điều trị bệnh này"), "insufficient_context")

    def test_source_scope_prevents_filling_with_an_unrelated_passage(self):
        with patch("rag.document_transcription.source_is_current", return_value=True):
            result = self.ask("Tôi ho có đờm được một tuần", document_ids=["SRC-08"])
        self.assert_intake(result, "insufficient_context")
        self.assertNotIn("Phong hàn", result["answer"])

    def test_does_not_repeat_answered_or_unknown_questions(self):
        first = self.ask("Tui đau bụng âm ỉ từ tối qua")
        self.assert_intake(first, "needs_clarification")
        self.assertIn("vị trí", first["answer"])
        self.assertNotIn("khi nào", first["answer"])
        self.assert_intake(self.ask("Không nhớ"), "insufficient_context")
        self.route_model.assert_not_called()

    def test_urgent_symptoms_interrupt_an_in_progress_intake(self):
        self.assert_intake(self.ask("Mấy hôm nay mình ho"), "needs_clarification")
        reply = self.ask("Giờ thở không nổi, tức ngực quá")
        self.assert_intake(reply, "urgent_care")
        self.assertIn("115", reply["answer"])
        self.assertNotIn("?", reply["answer"])
        self.route_model.assert_not_called()

    def test_colloquial_sudden_neurological_signs_get_urgent_response(self):
        reply = self.ask("Bà em tự nhiên méo miệng, nói không rõ")
        self.assert_intake(reply, "urgent_care")
        self.assertIn("115", reply["answer"])
        self.route_model.assert_not_called()

    def test_negated_breathing_difficulty_does_not_trigger_urgent_message(self):
        reply = self.ask("Em ko khó thở, chỉ đau bụng")
        self.assert_intake(reply, "needs_clarification")
        self.assertIn("đau bụng", reply["answer"])

    def test_two_letter_symptom_is_a_valid_turn(self):
        reply = self.ask("ho")
        self.assert_intake(reply, "needs_clarification")
        self.assertIn("khi nào", reply["answer"])

    def test_small_personal_report_can_list_all_four_reviewed_cough_patterns(self):
        from rag.symptom_reference import INNER_COUGH, OUTER_COUGH
        from rag.document_transcription import PHONG_HAN

        self.retrieve.side_effect = lambda **query: {"sources": [{
            **ref.model_dump(), "file_name": PHONG_HAN.filename,
        } for ref in (OUTER_COUGH, INNER_COUGH) if ref.passage_id == query["passage_id"]]}
        with patch("rag.document_transcription.source_is_current", return_value=True):
            result = self.ask("Hôm nay tôi bị ho, đau đầu")
        self.assertEqual(result["status"], "answered")
        for name in ("Phong hàn", "Phong nhiệt", "Phế âm hư", "Tỳ dương hư", "thăm khám"):
            self.assertIn(name, result["answer"])
        self.assertFalse(result["medical_verified"])
        self.assertEqual(result["citations"], ["SOURCE-1", "SOURCE-2"])
        self.retrieve.reset_mock()
        self.assert_intake(self.ask("Thuốc điều trị"), "insufficient_context")

    def test_more_than_three_symptoms_keep_intake_and_personal_ingredient_request_stays_personal(self):
        with patch("rag.document_transcription.source_is_current", return_value=True):
            self.assert_intake(self.ask("Hôm nay tôi bị ho, đau đầu, đau họng và mệt"), "needs_clarification")
        self.assert_intake(self.ask("Tôi có thể uống bạc hà được không?"), "insufficient_context")
        self.assert_intake(self.ask("Tôi có uống nhân sâm được không?"), "insufficient_context")

    def test_explicit_reference_question_switches_out_of_intake_and_cites_document(self):
        self.assert_intake(self.ask("Em cứ thấy trong người khó chịu"), "needs_clarification")
        reply = self.ask("Nguyên nhân của ho do ngoại cảm là gì?")
        self.assertEqual(reply["status"], "answered")
        self.assertEqual(reply["citations"], ["SOURCE-1"])
        self.assertEqual(reply["conversation"]["topic"], "ho do ngoại cảm")
        self.route_model.assert_not_called()

    def test_stateless_history_supports_short_replies_without_rewriting_into_a_disease(self):
        response = self.client.post("/rag/answer", json={
            "query": "từ hôm qua",
            "history": [
                {"role": "user", "content": "Em bị ho, người mệt"},
                {"role": "assistant", "content": "Bạn bắt đầu ho từ khi nào?", "status": "needs_clarification"},
            ],
        })
        self.assertEqual(response.status_code, 200, response.text)
        self.assert_intake(response.json(), "needs_clarification")
        self.assertIn("ho khan hay có đờm", response.json()["answer"])

    def test_semantic_intake_route_cannot_get_a_diagnosis_from_model(self):
        self.route_model.return_value = '{"intent":"symptom_intake"}'
        reply = self.ask("Người cứ rũ ra, chẳng biết sao nữa.")
        self.assert_intake(reply, "needs_clarification")
        self.assertIn("khó chịu nhất", reply["answer"])

    def test_missing_topic_in_stateless_query_does_not_retrieve(self):
        data = self.client.post("/rag/answer", json={"query": "Triệu chứng là gì?"}).json()
        self.assertEqual(data["status"], "needs_clarification")
        self.retrieve.assert_not_called()
