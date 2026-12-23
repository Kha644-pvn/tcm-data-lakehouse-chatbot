from unittest import TestCase
from unittest.mock import patch

from rag.answer_service import answer_question
from rag.treatment_sections import medication_rows, parse_sections


PAGES = [
    ("trang 4", "ĐAU CỘT SỐNG THẮT LƯNG\n(YÊU THỐNG)\nI. ĐẠI CƯƠNG\n"
     "III. CÁC THỂ LÂM SÀNG VÀ ĐIỀU TRỊ\n1. Thể hàn thấp\n1.1. Triệu chứng: Đau.\n"
     "1.4.1. Điều trị bằng thuốc\n- Cổ phương: Bài thử số một\nCam thảo\n08g\n"),
    ("trang 5", "5\nĐại táo\n12g\nSắc uống ngày 01 thang.\n"
     "Hoặc dùng Bài thử khác\nCam thảo\n06g\nBạch thược 14g\nSắc uống ngày 01 thang.\n"
     "1.4.2. Điều trị không dùng thuốc\nChâm cứu\n"
     "2. Thể thấp nhiệt\n2.1. Triệu chứng: Đau.\n2.4.1. Điều trị bằng thuốc\n"
     "- Cổ phương: Bài thử số hai\nBạch truật 92g\nSắc uống ngày 01 thang."),
]

PATTERN_PAGES = [
    ("trang 450", "KIẾT LY\nI. ĐỊNH NGHĨA VÀ NGUYÊN NHÂN\nPhần nguyên nhân.\nIl. THỂ BỆNH\n"),
    ("trang 451", "1. Thấp nhiệt ly\na) Triệu chứng: Đau bụng, mót rặn, có khi sốt.\n"
     ") Điều trị:\nThuốc:\nRau sam 20g\nChâm cứu: Mục riêng.\n"
     "2. Hàn thấp ly\nđ) Triệu chứng:\nMới đầu không sốt, phân có mủ trắng.\n"),
    ("trang 452", "Người mệt mỏi.\nb) Điều trị:\nThuốc:\nVỏ vối 12g\nII. PHÒNG BỆNH\nMục riêng."),
]


