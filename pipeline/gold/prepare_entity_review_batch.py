import json
from pathlib import Path


INPUT_FILE = Path(
    r".\gold-draft\entity_extraction_draft_v2.json"
)

OUTPUT_FILE = Path(
    r".\gold-draft\entity_review_batch_01.json"
)


TARGET_TYPES = [
    "disease",
    "symptom",
    "formula",
    "herb",
    "contraindication",
]

PER_TYPE = 5


# ============================================================
# LOAD
# ============================================================

with open(
    INPUT_FILE,
    "r",
    encoding="utf-8"
) as f:
    records = json.load(f)


if not isinstance(records, list):
    raise ValueError(
        "entity_extraction_draft_v2.json phải là một list."
    )


print("=" * 70)
print("PREPARE ENTITY REVIEW BATCH")
print("=" * 70)

print(
    f"Tổng candidate trong draft: {len(records)}"
)


# ============================================================
# SELECT
# ============================================================

selected = []

used_source_refs = set()

counts = {
    entity_type: 0
    for entity_type in TARGET_TYPES
}


for entity_type in TARGET_TYPES:

    for record in records:

        if counts[entity_type] >= PER_TYPE:
            break

        candidate_types = record.get(
            "candidate_types",
            []
        )

        if entity_type not in candidate_types:
            continue

        source_ref = record.get(
            "source_ref"
        )

        # Không lấy cùng một passage nhiều lần
        if source_ref in used_source_refs:
            continue

        text = str(
            record.get(
                "text_snippet",
                ""
            )
        ).strip()

        if not text:
            continue

        # Bỏ passage quá ngắn
        if len(text) < 40:
            continue

        review_record = {
            "review_id":
                f"REV-{len(selected) + 1:04d}",

            "review_focus_type":
                entity_type,

            "source_ref":
                source_ref,

            "document_id":
                record.get("document_id"),

            "file_name":
                record.get("file_name"),

            "page_or_section":
                record.get("page_or_section"),

            "text_snippet":
                text,

            "candidate_types":
                candidate_types,

            "matched_rules":
                record.get(
                    "matched_rules",
                    {}
                ),

            "decision":
                None,

            "entities": [],

            "relations": [],

            "reviewed":
                False,

            "review_note":
                ""
        }

        selected.append(
            review_record
        )

        used_source_refs.add(
            source_ref
        )

        counts[entity_type] += 1


# ============================================================
# SAVE
# ============================================================

with open(
    OUTPUT_FILE,
    "w",
    encoding="utf-8"
) as f:

    json.dump(
        selected,
        f,
        ensure_ascii=False,
        indent=2
    )


# ============================================================
# REPORT
# ============================================================

print()

for entity_type in TARGET_TYPES:

    print(
        f"{entity_type:<20}: "
        f"{counts[entity_type]}"
    )


print()

print(
    f"Tổng passage đưa vào review: "
    f"{len(selected)}"
)

print(
    f"Output: {OUTPUT_FILE}"
)