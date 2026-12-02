import json
from decimal import Decimal, InvalidOperation
from pathlib import Path


# ============================================================
# CONFIG
# ============================================================

MASTER_FILE = Path(
    r".\gold-draft\entity_extraction_reviewed.json"
)

ALLOWED_DISEASE_CATEGORIES = {
    "Nội thương",
    "Ngoại cảm",
}

ALLOWED_CONTRA_TARGET_TYPES = {
    "formula",
    "herb",
}

ALLOWED_CONTRA_SEVERITIES = {
    "nhẹ",
    "trung bình",
    "nghiêm trọng",
    None,
}


# ============================================================
# UTIL
# ============================================================

def load_json(path):

    if not path.exists():
        raise FileNotFoundError(
            f"Không tìm thấy: {path}"
        )

    with open(
        path,
        "r",
        encoding="utf-8"
    ) as f:
        return json.load(f)


def check_unique(
    records,
    id_field,
    group_name,
    errors
):

    ids = set()

    for row in records:

        entity_id = row.get(
            id_field
        )

        if not entity_id:

            errors.append(
                f"{group_name}: thiếu {id_field}"
            )

            continue

        if entity_id in ids:

            errors.append(
                f"{group_name}: duplicate ID "
                f"{entity_id}"
            )

        ids.add(
            entity_id
        )

    return ids


def valid_numeric_6_2(value):

    if value is None:
        return True

    try:
        number = Decimal(
            str(value)
        )

    except InvalidOperation:
        return False

    # NUMERIC(6,2)
    # max khoảng 9999.99
    if (
        number > Decimal("9999.99")
        or number < Decimal("-9999.99")
    ):
        return False

    decimal_places = (
        -number.as_tuple().exponent
        if number.as_tuple().exponent < 0
        else 0
    )

    return decimal_places <= 2


# ============================================================
# MAIN
# ============================================================