class TreatmentCases(TestCase):
    def test_decoction_and_alternative_are_not_ingredients_in_first_formula(self):
        sections = list(parse_sections([(441,
            "b) Điều trị:\nThuốc:\nThường sơn 12g Binh lang 12g\n"
            "Trần bì 12g Đổ 600ml sắc lấy 300ml.\n"
            ": hoặc dùng dây Thần thông 50g sao vàng, đổ 400ml sắc lấy 200ml uống trước\n"
            "cơn 1 giờ.\nChâm cứu: Đại trùy."
        )], initial_disease="Sốt rét"))
        names = [[row[0] for row in medication_rows(section.lines)] for section in sections]
        self.assertEqual(names, [["Thường sơn", "Binh lang", "Trần bì"], ["dây Thần thông"]])

    def run_case(self, query, *, native=(), pages=PAGES, **scope):
        from rag.treatment_lookup import Edition, build_index

        edition = Edition("SRC-09", "v1.0", "MF-test", "test.pdf", "a" * 64)
        index = build_index((edition, page, text) for page, text in pages)
        with (
            patch("rag.treatment_lookup.load_index", return_value=index),
            patch("rag.treatment_lookup.registered_editions", return_value={edition}),
            patch("rag.treatment_lookup.native_text", side_effect=lambda edition, page: dict(native).get(f"trang {page}", "")),
            patch("rag.answer_service.chat_with_evidence") as model,
        ):
            answer = answer_question(query, **scope)
        model.assert_not_called()
        return answer

    def test_ocr_pattern_heading_keeps_medications_in_their_own_branch(self):
        for pattern, required, excluded, page in (
            ("thấp nhiệt lỵ", "Rau sam", "Vỏ vối", "trang 451"),
            ("hàn thấp lỵ", "Vỏ vối", "Rau sam", "trang 452"),
        ):
            with self.subTest(pattern=pattern):
                data = self.run_case(f"Thuốc điều trị {pattern} do kiết lỵ", pages=PATTERN_PAGES)
                self.assertEqual(data["status"], "answered")
                self.assertIn(required, data["answer"])
                self.assertNotIn(excluded, data["answer"])
                self.assertEqual([source["page_or_section"] for source in data["sources"]], [page])

    def test_single_word_pattern_survives_ocr_loss_of_label_punctuation(self):
        page = ("CẢM MẠO\nI. ĐỊNH NGHĨA\nII. THỂ BỆNH\n"
                "1. Phong hàn\na) Triệu chứng: Sợ lạnh.\nb) Điều trị:\nThuốc:\nTử tô 8g\n"
                "2. Cúm\n")
        continuation = "a Triệu chứng: Sốt cao.\nb) Điều trị:\nThuốc:\nHương nhu 12g\n"
        sections = list(parse_sections([(434, page), (435, continuation)]))
        self.assertEqual([section.patterns for section in sections], [("Phong hàn",), ("Cúm",)])

    @patch("rag.answer_service.build_context", return_value={})
    def test_symptom_lookup_keeps_pattern_and_cross_page_citations(self, _context):
        data = self.run_case("Thể hàn thấp lỵ có triệu chứng gì?", pages=PATTERN_PAGES)
        self.assertEqual(data["status"], "answered")
        self.assertIn("mủ trắng", data["answer"])
        self.assertIn("mệt mỏi", data["answer"])
        self.assertNotIn("mót rặn", data["answer"])
        self.assertNotIn("Vỏ vối", data["answer"])
        self.assertEqual([source["page_or_section"] for source in data["sources"]], ["trang 451", "trang 452"])

    @patch("rag.answer_service.build_context", return_value={})
    def test_symptoms_of_all_patterns_are_listed_under_their_own_names(self, _context):
        data = self.run_case("Triệu chứng của từng thể kiết lỵ?", pages=PATTERN_PAGES)
        self.assertEqual(data["status"], "answered")
        heat, cold = data["answer"].casefold().split("**hàn thấp", 1)
        self.assertIn("thấp nhiệt", heat)
        self.assertIn("mót rặn", heat)
        self.assertIn("mủ trắng", cold)
        self.assertNotIn("mủ trắng", heat)

    def test_alias_and_pattern_keep_cross_page_ingredients_with_traceable_sources(self):
        data = self.run_case("Yêu thống thể hàn thấp có thuốc điều trị gì?", native=PAGES)
        self.assertEqual(data["status"], "answered")
        self.assertIn("Bài thử số một", data["answer"])
        self.assertIn("Cam thảo — 08 g [SOURCE-1]", data["answer"])
        self.assertIn("Đại táo — 12 g [SOURCE-2]", data["answer"])
        self.assertNotIn("Bạch truật", data["answer"])
        self.assertNotIn("Sắc uống", data["answer"])
        self.assertEqual([source["page_or_section"] for source in data["sources"]], ["trang 4", "trang 5"])
        self.assertTrue(all(source["passage_id"].startswith("PSG-") for source in data["sources"]))

    def test_dose_requires_same_row_in_native_pdf(self):
        data = self.run_case(
            "Thuốc điều trị đau cột sống thắt lưng thể thấp nhiệt",
            native=[("trang 5", PAGES[1][1].replace("92g", "9g"))],
        )
        self.assertEqual(data["status"], "answered")
        self.assertIn("Bạch truật", data["answer"])
        self.assertNotIn("92", data["answer"])
        self.assertNotIn("9 g", data["answer"])

    def test_alternative_formula_has_its_own_quantities(self):
        data = self.run_case("Thuốc điều trị yêu thống thể hàn thấp", native=PAGES)
        first, second = data["answer"].split("**Bài thử khác**")
        self.assertIn("Cam thảo — 08 g", first)
        self.assertNotIn("Cam thảo — 06 g", first)
        self.assertIn("Cam thảo — 06 g", second)
        self.assertNotIn("Cam thảo — 08 g", second)

    def test_patient_question_does_not_return_formula(self):
        data = self.run_case("Tôi bị yêu thống thể hàn thấp, nên uống thuốc gì?")
        self.assertEqual(data["status"], "insufficient_context")
        self.assertNotIn("Cam thảo", data["answer"])

    def test_ingredient_membership_does_not_assert_absence_from_partial_extraction(self):
        data = self.run_case("Trong yêu thống thể hàn thấp có thể dùng bạc hà được không?", native=PAGES)
        self.assertEqual(data["status"], "answered")
        self.assertEqual(data["ingredient_match"], "unverified")
        self.assertIn("Chưa thấy bạc hà", data["answer"])
        self.assertIn("Cam thảo", data["answer"])
        self.assertNotIn("08 g", data["answer"])

    def test_multiple_patterns_prompt_for_choice(self):
        data = self.run_case("Thuốc điều trị yêu thống là gì?")
        self.assertEqual(data["status"], "needs_clarification")
        self.assertIn("Hàn thấp", data["answer"])
        self.assertIn("Thấp nhiệt", data["answer"])

    def test_unknown_pattern_or_out_of_scope_source_abstains(self):
        for query, scope in [
            ("Thuốc điều trị yêu thống thể không có trong tài liệu", {}),
            ("Thuốc điều trị yêu thống thể hàn thấp", {"document_ids": ["SRC-08"]}),
            ("Thuốc điều trị yêu thống thể hàn thấp ở trang 99", {}),
            ("Thuốc điều trị bệnh hư cấu 123", {}),
        ]:
            with self.subTest(query=query, scope=scope):
                data = self.run_case(query, **scope)
                self.assertEqual(data["status"], "insufficient_context")
                self.assertEqual(data["sources"], [])

    def test_short_facet_queries_select_exact_silver_sections_across_pages(self):
        from rag.treatment_lookup import Edition, build_index

        edition = Edition("SRC-05", "v1.0", "MF-facets", "test.pdf", "a" * 64)
        index = build_index([
            (edition, "trang 436", "ĐAU ĐẦU\nI, ĐỊNH NGHĨA VÀ NGUYÊN NHÂN\n"
             "Đau đầu có thể do ngoại cảm hay do nội thương.\nIl. THỂ BỆNH\nCó 2 thể\n"
             "1. Chứng thực\na) Triệu chứng:\nĐau dữ dội.\nb) Điều trị:\nThuốc:\nBạc hà 8g\n"),
            (edition, "trang 437", "2. Chứng hư\na) Triệu chứng:\nĐau âm ỉ.\n"),
            (edition, "trang 438", "IIIL PHÒNG BỆNH\nTrời nắng không nên đi đầu trần.\nRét cần giữ ấm đầu.\n"
             "IV. GỢI Ý LIÊN HỆ\nGợi ý đọc thêm về nguyên nhân nhức đầu.\nMẤT NGỦ\n"
             "I. ĐỊNH NGHĨA VÀ NGUYÊN NHÂN\nMất ngủ có thể do tâm tỳ yếu.\nII. THỂ BỆNH\n"),
        ])
        with (
            patch("rag.treatment_lookup.load_index", return_value=index),
            patch("rag.treatment_lookup.registered_editions", return_value={edition}),
            patch("rag.answer_service.build_context", return_value={}),
        ):
            for query, fact, pages in [
                ("Cách phòng bệnh đau đầu theo SRC-05?", "giữ ấm đầu", ["trang 438"]),
                ("Tôi muốn biết đau đầu có bao nhiêu thể bệnh?", "Chứng hư", ["trang 436", "trang 437"]),
                ("Nguyên nhân gây mất ngủ?", "tâm tỳ yếu", ["trang 438"]),
                ("Chứng hư do đau đầu có triệu chứng gì?", "Đau âm ỉ", ["trang 437"]),
            ]:
                with self.subTest(query=query):
                    data = answer_question(query)
                    self.assertEqual(data["status"], "answered")
                    self.assertIn(fact, data["answer"])
                    self.assertNotIn("Gợi ý đọc thêm", data["answer"])
                    self.assertEqual([source["page_or_section"] for source in data["sources"]], pages)
            excluded = answer_question("Cách phòng bệnh đau đầu theo SRC-05 trang PDF 436?")
            self.assertEqual(excluded["status"], "insufficient_context")
            self.assertFalse(excluded["sources"])

            from rag.session_dialogue import Dialogue

            session = Dialogue()
            treatment = session.respond("Thuốc điều trị đau đầu thể chứng thực?", answer_question)
            self.assertEqual(treatment["status"], "answered")
            follow_up = session.respond("Còn nguyên nhân gây bệnh đó?", answer_question)
            self.assertEqual(follow_up["status"], "answered")
            self.assertEqual(follow_up["conversation"]["action"], "follow_up")
            self.assertIn("ngoại cảm hay do nội thương", follow_up["answer"])
            self.assertEqual(follow_up["sources"][0]["page_or_section"], "trang 436")
            symptoms = session.respond("Còn triệu chứng của thể đó?", answer_question)
            self.assertEqual(symptoms["status"], "answered")
            self.assertEqual(symptoms["conversation"]["action"], "follow_up")
            self.assertIn("Đau dữ dội", symptoms["answer"])
            self.assertNotIn("Đau âm ỉ", symptoms["answer"])
