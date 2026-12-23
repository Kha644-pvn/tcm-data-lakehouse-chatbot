import unittest
from rag.answer_view import to_display_markdown

class AnswerViewTests(unittest.TestCase):
    def test_old_simple_table(self):
        raw = "[TABLE]\n[TITLE Loại ỉa chảy]\n[ROW]\n- Do hàn thấp\n[ROW]\n- Do thấp nhiệt\n[/TABLE] [SOURCE-1]"
        shown = to_display_markdown(raw)
        self.assertIn("**Loại ỉa chảy**", shown)
        self.assertIn("- Do hàn thấp", shown)
        self.assertIn("- Do thấp nhiệt", shown)
        self.assertIn("[SOURCE-1]", shown)
        self.assertNotIn("[TABLE]", shown)

    def test_structured_columns_and_rows(self):
        raw = ("[TABLE]\n[TITLE COLUMNS: Thể lâm sàng - Triệu chứng]\n"
               "[COLUMN C1: Thể lâm sàng] [COLUMN C2: Triệu chứng]\n\n"
               "[ROW C1: Cảm mạo phong hàn] [ROW C2: ngạt mũi, hắt hơi]\n"
               "[/TABLE] [SOURCE-4]")
        shown=to_display_markdown(raw)
        self.assertIn("**Thể lâm sàng - Triệu chứng**", shown)
        self.assertIn("| Thể lâm sàng | Triệu chứng |\n| --- | --- |\n"
                      "| Cảm mạo phong hàn | ngạt mũi, hắt hơi |", shown)
        self.assertIn("[SOURCE-4]", shown)
        self.assertNotIn("[COLUMN", shown)
        self.assertNotIn("[ROW", shown)

    def test_distinct_formula_headings_keep_their_own_lists(self):
        raw = (
            "**Sỏi tiết niệu → Thấp nhiệt → Điều trị → Thuốc**\n\n"
            "**Đạo xích tán gia vị** [SOURCE-1]\n\n"
            "- Mộc thông — 12 g [SOURCE-1]\n\n"
            "**Bát chính tán** [SOURCE-1]\n\n"
            "- Mộc thông — 04 g [SOURCE-1]\n\n"
            "**Nghiệm phương** [SOURCE-2]\n\n"
            "- Kim tiền thảo — 30 g [SOURCE-2]"
        )
        self.assertEqual(to_display_markdown(raw), raw)

    def test_plain_answer_unchanged(self):
        raw="Ỉa chảy cấp tính có 2 loại: hàn thấp và thấp nhiệt [SOURCE-1]"
        self.assertEqual(to_display_markdown(raw),raw)

    def test_does_not_fake_citations(self):
        raw="Không có SOURCE trong câu này"
        self.assertEqual(to_display_markdown(raw),raw)

    def test_escape_delimiter(self):
        raw="[COLUMN C1: A] [COLUMN C2: B]\n[ROW C1: a | b] [ROW C2: c]"
        self.assertIn(r"a \| b", to_display_markdown(raw))

if __name__ == '__main__':
    unittest.main()