def main():

    data = load_json(
        MASTER_FILE
    )

    errors = []
    warnings = []

    print("=" * 76)
    print("VALIDATE GOLD MASTER BEFORE POSTGRESQL LOAD")
    print("=" * 76)

    # ========================================================
    # COLLECTIONS
    # ========================================================

    documents = data.get(
        "documents",
        []
    )

    diseases = data.get(
        "diseases",
        []
    )

    symptoms = data.get(
        "symptoms",
        []
    )

    formulas = data.get(
        "formulas",
        []
    )

    herbs = data.get(
        "herbs",
        []
    )

    contraindications = data.get(
        "contraindications",
        []
    )

    formula_herb = data.get(
        "formula_herb",
        []
    )

    formula_disease = data.get(
        "formula_disease",
        []
    )

    disease_symptom = data.get(
        "disease_symptom",
        []
    )

    # ========================================================
    # COUNTS
    # ========================================================

    print()
    print("MASTER COUNTS")

    print(
        f"  documents          : {len(documents)}"
    )

    print(
        f"  diseases           : {len(diseases)}"
    )

    print(
        f"  symptoms           : {len(symptoms)}"
    )

    print(
        f"  formulas           : {len(formulas)}"
    )

    print(
        f"  herbs              : {len(herbs)}"
    )

    print(
        f"  contraindications  : {len(contraindications)}"
    )

    print(
        f"  formula_herb       : {len(formula_herb)}"
    )

    print(
        f"  formula_disease    : {len(formula_disease)}"
    )

    print(
        f"  disease_symptom    : {len(disease_symptom)}"
    )

    # ========================================================
    # UNIQUE PRIMARY KEYS
    # ========================================================

    document_ids = check_unique(
        documents,
        "document_id",
        "document",
        errors
    )

    disease_ids = check_unique(
        diseases,
        "disease_id",
        "disease",
        errors
    )

    symptom_ids = check_unique(
        symptoms,
        "symptom_id",
        "symptom",
        errors
    )

    formula_ids = check_unique(
        formulas,
        "formula_id",
        "formula",
        errors
    )

    herb_ids = check_unique(
        herbs,
        "herb_id",
        "herb",
        errors
    )

    contraindication_ids = check_unique(
        contraindications,
        "contraindication_id",
        "contraindication",
        errors
    )

    # ========================================================
    # DOCUMENT
    # ========================================================

    for row in documents:

        document_id = row.get(
            "document_id"
        )

        required = [
            "title",
            "source_id",
            "author_org",
            "doc_type",
        ]

        for field in required:

            if not row.get(field):

                errors.append(
                    f"{document_id}: "
                    f"document thiếu {field}"
                )

    # ========================================================
    # DISEASE
    # ========================================================

    for row in diseases:

        disease_id = row.get(
            "disease_id"
        )

        if not row.get(
            "name_vi"
        ):

            errors.append(
                f"{disease_id}: thiếu name_vi"
            )

        category = row.get(
            "category"
        )

        if (
            category
            not in ALLOWED_DISEASE_CATEGORIES
        ):

            errors.append(
                f"{disease_id}: category không hợp lệ "
                f"{category!r}"
            )

    # ========================================================
    # SYMPTOM
    # ========================================================

    for row in symptoms:

        symptom_id = row.get(
            "symptom_id"
        )

        if not row.get(
            "name"
        ):

            errors.append(
                f"{symptom_id}: thiếu name"
            )

    # ========================================================
    # FORMULA
    # ========================================================

    for row in formulas:

        formula_id = row.get(
            "formula_id"
        )

        if not row.get(
            "name_vi"
        ):

            errors.append(
                f"{formula_id}: thiếu name_vi"
            )

        origin_document_id = row.get(
            "origin_document_id"
        )

        if not origin_document_id:

            errors.append(
                f"{formula_id}: "
                f"thiếu origin_document_id"
            )

        elif (
            origin_document_id
            not in document_ids
        ):

            errors.append(
                f"{formula_id}: "
                f"origin_document_id "
                f"{origin_document_id} "
                f"không tồn tại trong documents"
            )

    # ========================================================
    # HERB
    # ========================================================

    for row in herbs:

        herb_id = row.get(
            "herb_id"
        )

        if not row.get(
            "name_vi"
        ):

            errors.append(
                f"{herb_id}: thiếu name_vi"
            )

    # ========================================================
    # CONTRAINDICATION
    # ========================================================

    for row in contraindications:

        contraindication_id = row.get(
            "contraindication_id"
        )

        target_type = row.get(
            "target_type"
        )

        target_id = row.get(
            "target_id"
        )

        description = row.get(
            "description"
        )

        severity = row.get(
            "severity"
        )

        if not description:

            errors.append(
                f"{contraindication_id}: "
                f"thiếu description"
            )

        if (
            target_type
            not in ALLOWED_CONTRA_TARGET_TYPES
        ):

            errors.append(
                f"{contraindication_id}: "
                f"target_type không hợp lệ "
                f"{target_type!r}"
            )

        elif (
            target_type == "formula"
            and target_id not in formula_ids
        ):

            errors.append(
                f"{contraindication_id}: "
                f"formula target không tồn tại "
                f"{target_id}"
            )

        elif (
            target_type == "herb"
            and target_id not in herb_ids
        ):

            errors.append(
                f"{contraindication_id}: "
                f"herb target không tồn tại "
                f"{target_id}"
            )

        if (
            severity
            not in ALLOWED_CONTRA_SEVERITIES
        ):

            errors.append(
                f"{contraindication_id}: "
                f"severity không hợp lệ "
                f"{severity!r}"
            )

    # ========================================================
    # FORMULA_HERB
    # ========================================================

    seen = set()

    for row in formula_herb:

        formula_id = row.get(
            "formula_id"
        )

        herb_id = row.get(
            "herb_id"
        )

        key = (
            formula_id,
            herb_id
        )

        if key in seen:

            errors.append(
                f"formula_herb duplicate: "
                f"{key}"
            )

        seen.add(
            key
        )

        if formula_id not in formula_ids:

            errors.append(
                f"formula_herb: "
                f"{formula_id} không tồn tại"
            )

        if herb_id not in herb_ids:

            errors.append(
                f"formula_herb: "
                f"{herb_id} không tồn tại"
            )

        dosage_amount = row.get(
            "dosage_amount"
        )

        if not valid_numeric_6_2(
            dosage_amount
        ):

            errors.append(
                f"{formula_id} + {herb_id}: "
                f"dosage_amount không phù hợp "
                f"NUMERIC(6,2): "
                f"{dosage_amount!r}"
            )

    # ========================================================
    # FORMULA_DISEASE
    # ========================================================

    seen = set()

    for row in formula_disease:

        formula_id = row.get(
            "formula_id"
        )

        disease_id = row.get(
            "disease_id"
        )

        key = (
            formula_id,
            disease_id
        )

        if key in seen:

            errors.append(
                f"formula_disease duplicate: "
                f"{key}"
            )

        seen.add(
            key
        )

        if formula_id not in formula_ids:

            errors.append(
                f"formula_disease: "
                f"{formula_id} không tồn tại"
            )

        if disease_id not in disease_ids:

            errors.append(
                f"formula_disease: "
                f"{disease_id} không tồn tại"
            )

    # ========================================================
    # DISEASE_SYMPTOM
    # ========================================================

    seen = set()

    for row in disease_symptom:

        disease_id = row.get(
            "disease_id"
        )

        symptom_id = row.get(
            "symptom_id"
        )

        key = (
            disease_id,
            symptom_id
        )

        if key in seen:

            errors.append(
                f"disease_symptom duplicate: "
                f"{key}"
            )

        seen.add(
            key
        )

        if disease_id not in disease_ids:

            errors.append(
                f"disease_symptom: "
                f"{disease_id} không tồn tại"
            )

        if symptom_id not in symptom_ids:

            errors.append(
                f"disease_symptom: "
                f"{symptom_id} không tồn tại"
            )

        if not isinstance(
            row.get("is_primary"),
            bool
        ):

            errors.append(
                f"{disease_id} + {symptom_id}: "
                f"is_primary phải là boolean"
            )

    # ========================================================
    # EXPECTED CURRENT STATE
    # ========================================================

    expected_counts = {
        "documents": 9,
        "diseases": 2,
        "symptoms": 13,
        "formulas": 4,
        "herbs": 30,
        "contraindications": 0,
        "formula_herb": 34,
        "formula_disease": 4,
        "disease_symptom": 18,
    }

    actual_counts = {
        "documents":
            len(documents),

        "diseases":
            len(diseases),

        "symptoms":
            len(symptoms),

        "formulas":
            len(formulas),

        "herbs":
            len(herbs),

        "contraindications":
            len(contraindications),

        "formula_herb":
            len(formula_herb),

        "formula_disease":
            len(formula_disease),

        "disease_symptom":
            len(disease_symptom),
    }

    for key, expected in expected_counts.items():

        actual = actual_counts[
            key
        ]

        if actual != expected:

            warnings.append(
                f"{key}: expected={expected}, "
                f"actual={actual}"
            )

    # ========================================================
    # SUMMARY
    # ========================================================

    total_entities_without_documents = (
        len(diseases)
        + len(symptoms)
        + len(formulas)
        + len(herbs)
        + len(contraindications)
    )

    total_relations = (
        len(formula_herb)
        + len(formula_disease)
        + len(disease_symptom)
    )

    print()
    print("=" * 76)
    print("SUMMARY")
    print("=" * 76)

    print(
        f"Business entities : "
        f"{total_entities_without_documents}"
    )

    print(
        f"Relations         : "
        f"{total_relations}"
    )

    print(
        f"Documents         : "
        f"{len(documents)}"
    )

    # ========================================================
    # WARNINGS
    # ========================================================

    if warnings:

        print()
        print("WARNINGS")

        for warning in warnings:

            print(
                f"[WARNING] {warning}"
            )

    # ========================================================
    # ERRORS
    # ========================================================

    if errors:

        print()
        print("=" * 76)
        print("VALIDATION: FAIL")
        print("=" * 76)

        for error in errors:

            print(
                f"[ERROR] {error}"
            )

        raise SystemExit(1)

    print()
    print("=" * 76)
    print("VALIDATION: PASS")
    print("=" * 76)

    print(
        "Gold master hợp lệ ở mức file/FK/schema."
    )

    print(
        "Có thể tiếp tục PostgreSQL preflight."
    )


if __name__ == "__main__":
    main()