"""Dependency-free tests: python -m rag.test_answer_output_guard"""
import unittest
from rag.answer_output_guard import check_answer_output, fold, read_evidence_blocks

CONTEXT = (
    "[SOURCE-1]\nDocument: SRC-09\nPage: trang 9\nContent:\n"
    "Thể hàn thấp: Đau nhiều vùng thắt lưng, đau tăng khi trời lạnh, "
    "sợ lạnh, rêu lưỡi trắng mỏng. Mạch phù khẩn.\n\n"
    "[SOURCE-2]\nDocument: SRC-05\nPage: trang 442\nContent:\n"
    "Chứng ho có 2 loại nguyên nhân: ngoại cảm và nội thương."
)

class GuardTests(unittest.TestCase):
    def issues(self, answer, question="Triệu chứng của đau lưng do hàn thấp?", citations=None):
        return check_answer_output(
            answer=answer, query=question,
            citations=citations if citations is not None else ["SOURCE-1"],
            context=CONTEXT,
        )

    def test_grounded_clinical_signs(self):
        self.assertEqual(self.issues("Đau tăng khi trời lạnh, rêu lưỡi trắng mỏng, mạch phù khẩn. [SOURCE-1]"), [])

    def test_wrong_tongue_and_pulse(self):
        findings = self.issues("Đau lưng, rêu lưỡi vàng, mạch hoạt sác. [SOURCE-1]")
        self.assertTrue(any("unsupported_clinical_descriptor" in x for x in findings))

    def test_truncated(self):
        self.assertIn("unfinished_statement", self.issues("Đau nhiều vùng thắt lưng, đau tăng [SOURCE-1]"))

    def test_truncated_with_period_after_citation(self):
        # Regression: EVAL-006 answered, but ended "đau tăng [SOURCE-1]."
        self.assertIn("unfinished_statement", self.issues(
            "Triệu chứng đau lưng hàn thấp là đau nhiều vùng thắt lưng, đau tăng [SOURCE-1]."
        ))

    def test_complete_sentence_with_period_after_citation(self):
        self.assertEqual(self.issues(
            "Đau nhiều vùng thắt lưng, đau tăng khi trời lạnh. [SOURCE-1]."
        ), [])

    def test_complete_sentence_with_period_before_citation(self):
        self.assertEqual(self.issues(
            "Đau nhiều vùng thắt lưng, đau tăng khi trời lạnh. [SOURCE-1]"
        ), [])

    def test_raw_table(self):
        self.assertIn("unrendered_template_markup", self.issues("[TABLE]\n[ROW]\n- Hàn thấp [SOURCE-1]"))

    def test_circular_answer(self):
        findings = self.issues(
            "Nguyên nhân gây ứ huyết do sang chấn và do ứ huyết. [SOURCE-1]",
            question="Nguyên nhân gây ứ huyết là gì?",
        )
        self.assertIn("circular_cause_explanation", findings)

    def test_reversed_term_circular_cause(self):
        findings = self.issues(
            "Nguyên nhân ứ huyết là do sang chấn và do huyết ứ. [SOURCE-1]",
            question="Nguyên nhân gây ứ huyết là gì?",
        )
        self.assertIn("circular_cause_explanation", findings)

    def test_valid_cough_answer(self):
        self.assertEqual(self.issues(
            "Ho do ngoại cảm và nội thương. [SOURCE-2]",
            question="Ho nguyên nhân do đâu?",
            citations=["SOURCE-2"],
        ), [])

    def test_missing_cited_source(self):
        self.assertIn("missing_cited_evidence_text", self.issues(
            "Đau lưng do hàn thấp. [SOURCE-9]", citations=["SOURCE-9"]
        ))

    def test_unicode_folding(self):
        self.assertEqual(fold("Rêu lưỡi trắng MỎNG"), "reu luoi trang mong")

    def test_parse_blocks(self):
        src = read_evidence_blocks(CONTEXT)
        self.assertIn("Đau nhiều", src["SOURCE-1"])
        self.assertIn("ngoại cảm", src["SOURCE-2"])

if __name__ == "__main__":
    unittest.main()
