"""Session tests use actual HTTP validation with retrieval and Ollama mocked."""
import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from api.main import app
from rag import answer_service, context_builder, session_dialogue
from rag.session_store import SessionBusy, SessionCapacity, SessionExpired, SessionStore
from rag.test_conversation_offline import EMPTY, PACKAGE, SOURCE


class SessionTests(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(app)
        self.dialogue = self.enterContext(patch.object(session_dialogue, "chat_for_session"))
        self.context = self.enterContext(patch.object(answer_service, "build_context", return_value=EMPTY))
        self.answer = self.enterContext(patch.object(answer_service, "chat_with_evidence",
            return_value=("Tài liệu trình bày hai nhóm [SOURCE-1].", "model")))
        self.session_id = self.create()
        self.addCleanup(self.clear, self.session_id)

    def create(self):
        response = self.client.post("/rag/sessions")
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()["session_id"]

    def clear(self, token):
        return self.client.delete("/rag/session", headers={"X-YHCT-Session": token})

    def ask(self, query, **options):
        return self.client.post("/rag/answer", json={"query": query, "session_id": self.session_id, **options})

    def plan(self, query, topic="mất ngủ", action="new", **extra):
        self.dialogue.return_value = json.dumps({
            "intent": "search", "action": action, "query": query, "topic": topic, "conditions": [], **extra,
        }, ensure_ascii=False)

    def test_semantic_followup_runs_even_without_a_keyword(self):
        self.plan("Mất ngủ có những triệu chứng nào trong sách?")
        self.assertEqual(self.ask("Mất ngủ có những triệu chứng nào trong sách?").status_code, 200)
        resolved = "Những dấu hiệu thường gặp của mất ngủ ở người cao tuổi là gì?"
        self.plan(resolved, action="correction", conditions=["người cao tuổi"])
        self.assertEqual(self.ask("Chỉ tính người cao tuổi nhé.").json()["status"], "insufficient_context")
        self.assertEqual(self.context.call_args.kwargs["query_text"], resolved)
        self.assertEqual(self.dialogue.call_args.args[1]["active"]["topic"].casefold(), "mất ngủ")
        self.plan("Tóm tắt dấu hiệu mất ngủ theo gạch đầu dòng.", action="follow_up")
        reply = self.ask("Gạch đầu dòng giúp mình.").json()
        self.assertEqual(self.dialogue.call_args.args[1]["active"]["conditions"], ["người cao tuổi"])
        self.assertEqual(reply["conversation"]["conditions"], ["người cao tuổi"])
        self.assertIn("người cao tuổi", self.context.call_args.kwargs["query_text"])
        self.assertEqual(self.context.call_args.kwargs["evidence_terms"], ("mất ngủ", "người cao tuổi"))

    def test_clarification_and_return_to_older_source(self):
        self.context.return_value = PACKAGE
        self.plan("Mất ngủ có những dấu hiệu nào trong sách?")
        self.assertEqual(self.ask("Mất ngủ có những dấu hiệu nào trong sách?").json()["status"], "answered")
        self.context.return_value = EMPTY
        self.plan("Triệu chứng đau đầu là gì?", topic="đau đầu")
        self.ask("Triệu chứng đau đầu là gì?")
        self.dialogue.return_value = '{"intent":"clarify","clarification":"Bạn muốn xem nguồn của chủ đề nào?"}'
        self.assertEqual(self.ask("Nguồn đâu?").json()["status"], "needs_clarification")
        self.plan("Nguồn về mất ngủ nằm ở trang nào?", action="source",
                  source={"turn": 1, "label": "SOURCE-1"})
        self.ask("Quay lại chủ đề đầu tiên.")
        payload = self.dialogue.call_args.args[1]
        self.assertEqual(payload["pending"]["question"], "Bạn muốn xem nguồn của chủ đề nào?")
        self.assertEqual(self.context.call_args.kwargs["passage_id"], SOURCE["passage_id"])
        self.assertEqual(self.context.call_args.kwargs["version"], SOURCE["version"])
        self.context.reset_mock()
        self.assertEqual(self.ask("Quay lại nguồn đầu tiên.", document_ids=["SRC-06"]).json()["status"],
                         "insufficient_context")
        self.context.assert_not_called()

    def test_missing_model_source_and_session_reset(self):
        self.plan("Nguồn đó ở trang nào?", action="source", source={"turn": 9, "label": "SOURCE-1"})
        r = self.ask("Nguồn đó ở trang nào?")
        self.assertEqual(r.json()["status"], "needs_clarification")
        self.context.assert_not_called()
        self.assertEqual(self.clear(self.session_id).status_code, 204)
        self.assertEqual(self.ask("Vậy còn triệu chứng?").status_code, 410)
        self.assertEqual(self.dialogue.call_count, 1)

    def test_sessions_are_isolated_and_history_cannot_inject_state(self):
        self.plan("Mất ngủ có những dấu hiệu nào trong sách?")
        self.ask("Mất ngủ có những dấu hiệu nào trong sách?")
        other = self.create()
        self.addCleanup(self.clear, other)
        self.plan("Sách ghi những dấu hiệu nào của đau đầu?", topic="đau đầu")
        r = self.client.post("/rag/answer", json={"query":"Sách ghi những dấu hiệu nào của đau đầu?", "session_id":other})
        self.assertEqual(r.status_code, 200)
        self.assertIsNone(self.dialogue.call_args.args[1]["active"])
        self.assertEqual(self.ask("Câu hỏi mới", history=[]).status_code, 422)

    def test_invalid_plan_with_history_clarifies_without_retrieval(self):
        self.plan("Mất ngủ có những dấu hiệu nào trong sách?")
        self.ask("Mất ngủ có những dấu hiệu nào trong sách?")
        self.context.reset_mock()
        self.dialogue.return_value = "malformed"
        self.assertEqual(self.ask("Triển khai rõ ý thứ hai nha.").json()["status"], "needs_clarification")
        self.context.assert_not_called()


    def test_earlier_topic_survives_recent_window(self):
        self.plan("Mất ngủ ở người cao tuổi có đặc điểm gì?", conditions=["người cao tuổi"])
        self.ask("Mất ngủ ở người cao tuổi có đặc điểm gì?")
        for index in range(12):
            question = f"Tài liệu mô tả chủ đề số {index}?"
            self.plan(question, topic=f"chủ đề số {index}")
            self.ask(question)
        self.plan("Tài liệu nói gì về mất ngủ?", action="return")
        reply = self.ask("Quay lại chủ đề ban đầu.").json()
        self.assertEqual(reply["conversation"]["conditions"], ["người cao tuổi"])
        self.assertIn("người cao tuổi", self.context.call_args.kwargs["query_text"])
        self.assertIn(1, [entry["turn"] for entry in self.dialogue.call_args.args[1]["archive"]])

    def test_explicit_switch_and_restriction_do_not_inherit_irrelevant_context(self):
        self.plan("Triệu chứng của ho do ngoại cảm là gì?", topic="ho do ngoại cảm")
        self.ask("Triệu chứng của ho do ngoại cảm là gì?")
        self.dialogue.return_value = "malformed"
        limited = self.ask("Chỉ lấy phần phong nhiệt nhé.").json()["conversation"]
        self.assertEqual(limited["action"], "correction")
        self.assertEqual(limited["conditions"], ["phong nhiệt"])
        self.assertIn("Triệu chứng", limited["search_query"])
        switched = self.ask("Tài liệu mô tả mất ngủ như thế nào?").json()["conversation"]
        self.assertEqual((switched["action"], switched["topic"], switched["conditions"]), ("new", "mất ngủ", []))
        self.dialogue.assert_not_called()

    def test_subject_reference_preserves_constraints_when_model_labels_it_new(self):
        self.plan("Triệu chứng ho do ngoại cảm thể phong nhiệt?", topic="ho do ngoại cảm",
                  conditions=["phong nhiệt"])
        self.ask("Triệu chứng ho do ngoại cảm thể phong nhiệt?")
        self.plan("Thuốc điều trị bệnh ho do ngoại cảm?", topic="thuốc điều trị bệnh ho do ngoại cảm")
        reply = self.ask("thuốc điều trị bệnh này").json()["conversation"]
        self.assertEqual((reply["action"], reply["topic"], reply["conditions"]),
                         ("follow_up", "ho do ngoại cảm", ["phong nhiệt"]))
        self.assertIn("phong nhiệt", reply["search_query"])

    def test_unsolicited_dosage_is_repaired(self):
        self.context.return_value = PACKAGE
        self.answer.side_effect = [
            ("Tài liệu mô tả hai nhóm và ghi số lượng 20g [SOURCE-1].", "model"),
            ("Tài liệu mô tả hai nhóm [SOURCE-1].", "model"),
        ]
        r = self.ask("Tài liệu mô tả mất ngủ như thế nào?").json()
        self.assertEqual(r["status"], "answered")
        self.assertEqual(r["generation_attempts"], 2)
        self.assertNotIn("20g", r["answer"])

    def test_blocks_trailing_claims_after_last_citation(self):
        self.context.return_value = PACKAGE
        self.answer.return_value = ("Tài liệu chia hai nhóm [SOURCE-1]. Mô tả thêm một nhận định.", "model")
        self.plan("Mất ngủ có những dấu hiệu nào trong sách?")
        r = self.ask("Mất ngủ có những dấu hiệu nào trong sách?").json()
        self.assertEqual(r["status"], "needs_review")
        self.assertEqual(r["sources"], [])
        self.assertIn("uncited_trailing_content", r["answer_guard_issues"])

    def test_fresh_session_does_not_invent_topic_for_bare_facet(self):
        self.plan("Triệu chứng mất ngủ là gì?")
        self.assertEqual(self.ask("Còn triệu chứng thì sao?").json()["status"], "needs_clarification")
        self.dialogue.assert_not_called()
        self.context.assert_not_called()


class StoreTests(unittest.TestCase):
    def test_expiry_and_busy_lease_and_clear(self):
        clock = [0]
        store = SessionStore(capacity=1, ttl=60, clock=lambda: clock[0])
        token = store.create()
        with store.use(token):
            with self.assertRaises(SessionBusy), store.use(token):
                self.fail("Concurrent lease unexpectedly acquired")
            with self.assertRaises(SessionCapacity):
                store.create()
            store.clear(token)
        with self.assertRaises(SessionExpired), store.use(token):
            self.fail("Cleared session unexpectedly restored")
        token = store.create()
        clock[0] = 61
        with self.assertRaises(SessionExpired), store.use(token):
            self.fail("Expired session unexpectedly acquired")


class EvidenceTests(unittest.TestCase):
    def test_topic_and_condition_break_retrieval_order(self):
        source = PACKAGE["sources"][0]
        candidates = [
            {**source, "rank": 1, "chunk_text": "Đoạn nói về bệnh khác.", "passage_id": "PSG-other"},
            {**source, "rank": 2, "chunk_text": "Ho do ngoại cảm thể phong hàn.", "passage_id": "PSG-cold"},
            {**source, "rank": 3, "chunk_text": "Ho do ngoại cảm thể phong nhiệt.", "passage_id": "PSG-heat"},
        ]
        with patch.object(context_builder, "search_chunks", return_value=candidates) as retrieval:
            result = context_builder.build_context(
                "Ho do ngoại cảm thể phong nhiệt", top_k=1, document_id="SRC-05",
                evidence_terms=("ho do ngoại cảm", "phong nhiệt"),
            )
        self.assertEqual(retrieval.call_args.kwargs["document_id"], "SRC-05")
        self.assertEqual(result["sources"][0]["passage_id"], "PSG-heat")
        self.assertEqual(result["sources"][0]["source_label"], "SOURCE-1")
