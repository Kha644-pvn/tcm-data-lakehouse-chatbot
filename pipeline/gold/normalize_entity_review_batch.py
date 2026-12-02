import json
import re
import unicodedata
from pathlib import Path


# ============================================================
# CONFIG
# ============================================================

INPUT_FILE = Path(
    r".\gold-draft\entity_review_batch_01_reviewed.json"
)

OUTPUT_FILE = Path(
    r".\gold-draft\entity_normalization_draft.json"
)


# ============================================================
# ENTITY CONFIG
# ============================================================

ENTITY_GROUPS = {
    "disease": "diseases",
    "symptom": "symptoms",
    "formula": "formulas",
    "herb": "herbs",
    "contraindication": "contraindications",
}


# ============================================================
# NORMALIZATION
# ============================================================

def normalize_display_text(value):
    """
    Chuẩn hóa kỹ thuật nhưng KHÔNG làm thay đổi ý nghĩa:
    - Unicode NFC
    - trim
    - gom nhiều khoảng trắng

    Không:
    - title case
    - đổi từ
    - gộp synonym
    - xóa 'Sinh', 'Chế', ...
    """

    if value is None:
        return ""

    text = str(value)

    text = unicodedata.normalize(
        "NFC",
        text
    )

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip()


def make_normalized_key(value):
    """
    Key chỉ dùng để phát hiện duplicate chắc chắn.

    Ví dụ:
        'Đau đầu'
        'đau đầu'
        '  Đau đầu '

    -> cùng key.

    Không dùng fuzzy matching.
    """

    text = normalize_display_text(
        value
    )

    return text.casefold()


# ============================================================
# GET ENTITY NAME
# ============================================================

def get_entity_name(entity):

    entity_type = entity.get(
        "entity_type"
    )

    if entity_type in {
        "disease",
        "formula",
        "herb",
    }:

        return entity.get(
            "name_vi",
            ""
        )

    if entity_type == "symptom":

        return entity.get(
            "name",
            ""
        )

    if entity_type == "contraindication":

        return entity.get(
            "description",
            ""
        )

    return ""


# ============================================================
# CREATE GOLD-LIKE ENTITY
# ============================================================

def create_entity_record(
    entity_type,
    display_name,
    normalized_key,
    evidence
):

    base = {
        "normalized_key":
            normalized_key,

        "raw_names": [
            display_name
        ],

        "source_evidence": [
            evidence
        ]
    }

    if entity_type in {
        "disease",
        "formula",
        "herb",
    }:

        base["name_vi"] = (
            display_name
        )

    elif entity_type == "symptom":

        base["name"] = (
            display_name
        )

    elif entity_type == "contraindication":

        base["description"] = (
            display_name
        )

    return base


# ============================================================
# MAIN
# ============================================================

