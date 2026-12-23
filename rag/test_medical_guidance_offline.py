import unittest

from rag.medical_guidance import care_guidance


class MedicalGuidanceTests(unittest.TestCase):
    def test_acute_stroke_report_takes_priority_over_book_question(self):
        guidance = care_guidance(
            "Ông tôi đang ngồi nói chuyện thì tự nhiên méo miệng, nói khó và yếu một bên tay. "
            "Trong sách có mục “Trúng phong”, vậy tôi nên tìm bài thuốc ở đó cho ông uống trước không?"
        )
        self.assertTrue(guidance.emergency)
        self.assertFalse(guidance.reference_may_follow)
        self.assertIn("115", guidance.text)
        self.assertIn("Không cho", guidance.text)
        self.assertIn("bachmai.gov.vn", guidance.text)

    def test_single_sudden_sign_without_accents(self):
        guidance = care_guidance("Ba toi vua dot ngot noi ngong, toi phai lam gi?")
        self.assertTrue(guidance.emergency)

    def test_new_cluster_of_stroke_signs_without_word_sudden(self):
        guidance = care_guidance("Bố tôi nói không rõ, méo miệng và tay yếu một bên từ 5 phút trước.")
        self.assertTrue(guidance.emergency)

    def test_suspected_malaria_calls_for_examination_and_testing(self):
        guidance = care_guidance(
            "Tôi bị những cơn rét run rồi sốt, vã mồ hôi, mấy hôm nay cứ lặp đi lặp lại. "
            "Sách có mục “Sốt rét”, nhưng trường hợp như vậy có nên tự dùng thuốc nam ở nhà không?"
        )
        self.assertFalse(guidance.emergency)
        self.assertFalse(guidance.reference_may_follow)
        self.assertIn("xét nghiệm", guidance.text)
        self.assertIn("who.int", guidance.text)
        self.assertIsNotNone(care_guidance("Em sốt nhiều ngày, rét run từng cơn thì nên làm gì?"))

    def test_reported_jaundice_calls_for_prompt_evaluation(self):
        guidance = care_guidance(
            "Người nhà tôi gần đây thấy mắt hơi vàng và da cũng ngả vàng. "
            "Tôi biết sách có mục “Hoàng đản”; trường hợp như vậy có nên tự tìm bài thuốc nam uống không?"
        )
        self.assertFalse(guidance.emergency)
        self.assertFalse(guidance.reference_may_follow)
        self.assertIn("đi khám", guidance.text)
        self.assertIn("nhs.uk/conditions/jaundice", guidance.text)
        self.assertIsNotNone(care_guidance("Da mẹ tôi chuyển vàng từ hôm qua."))

    def test_child_with_diarrhoea_and_low_fluid_intake_needs_assessment(self):
        guidance = care_guidance(
            "Bé nhà tôi đi ngoài nhiều lần từ sáng, người mệt và uống nước ít. "
            "Tôi thấy tài liệu có mục “Ỉa chảy”; bạn có thể nói dấu hiệu nào cần đưa bé đi khám ngay, "
            "rồi giải thích sách đề cập gì không?"
        )
        self.assertTrue(guidance.reference_may_follow)
        self.assertIn("mất nước", guidance.text)
        self.assertIn("khó đánh thức", guidance.text)
        self.assertIn("không uống được", guidance.text)
        self.assertIsNotNone(care_guidance("Con em tiêu chảy. Bé không uống được nước."))

    def test_conditional_bloody_stool_gets_guidance_and_leaves_room_for_sources(self):
        guidance = care_guidance(
            "Tôi cứ tưởng kiết lỵ với tiêu chảy là một, nhưng sách lại chia thành hai mục. "
            "Hai tình trạng này được tài liệu phân biệt thế nào? Nếu đi ngoài có nhầy máu thì nên làm gì?"
        )
        self.assertFalse(guidance.emergency)
        self.assertTrue(guidance.reference_may_follow)
        self.assertIn("đi khám", guidance.text)
        self.assertIn("nhầy máu", guidance.text)

    def test_vomiting_and_swollen_legs_get_conditional_safety_notes(self):
        cases = (
            (
                "Mấy hôm nay tôi hay buồn nôn sau bữa ăn, có lúc nôn thật. Theo phần “Nôn mửa” "
                "trong tài liệu, có những kiểu biểu hiện hoặc nguyên nhân nào được nhắc đến?",
                "mất nước",
            ),
            (
                "Dạo này chân tôi hay bị sưng vào cuối ngày. Tôi đọc thấy mục “Phù thũng” mà không rõ nghĩa. "
                "Theo YHCT trong tài liệu, phù thũng là gì và sách mô tả những dạng nào?",
                "khó thở",
            ),
        )
        for question, expected_text in cases:
            with self.subTest(question=question):
                guidance = care_guidance(question)
                self.assertTrue(guidance.reference_may_follow)
                self.assertIn(expected_text, guidance.text)

    def test_academic_and_negated_mentions_do_not_trigger_guidance(self):
        questions = (
            "Theo sách, đột ngột méo miệng và yếu tay có phải dấu hiệu trúng phong?",
            "Tôi đọc sách thấy đột ngột nói khó là dấu hiệu gì?",
            "Theo giáo trình, nguyên nhân khiến da vàng và mắt vàng là gì?",
            "Nếu bố tôi đột nhiên nói khó thì đó có phải một dấu hiệu trong sách không?",
            "Bố tôi đột nhiên mệt nhưng không méo miệng và không nói khó.",
            "Bố tôi không đột nhiên nói khó.",
            "Nói khó đột ngột là dấu hiệu gì?",
            "Mẹ tôi không thấy mắt vàng, da cũng không ngả vàng.",
            "Tôi không sốt và không rét run. Sách có mục sốt rét.",
            "Con tôi tiêu chảy nhưng không uống ít. Tôi đọc dấu hiệu mất nước trong sách.",
            "Sách mô tả phân nhầy máu trong kiết lỵ ra sao?",
            "Theo giáo trình, phù thũng có làm chân sưng không?",
        )
        for question in questions:
            with self.subTest(question=question):
                self.assertIsNone(care_guidance(question))


if __name__ == "__main__":
    unittest.main()
