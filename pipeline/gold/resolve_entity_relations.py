import json
import re
import unicodedata
from pathlib import Path


# ============================================================
# CONFIG
# ============================================================

REVIEWED_FILE = Path(
    r".\gold-draft\entity_review_batch_01_reviewed.json"
)

ENTITY_ID_FILE = Path(
    r".\gold-draft\entity_id_draft.json"
)

OUTPUT_FILE = Path(
    r".\gold-draft\relation_id_draft.json"
)


ALLOWED_RELATION_TYPES = {
    "formula_herb",
    "formula_disease",
    "disease_symptom",
}


# ============================================================
# UTILITIES
# ============================================================

def load_json(path):

    if not path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy file: {path}"
        )

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:
        return json.load(f)


def normalize_name(value):

    if value is None:
        return ""

    text = unicodedata.normalize(
        "NFC",
        str(value)
    )

    text = re.sub(
        r"\s+",
        " ",
        text
    )

    return text.strip().casefold()


# ============================================================
# LOOKUP ENTITY ID
# ============================================================

def resolve_id(
    entity_type,
    entity_name,
    id_maps,
    review_id,
    errors
):

    key = normalize_name(
        entity_name
    )

    if not key:

        errors.append(
            f"{review_id}: thiếu tên "
            f"{entity_type} trong relation."
        )

        return None

    entity_map = id_maps.get(
        entity_type,
        {}
    )

    entity_id = entity_map.get(
        key
    )

    if entity_id is None:

        errors.append(
            f"{review_id}: không tìm thấy "
            f"{entity_type} '{entity_name}' "
            f"trong entity_id_draft.json."
        )

        return None

    return entity_id


# ============================================================
# SOURCE EVIDENCE
# ============================================================

def make_evidence(record):

    return {
        "review_id":
            record.get("review_id"),

        "source_ref":
            record.get("source_ref"),

        "document_id":
            record.get("document_id"),

        "file_name":
            record.get("file_name"),

        "page_or_section":
            record.get("page_or_section")
    }


# ============================================================
# MERGE DUPLICATE RELATION
# ============================================================

def add_relation(
    target_list,
    relation_index,
    composite_key,
    relation_record,
    comparable_fields,
    errors
):

    # --------------------------------------------------------
    # Relation mới
    # --------------------------------------------------------

    if composite_key not in relation_index:

        target_list.append(
            relation_record
        )

        relation_index[
            composite_key
        ] = relation_record

        return False

    # --------------------------------------------------------
    # Relation đã tồn tại
    # --------------------------------------------------------

    existing = relation_index[
        composite_key
    ]

    # Kiểm tra dữ liệu nghiệp vụ có xung đột không
    for field in comparable_fields:

        old_value = existing.get(
            field
        )

        new_value = relation_record.get(
            field
        )

        # Nếu một bên null thì giữ bên có dữ liệu
        if (
            old_value is None
            and new_value is not None
        ):

            existing[
                field
            ] = new_value

            continue

        if (
            new_value is None
            or old_value == new_value
        ):
            continue

        errors.append(
            "Relation duplicate nhưng có dữ liệu "
            f"xung đột {composite_key}: "
            f"{field} = "
            f"{old_value!r} / {new_value!r}"
        )

    # Merge evidence
    evidence = relation_record[
        "source_evidence"
    ][0]

    evidence_key = (
        evidence.get("review_id"),
        evidence.get("source_ref"),
    )

    existing_evidence_keys = {
        (
            x.get("review_id"),
            x.get("source_ref"),
        )
        for x in existing[
            "source_evidence"
        ]
    }

    if evidence_key not in existing_evidence_keys:

        existing[
            "source_evidence"
        ].append(
            evidence
        )

    return True


# ============================================================
# MAIN
# ============================================================

