import unittest

from pipeline.gold.knowledge_pilot import extract_pilot


FIXTURE = """2. Ho do nội thương
2.1. Phé âm hư
a) Triệu chứng:
Nội dung mẫu.
b) Điều trị:

Thuốc:

Rau má [OCR] Võ rễ dâu (sao mật) [OCR]
Lá chanh [OCR] Lá tre [OCR]
Quả dành đành (sao vàng) [OCR] Cam thảo dây [OCR]

Nội dung khác.
2.2, Tỳ dương hư
Thuốc
Trần bì (sao) [OCR] Cam thảo dây [OCR]
"""


class KnowledgePilotTests(unittest.TestCase):
    def test_scopes_to_first_pattern_and_preserves_offsets(self):
        pilot = extract_pilot(FIXTURE)
        self.assertEqual(len(pilot.entities), 10)
        self.assertEqual(len(pilot.relations), 9)
        self.assertEqual(len(pilot.aliases), 3)
        self.assertEqual(sum(r.predicate == "has_ingredient" for r in pilot.relations), 6)
        self.assertEqual({entity.kind for entity in pilot.entities},
                         {"disease", "pattern", "medication_block", "herb"})
        for r in pilot.relations:
            self.assertEqual(FIXTURE[r.start:r.end], r.excerpt)
            self.assertLessEqual(r.end, FIXTURE.index("2.2,"))
        self.assertIn("Phế âm hư", [item.display_name for item in pilot.entities])

    def test_missing_first_pattern_evidence_does_not_read_second_pattern(self):
        altered = FIXTURE.replace("Cam thảo dây", "thiếu bằng chứng", 1)
        with self.assertRaises(ValueError):
            extract_pilot(altered)

    def test_rejects_duplicate_match_within_first_section(self):
        altered = FIXTURE.replace("Nội dung khác.", "Cam thảo dây")
        with self.assertRaises(ValueError):
            extract_pilot(altered)
