"""Offline regression tests. No Qdrant/Ollama/FastAPI needed."""
from __future__ import annotations

import unittest
from rag.smoke_answer_consistency import check_known_answer


def payload(answer: str, *, doc="SRC-05", page="trang 453", status="answered"):
    return {
        "answer": answer,
        "status": status,
        "citations": ["SOURCE-1"],
        "sources": [{"source_label": "SOURCE-1", "document_id": doc,
                     "page_or_section": page}],
    }


class TestKnownAnswer(unittest.TestCase):
    def test_original_observed_response_2_the(self):
        check_known_answer(payload(
            "[SOURCE-1] Ỉa chảy cấp tính theo tài liệu YHCT được phân loại "
            "thành 2 thể: 1. Do hàn thấp và 2. Do thấp nhiệt."
        ))

    def test_hai_loai(self):
        check_known_answer(payload(
            "Ỉa chảy cấp tính chia thành hai loại: hàn thấp và thấp nhiệt. [SOURCE-1]"
        ))

    def test_enumeration_without_loai(self):
        check_known_answer(payload("Gồm 1. Do hàn thấp; 2. Do thấp nhiệt. [SOURCE-1]"))

    def test_exact_observed_ollama_table(self):
        check_known_answer(payload(
            "[TABLE]\n[TITLE Loại ỉa chảy]\n[ROW]\n- Do hàn thấp\n"
            "[ROW]\n- Do thấp nhiệt\n[/TABLE] [SOURCE-1]"
        ))

    def test_two_bullets(self):
        check_known_answer(payload("Gồm:\n- Do hàn thấp\n- Do thấp nhiệt [SOURCE-1]"))

    def test_three_table_rows_rejected(self):
        with self.assertRaisesRegex(AssertionError, "exactly the 2"):
            check_known_answer(payload(
                "[TABLE]\n[ROW] Do hàn thấp\n[ROW] Do thấp nhiệt\n"
                "[ROW] Một nhóm thứ ba\n[/TABLE] [SOURCE-1]"
            ))

    def test_table_one_row_only_rejected(self):
        with self.assertRaisesRegex(AssertionError, "exactly the 2"):
            check_known_answer(payload("[TABLE]\n[ROW] Do hàn thấp và do thấp nhiệt"
                                       "\n[/TABLE] [SOURCE-1]"))

    def test_wrong_table_type_rejected(self):
        with self.assertRaisesRegex(AssertionError, "exactly the 2"):
            check_known_answer(payload("[TABLE]\n[ROW] Do hàn thấp\n"
                                       "[ROW] Do phong hàn\n[/TABLE] [SOURCE-1]"))

    def test_missing_subtype_rejected(self):
        with self.assertRaisesRegex(AssertionError, "exactly the 2"):
            check_known_answer(payload("Có 2 loại do hàn thấp. [SOURCE-1]"))

    def test_wrong_source_page_rejected(self):
        with self.assertRaisesRegex(AssertionError, "Unsupported citation"):
            check_known_answer(payload(
                "Có 2 loại: hàn thấp và thấp nhiệt. [SOURCE-1]", page="trang 175"
            ))

    def test_contradictory_answer_rejected(self):
        with self.assertRaisesRegex(AssertionError, "contradictory"):
            check_known_answer(payload(
                "Có 2 loại: hàn thấp và thấp nhiệt. [SOURCE-1] "
                "Không tìm thấy đủ bằng chứng trong tài liệu được truy xuất."
            ))

    def test_not_answered_rejected(self):
        with self.assertRaisesRegex(AssertionError, "not answered"):
            check_known_answer(payload("Có 2 loại: hàn thấp và thấp nhiệt. [SOURCE-1]",
                                       status="needs_review"))


if __name__ == "__main__":
    unittest.main()