def main():

    reviewed_records = load_json(
        REVIEWED_FILE
    )

    entity_data = load_json(
        ENTITY_ID_FILE
    )

    id_maps = entity_data.get(
        "id_maps",
        {}
    )

    print("=" * 70)
    print("RESOLVE ENTITY RELATIONS")
    print("=" * 70)

    # Chỉ lấy Human Review đã accept
    accepted_records = [
        record
        for record in reviewed_records
        if (
            record.get("decision")
            == "accept"
            and record.get("reviewed")
            is True
        )
    ]

    print(
        f"Reviewed records : "
        f"{len(reviewed_records)}"
    )

    print(
        f"Accepted records : "
        f"{len(accepted_records)}"
    )

    output = {

        "metadata": {
            "stage":
                "relation_id_draft",

            "source_review_file":
                REVIEWED_FILE.name,

            "source_entity_file":
                ENTITY_ID_FILE.name,

            "ready_for_postgresql":
                False
        },

        "formula_herb": [],
        "formula_disease": [],
        "disease_symptom": []
    }

    errors = []
    warnings = []

    total_input_relations = 0
    duplicate_relations = 0

    # Dùng composite PK đúng với PostgreSQL
    relation_indexes = {

        "formula_herb": {},

        "formula_disease": {},

        "disease_symptom": {}
    }

    # ========================================================
    # PROCESS
    # ========================================================

    for record in accepted_records:

        review_id = record.get(
            "review_id"
        )

        evidence = make_evidence(
            record
        )

        relations = record.get(
            "relations",
            []
        )

        for relation in relations:

            total_input_relations += 1

            relation_type = relation.get(
                "relation_type"
            )

            if (
                relation_type
                not in ALLOWED_RELATION_TYPES
            ):

                errors.append(
                    f"{review_id}: relation_type "
                    f"không hợp lệ: {relation_type}"
                )

                continue

            # =================================================
            # FORMULA_HERB
            # =================================================

            if relation_type == "formula_herb":

                formula_id = resolve_id(
                    "formula",
                    relation.get(
                        "formula_name"
                    ),
                    id_maps,
                    review_id,
                    errors
                )

                herb_id = resolve_id(
                    "herb",
                    relation.get(
                        "herb_name"
                    ),
                    id_maps,
                    review_id,
                    errors
                )

                if (
                    formula_id is None
                    or herb_id is None
                ):
                    continue

                result = {

                    "formula_id":
                        formula_id,

                    "herb_id":
                        herb_id,

                    "role_in_formula":
                        relation.get(
                            "role_in_formula"
                        ),

                    "note":
                        relation.get(
                            "note"
                        ),

                    "dosage_amount":
                        relation.get(
                            "dosage_amount"
                        ),

                    "dosage_unit":
                        relation.get(
                            "dosage_unit"
                        ),

                    "dosage_note":
                        relation.get(
                            "dosage_note"
                        ),

                    "source_evidence": [
                        evidence
                    ]
                }

                composite_key = (
                    formula_id,
                    herb_id
                )

                was_duplicate = add_relation(

                    output[
                        "formula_herb"
                    ],

                    relation_indexes[
                        "formula_herb"
                    ],

                    composite_key,

                    result,

                    [
                        "role_in_formula",
                        "note",
                        "dosage_amount",
                        "dosage_unit",
                        "dosage_note",
                    ],

                    errors
                )

                if was_duplicate:
                    duplicate_relations += 1

            # =================================================
            # FORMULA_DISEASE
            # =================================================

            elif (
                relation_type
                == "formula_disease"
            ):

                formula_id = resolve_id(
                    "formula",
                    relation.get(
                        "formula_name"
                    ),
                    id_maps,
                    review_id,
                    errors
                )

                disease_id = resolve_id(
                    "disease",
                    relation.get(
                        "disease_name"
                    ),
                    id_maps,
                    review_id,
                    errors
                )

                if (
                    formula_id is None
                    or disease_id is None
                ):
                    continue

                result = {

                    "formula_id":
                        formula_id,

                    "disease_id":
                        disease_id,

                    "effectiveness_note":
                        relation.get(
                            "effectiveness_note"
                        ),

                    "source_evidence": [
                        evidence
                    ]
                }

                composite_key = (
                    formula_id,
                    disease_id
                )

                was_duplicate = add_relation(

                    output[
                        "formula_disease"
                    ],

                    relation_indexes[
                        "formula_disease"
                    ],

                    composite_key,

                    result,

                    [
                        "effectiveness_note"
                    ],

                    errors
                )

                if was_duplicate:
                    duplicate_relations += 1

            # =================================================
            # DISEASE_SYMPTOM
            # =================================================

            elif (
                relation_type
                == "disease_symptom"
            ):

                disease_id = resolve_id(
                    "disease",
                    relation.get(
                        "disease_name"
                    ),
                    id_maps,
                    review_id,
                    errors
                )

                symptom_id = resolve_id(
                    "symptom",
                    relation.get(
                        "symptom_name"
                    ),
                    id_maps,
                    review_id,
                    errors
                )

                if (
                    disease_id is None
                    or symptom_id is None
                ):
                    continue

                is_primary = relation.get(
                    "is_primary"
                )

                # Không tự động gán True.
                # Chỉ cảnh báo để review ở bước sau.
                if is_primary is None:

                    warnings.append(
                        f"{review_id}: "
                        f"{disease_id} -> "
                        f"{symptom_id} "
                        f"chưa có is_primary."
                    )

                elif not isinstance(
                    is_primary,
                    bool
                ):

                    errors.append(
                        f"{review_id}: "
                        f"is_primary phải là "
                        f"true/false hoặc null."
                    )

                result = {

                    "disease_id":
                        disease_id,

                    "symptom_id":
                        symptom_id,

                    "is_primary":
                        is_primary,

                    "source_evidence": [
                        evidence
                    ]
                }

                composite_key = (
                    disease_id,
                    symptom_id
                )

                was_duplicate = add_relation(

                    output[
                        "disease_symptom"
                    ],

                    relation_indexes[
                        "disease_symptom"
                    ],

                    composite_key,

                    result,

                    [
                        "is_primary"
                    ],

                    errors
                )

                if was_duplicate:
                    duplicate_relations += 1

    # ========================================================
    # REPORT BEFORE WRITE
    # ========================================================

    total_resolved = (
        len(
            output[
                "formula_herb"
            ]
        )
        + len(
            output[
                "formula_disease"
            ]
        )
        + len(
            output[
                "disease_symptom"
            ]
        )
    )

    print()
    print("=" * 70)
    print("KẾT QUẢ")
    print("=" * 70)

    print(
        f"Input relations       : "
        f"{total_input_relations}"
    )

    print(
        f"Resolved relations    : "
        f"{total_resolved}"
    )

    print(
        f"Duplicate đã gom      : "
        f"{duplicate_relations}"
    )

    print()

    print(
        f"formula_herb          : "
        f"{len(output['formula_herb'])}"
    )

    print(
        f"formula_disease       : "
        f"{len(output['formula_disease'])}"
    )

    print(
        f"disease_symptom       : "
        f"{len(output['disease_symptom'])}"
    )

    # ========================================================
    # WARNINGS
    # ========================================================

    if warnings:

        print()
        print("WARNINGS:")

        for warning in warnings:

            print(
                f"[WARNING] {warning}"
            )

    # ========================================================
    # ERRORS
    # ========================================================

    if errors:

        print()
        print("RESOLVE RELATIONS: FAIL")

        for error in errors:

            print(
                f"[ERROR] {error}"
            )

        raise SystemExit(1)

    # ========================================================
    # WRITE OUTPUT
    # ========================================================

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

    print()
    print("RESOLVE RELATIONS: PASS")

    print(
        f"Output: {OUTPUT_FILE}"
    )

    print()

    print(
        "LƯU Ý: Chưa merge Gold "
        "và chưa load PostgreSQL."
    )


if __name__ == "__main__":
    main()