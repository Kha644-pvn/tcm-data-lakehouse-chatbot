import unittest
from unittest.mock import patch

from rag import community_reference
from rag.community_question import reference_request


class ReferenceRoutingTests(unittest.TestCase):
    def test_personal_context_does_not_hide_a_named_academic_request(self):
        result = reference_request(
            "Tôi hay bị đau đầu sau khi làm việc. Tôi muốn xem phần “Đau đầu” trong giáo trình có những thể nào."
        )
        self.assertEqual(result.topics, ("Đau đầu",))
        self.assertNotIn("Tôi hay bị", result.query)

    def test_personal_treatment_does_not_pass_as_a_book_request(self):
        self.assertIsNone(reference_request(
            "Tôi hay bị đau đầu. Trong sách có phần Đau đầu, tôi nên uống bài thuốc nào?"
        ))

    def test_its_own_topic_may_follow_the_word_dang(self):
        result = reference_request(
            "Tôi đang hơi cứng gối. Trong mục “Đau khớp”, sách mô tả những dạng đau khớp nào?"
        )
        self.assertEqual(result.topics, ("Đau khớp",))

    def test_component_followup_requires_a_cited_formula_section(self):
        second = reference_request(
            "Thể Phế âm hư ấy. Tài liệu có ghi nguyên tắc điều trị hay tên bài thuốc không?",
            previous_topic="Ho do nội thương",
        )
        self.assertEqual(second.topic, "Ho do nội thương thể phế âm hư")
        question = "Bài thuốc đó gồm những vị nào và có lưu ý gì?"
        self.assertIsNone(reference_request(question, previous_topic=second.topic))
        third = reference_request(question, previous_topic=second.topic, formula_source=True)
        self.assertEqual(third.topics, ("Phế âm hư - thành phần",))


class ReferenceEvidenceTests(unittest.TestCase):
    def test_silver_passage_must_match_curated_page_and_source_scope(self):
        request = reference_request("Trong mục Mất ngủ, sách nêu những thể nào?")
        edition = community_reference.document_transcription.PHONG_HAN
        ref = edition.source
        data = {
            "manifest_id": ref.manifest_id,
            "version": ref.version,
            "file_name": edition.filename,
            "passages": [
                {
                    "document_id": ref.document_id,
                    "manifest_id": ref.manifest_id,
                    "page_or_section": f"trang {page}",
                    "passage_id": f"PSG-{community_reference.PASSAGES[page]}",
                }
                for page in (438, 439, 440)
            ],
        }
        scope = {"document_id": None, "version": None, "manifest_id": None, "passage_id": None}
        with (
            patch.object(community_reference.document_transcription, "source_is_current", return_value=True),
            patch.object(community_reference, "get_silver_passages", return_value=data) as lookup,
        ):
            self.assertIsNone(community_reference.answer_chapter(request, document_ids=["SRC-06"], **scope))
            lookup.assert_not_called()
            answer = community_reference.answer_chapter(request, document_ids=[ref.document_id], **scope)
            self.assertEqual(answer["citations"], ["SOURCE-1", "SOURCE-2", "SOURCE-3"])
            self.assertEqual(answer["sources"][1]["passage_id"], data["passages"][1]["passage_id"])
            data["passages"][1]["passage_id"] = "PSG-unreviewed"
            self.assertIsNone(community_reference.answer_chapter(request, document_ids=[ref.document_id], **scope))
