"""Offline consistency tests; no FastAPI, Qdrant or Ollama required."""
import unittest
from unittest.mock import patch

from rag import answer_service as svc
from rag.answer_quality import classify_answer_consistency

SOURCES = [
    {"source_label": "SOURCE-1", "document_id": "SRC-05", "page_or_section": "trang 453"},
    {"source_label": "SOURCE-2", "document_id": "SRC-05", "page_or_section": "trang 175"},
]
PKG = {
    "query": "Ỉa chảy cấp tính có mấy loại?",
    "result_count": 2,
    "context": "[SOURCE-1]\nContent:\nCó 2 loại: do hàn thấp, do thấp nhiệt.\n\n[SOURCE-2]\nContent:\nXa tiền chữa ỉa chảy.",
    "sources": SOURCES,
}
OK = {"passed": True, "ready_for_llm": True, "issues": []}


class AnswerGuardTests(unittest.TestCase):
    def test_detect_mixed_from_observed_case(self):
        text = (
            "[SOURCE-1] Ỉa chảy cấp tính có hai loại: do hàn thấp và do thấp nhiệt. "
            "[SOURCE-2] Không tìm thấy đủ bằng chứng trong tài liệu được truy xuất."
        )
        self.assertEqual(
            classify_answer_consistency(text, ["SOURCE-1", "SOURCE-2"]),
            "mixed_answer_and_abstention",
        )

    def test_detect_pure_abstention(self):
        self.assertEqual(
            classify_answer_consistency(
                "Không tìm thấy đủ bằng chứng trong tài liệu được truy xuất.", []
            ),
            "pure_abstention",
        )

    def test_normal_valid_answer(self):
        self.assertEqual(
            classify_answer_consistency(
                "Ỉa chảy cấp tính có hai loại: do hàn thấp và do thấp nhiệt. [SOURCE-1]",
                ["SOURCE-1"],
            ),
            "normal",
        )

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_mixed_then_repaired(self, _context, _quality, mocked_model):
        mocked_model.side_effect = [
            ("Có hai loại: do hàn thấp và do thấp nhiệt [SOURCE-1]. Không tìm thấy đủ bằng chứng [SOURCE-2].", "qwen-test"),
            ("Ỉa chảy cấp tính có hai loại: do hàn thấp và do thấp nhiệt [SOURCE-1].", "qwen-test"),
        ]
        result = svc.answer_question("Ỉa chảy cấp tính có mấy loại?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citations"], ["SOURCE-1"])
        self.assertEqual([s["page_or_section"] for s in result["sources"]], ["trang 453"])
        self.assertEqual(result["generation_attempts"], 2)
        self.assertEqual(mocked_model.call_args.kwargs["retry_reason"], "mixed_answer_and_abstention")

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_mixed_twice_fails_closed(self, _context, _quality, mocked_model):
        mocked_model.return_value = (
            "Có hai loại [SOURCE-1]. Không tìm thấy đủ bằng chứng [SOURCE-2].", "qwen-test"
        )
        result = svc.answer_question("Ỉa chảy cấp tính có mấy loại?")
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["citation_validation"], "mixed_answer_and_abstention")

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_abstain_twice_fails_closed(self, _context, _quality, mocked_model):
        mocked_model.return_value = (
            "Không tìm thấy đủ bằng chứng trong tài liệu được truy xuất.", "qwen-test"
        )
        result = svc.answer_question("Ỉa chảy cấp tính có mấy loại?")
        self.assertEqual(result["status"], "insufficient_context")
        self.assertEqual(result["citations"], [])
        self.assertEqual(result["sources"], [])
        self.assertEqual(result["citation_validation"], "model_abstained")

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_bad_source_label(self, _context, _quality, mocked_model):
        mocked_model.return_value = ("Có hai loại [SOURCE-999]", "qwen-test")
        result = svc.answer_question("Ỉa chảy cấp tính có mấy loại?")
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["citation_validation"], "invalid_source_labels")

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_valid_answer_first_try(self, _context, _quality, mocked_model):
        mocked_model.return_value = (
            "Ỉa chảy cấp tính có hai loại: do hàn thấp và do thấp nhiệt [SOURCE-1].", "qwen-test"
        )
        result = svc.answer_question("Ỉa chảy cấp tính có mấy loại?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["generation_attempts"], 1)
        self.assertEqual(result["citation_validation"], "labels_valid_only")
        self.assertEqual(result["answer_consistency"], "no_mixed_abstention")


if __name__ == "__main__":
    unittest.main(verbosity=2)
