"""Offline unit tests for citation parsing and model retry; no Ollama required."""
import os
import unittest
from unittest.mock import patch

from rag import answer_service as svc

SOURCES = [
    {"source_label": "SOURCE-1", "document_id": "SRC-05", "page_or_section": "trang 453"},
    {"source_label": "SOURCE-2", "document_id": "SRC-06", "page_or_section": "trang 265"},
]
PKG = {"result_count": 2, "context": "[SOURCE-1]\n...\n[SOURCE-2]\n...", "sources": SOURCES}
OK = {"passed": True, "ready_for_llm": True, "issues": []}


class CitationTests(unittest.TestCase):
    def test_parser_normalizes_common_variants(self):
        answer, labels, invalid = svc.validate_and_normalize_citations(
            "Có hai loại [Nguồn 1]. Thông tin khác [source: 2].", {"SOURCE-1", "SOURCE-2"}
        )
        self.assertEqual(labels, ["SOURCE-1", "SOURCE-2"])
        self.assertEqual(invalid, [])
        self.assertIn("[SOURCE-1]", answer)
        self.assertIn("[SOURCE-2]", answer)

    def test_invalid_source_is_not_accepted(self):
        answer, labels, invalid = svc.validate_and_normalize_citations(
            "Đáp án [SOURCE-999]", {"SOURCE-1", "SOURCE-2"}
        )
        self.assertEqual(labels, [])
        self.assertEqual(invalid, ["SOURCE-999"])

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_initial_valid_answer(self, _ctx, _quality, mock_chat):
        mock_chat.return_value = ("Có hai loại [SOURCE-1]", "fake-model")
        result = svc.answer_question("Bao nhiêu loại?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citations"], ["SOURCE-1"])
        self.assertEqual(result["generation_attempts"], 1)
        self.assertEqual(mock_chat.call_count, 1)

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_retry_for_missing_labels(self, _ctx, _quality, mock_chat):
        mock_chat.side_effect = [
            ("Có hai loại", "fake-model"),
            ("Có hai loại [Nguồn 1]", "fake-model"),
        ]
        result = svc.answer_question("Bao nhiêu loại?")
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["citations"], ["SOURCE-1"])
        self.assertEqual(result["generation_attempts"], 2)

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value=OK)
    @patch.object(svc, "build_context", return_value=PKG)
    def test_still_missing_returns_needs_review(self, _ctx, _quality, mock_chat):
        mock_chat.return_value = ("Có hai loại", "fake-model")
        with patch.dict(os.environ, {}, clear=True):
            result = svc.answer_question("Bao nhiêu loại?")
        self.assertEqual(result["status"], "needs_review")
        self.assertEqual(result["citation_validation"], "missing_source_labels")
        self.assertEqual(result["sources"], [])
        self.assertNotIn("debug_raw_answer", result)

    @patch.object(svc, "chat_with_evidence")
    @patch.object(svc, "validate_context_package", return_value={"passed": False, "ready_for_llm": False, "issues": ["empty"]})
    @patch.object(svc, "build_context", return_value=PKG)
    def test_no_context_does_not_call_model(self, _ctx, _quality, mock_chat):
        result = svc.answer_question("Bao nhiêu loại?")
        self.assertEqual(result["status"], "insufficient_context")
        mock_chat.assert_not_called()


if __name__ == "__main__":
    unittest.main()