def main():

    if not INPUT_FILE.exists():

        raise FileNotFoundError(
            f"Không tìm thấy: {INPUT_FILE}"
        )

    with open(
        INPUT_FILE,
        "r",
        encoding="utf-8"
    ) as f:

        records = json.load(f)

    if not isinstance(
        records,
        list
    ):

        raise ValueError(
            "Reviewed JSON phải là một list."
        )

    # ========================================================
    # CHỈ LẤY ACCEPTED RECORDS
    # ========================================================

    accepted = [
        record
        for record in records
        if (
            record.get("decision")
            == "accept"
            and record.get("reviewed")
            is True
        )
    ]

    print("=" * 70)
    print("NORMALIZE + DEDUPLICATE ENTITY")
    print("=" * 70)

    print(
        f"Tổng reviewed records : {len(records)}"
    )

    print(
        f"Accepted records      : {len(accepted)}"
    )

    # ========================================================
    # OUTPUT STRUCTURE
    # ========================================================

    output = {

        "metadata": {
            "source_file":
                INPUT_FILE.name,

            "stage":
                "normalization_draft",

            "id_generated":
                False,

            "manual_review_required":
                True
        },

        "diseases": [],
        "symptoms": [],
        "formulas": [],
        "herbs": [],
        "contraindications": []
    }

    # key:
    # (entity_type, normalized_key)
    #
    # value:
    # reference tới object trong output

    entity_index = {}

    total_entities_before = 0

    # ========================================================
    # PROCESS ACCEPTED RECORDS
    # ========================================================

    for record in accepted:

        review_id = record.get(
            "review_id"
        )

        evidence = {

            "review_id":
                review_id,

            "source_ref":
                record.get(
                    "source_ref"
                ),

            "document_id":
                record.get(
                    "document_id"
                ),

            "file_name":
                record.get(
                    "file_name"
                ),

            "page_or_section":
                record.get(
                    "page_or_section"
                )
        }

        entities = record.get(
            "entities",
            []
        )

        for entity in entities:

            total_entities_before += 1

            entity_type = entity.get(
                "entity_type"
            )

            if (
                entity_type
                not in ENTITY_GROUPS
            ):

                print(
                    f"[WARNING] {review_id}: "
                    f"bỏ qua entity_type "
                    f"không hỗ trợ: {entity_type}"
                )

                continue

            raw_name = get_entity_name(
                entity
            )

            display_name = (
                normalize_display_text(
                    raw_name
                )
            )

            if not display_name:

                print(
                    f"[WARNING] {review_id}: "
                    f"{entity_type} không có tên."
                )

                continue

            normalized_key = (
                make_normalized_key(
                    display_name
                )
            )

            index_key = (
                entity_type,
                normalized_key
            )

            # =================================================
            # ENTITY MỚI
            # =================================================

            if index_key not in entity_index:

                new_entity = (
                    create_entity_record(
                        entity_type,
                        display_name,
                        normalized_key,
                        evidence
                    )
                )

                group_name = (
                    ENTITY_GROUPS[
                        entity_type
                    ]
                )

                output[
                    group_name
                ].append(
                    new_entity
                )

                entity_index[
                    index_key
                ] = new_entity

            # =================================================
            # DUPLICATE
            # =================================================

            else:

                existing = (
                    entity_index[
                        index_key
                    ]
                )

                # ---------------------------------------------
                # Giữ raw name khác nhau để audit
                # ---------------------------------------------

                if (
                    display_name
                    not in existing[
                        "raw_names"
                    ]
                ):

                    existing[
                        "raw_names"
                    ].append(
                        display_name
                    )

                # ---------------------------------------------
                # Không duplicate evidence
                # ---------------------------------------------

                evidence_key = (
                    evidence[
                        "review_id"
                    ],
                    evidence[
                        "source_ref"
                    ]
                )

                existing_evidence_keys = {
                    (
                        e.get(
                            "review_id"
                        ),
                        e.get(
                            "source_ref"
                        )
                    )
                    for e in existing[
                        "source_evidence"
                    ]
                }

                if (
                    evidence_key
                    not in
                    existing_evidence_keys
                ):

                    existing[
                        "source_evidence"
                    ].append(
                        evidence
                    )

    # ========================================================
    # SUMMARY
    # ========================================================

    total_after = sum(
        len(
            output[group]
        )
        for group in ENTITY_GROUPS.values()
    )

    duplicates_removed = (
        total_entities_before
        - total_after
    )

    # ========================================================
    # WRITE OUTPUT
    # ========================================================

    OUTPUT_FILE.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            output,
            f,
            ensure_ascii=False,
            indent=2
        )

    # ========================================================
    # REPORT
    # ========================================================

    print()
    print("=" * 70)
    print("KẾT QUẢ")
    print("=" * 70)

    print(
        f"Entity trước normalize : "
        f"{total_entities_before}"
    )

    print(
        f"Entity sau deduplicate : "
        f"{total_after}"
    )

    print(
        f"Duplicate đã gom       : "
        f"{duplicates_removed}"
    )

    print()

    print(
        f"Diseases          : "
        f"{len(output['diseases'])}"
    )

    print(
        f"Symptoms          : "
        f"{len(output['symptoms'])}"
    )

    print(
        f"Formulas          : "
        f"{len(output['formulas'])}"
    )

    print(
        f"Herbs             : "
        f"{len(output['herbs'])}"
    )

    print(
        f"Contraindications : "
        f"{len(output['contraindications'])}"
    )

    print()

    print(
        f"Output: {OUTPUT_FILE}"
    )

    print()
    print(
        "LƯU Ý: Chưa sinh ID và chưa load PostgreSQL."
    )


if __name__ == "__main__":
    main()