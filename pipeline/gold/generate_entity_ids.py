import json
from pathlib import Path


# ============================================================
# CONFIG
# ============================================================

NORMALIZATION_FILE = Path(
    r".\gold-draft\entity_normalization_draft.json"
)

DISEASE_METADATA_FILE = Path(
    r".\gold-draft\disease_metadata_review.json"
)

OUTPUT_FILE = Path(
    r".\gold-draft\entity_id_draft.json"
)


ALLOWED_DISEASE_CATEGORIES = {
    "Nội thương",
    "Ngoại cảm",
}


# ============================================================
# LOAD JSON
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


# ============================================================
# GENERATE ID
# ============================================================

def make_id(prefix, number):

    return f"{prefix}-{number:04d}"


# ============================================================
# MAIN
# ============================================================

def main():

    normalization = load_json(
        NORMALIZATION_FILE
    )

    disease_metadata = load_json(
        DISEASE_METADATA_FILE
    )

    print("=" * 70)
    print("GENERATE ENTITY IDS")
    print("=" * 70)

    # ========================================================
    # DISEASE METADATA INDEX
    # ========================================================

    disease_metadata_map = {}

    for record in disease_metadata:

        normalized_key = record.get(
            "normalized_key"
        )

        if not normalized_key:
            raise ValueError(
                "Disease metadata có record thiếu normalized_key."
            )

        if record.get("reviewed") is not True:
            raise ValueError(
                f"{normalized_key}: disease metadata chưa reviewed."
            )

        category = record.get(
            "category"
        )

        if category not in ALLOWED_DISEASE_CATEGORIES:
            raise ValueError(
                f"{normalized_key}: category không hợp lệ: "
                f"{category}"
            )

        disease_metadata_map[
            normalized_key
        ] = record

    # ========================================================
    # OUTPUT
    # ========================================================

    output = {

        "metadata": {
            "stage": "entity_id_draft",
            "source_normalization_file":
                NORMALIZATION_FILE.name,
            "source_disease_metadata_file":
                DISEASE_METADATA_FILE.name,
            "relations_resolved": False,
            "ready_for_postgresql": False
        },

        "diseases": [],
        "symptoms": [],
        "formulas": [],
        "herbs": [],
        "contraindications": [],

        "id_maps": {
            "disease": {},
            "symptom": {},
            "formula": {},
            "herb": {},
            "contraindication": {}
        }
    }

    # ========================================================
    # DISEASES
    # ========================================================

    diseases = normalization.get(
        "diseases",
        []
    )

    for i, entity in enumerate(
        diseases,
        start=1
    ):

        normalized_key = entity.get(
            "normalized_key"
        )

        if (
            normalized_key
            not in disease_metadata_map
        ):
            raise ValueError(
                f"Disease chưa có metadata: "
                f"{normalized_key}"
            )

        metadata = disease_metadata_map[
            normalized_key
        ]

        disease_id = make_id(
            "DIS",
            i
        )

        record = {

            "disease_id":
                disease_id,

            "name_vi":
                metadata["name_vi"],

            "category":
                metadata["category"],

            "description":
                metadata.get(
                    "description"
                ),

            "disease_prevention_methods":
                metadata.get(
                    "disease_prevention_methods"
                ),

            "normalized_key":
                normalized_key,

            "source_evidence":
                entity.get(
                    "source_evidence",
                    []
                )
        }

        output[
            "diseases"
        ].append(
            record
        )

        output[
            "id_maps"
        ][
            "disease"
        ][
            normalized_key
        ] = disease_id

    # ========================================================
    # SYMPTOMS
    # ========================================================

    symptoms = normalization.get(
        "symptoms",
        []
    )

    for i, entity in enumerate(
        symptoms,
        start=1
    ):

        symptom_id = make_id(
            "SYM",
            i
        )

        normalized_key = entity.get(
            "normalized_key"
        )

        record = {

            "symptom_id":
                symptom_id,

            "name":
                entity.get(
                    "name"
                ),

            "description":
                None,

            "normalized_key":
                normalized_key,

            "source_evidence":
                entity.get(
                    "source_evidence",
                    []
                )
        }

        output[
            "symptoms"
        ].append(
            record
        )

        output[
            "id_maps"
        ][
            "symptom"
        ][
            normalized_key
        ] = symptom_id

    # ========================================================
    # FORMULAS
    # ========================================================

    formulas = normalization.get(
        "formulas",
        []
    )

    for i, entity in enumerate(
        formulas,
        start=1
    ):

        formula_id = make_id(
            "FORM",
            i
        )

        normalized_key = entity.get(
            "normalized_key"
        )

        evidence = entity.get(
            "source_evidence",
            []
        )

        # ----------------------------------------------------
        # origin_document_id
        #
        # Lấy document đầu tiên đã được human review.
        # Vẫn giữ toàn bộ source_evidence bên dưới.
        # ----------------------------------------------------

        document_ids = []

        for ev in evidence:

            document_id = ev.get(
                "document_id"
            )

            if (
                document_id
                and document_id
                not in document_ids
            ):
                document_ids.append(
                    document_id
                )

        if not document_ids:
            raise ValueError(
                f"Formula {entity.get('name_vi')} "
                f"không có document nguồn."
            )

        origin_document_id = (
            document_ids[0]
        )

        record = {

            "formula_id":
                formula_id,

            "name_vi":
                entity.get(
                    "name_vi"
                ),

            "origin_document_id":
                origin_document_id,

            "preparation_method":
                None,

            "usage_note":
                None,

            "normalized_key":
                normalized_key,

            "source_evidence":
                evidence
        }

        output[
            "formulas"
        ].append(
            record
        )

        output[
            "id_maps"
        ][
            "formula"
        ][
            normalized_key
        ] = formula_id

    # ========================================================
    # HERBS
    # ========================================================

    herbs = normalization.get(
        "herbs",
        []
    )

    for i, entity in enumerate(
        herbs,
        start=1
    ):

        herb_id = make_id(
            "HERB",
            i
        )

        normalized_key = entity.get(
            "normalized_key"
        )

        record = {

            "herb_id":
                herb_id,

            "name_vi":
                entity.get(
                    "name_vi"
                ),

            "origin":
                None,

            "properties":
                None,

            "normalized_key":
                normalized_key,

            "source_evidence":
                entity.get(
                    "source_evidence",
                    []
                )
        }

        output[
            "herbs"
        ].append(
            record
        )

        output[
            "id_maps"
        ][
            "herb"
        ][
            normalized_key
        ] = herb_id

    # ========================================================
    # CONTRAINDICATIONS
    # ========================================================

    contraindications = normalization.get(
        "contraindications",
        []
    )

    for i, entity in enumerate(
        contraindications,
        start=1
    ):

        contraindication_id = make_id(
            "CON",
            i
        )

        normalized_key = entity.get(
            "normalized_key"
        )

        record = {

            "contraindication_id":
                contraindication_id,

            "description":
                entity.get(
                    "description"
                ),

            # Chưa resolve target ở bước này
            "target_type":
                None,

            "target_id":
                None,

            "severity":
                None,

            "normalized_key":
                normalized_key,

            "source_evidence":
                entity.get(
                    "source_evidence",
                    []
                )
        }

        output[
            "contraindications"
        ].append(
            record
        )

        output[
            "id_maps"
        ][
            "contraindication"
        ][
            normalized_key
        ] = contraindication_id

    # ========================================================
    # WRITE JSON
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

    total = (
        len(output["diseases"])
        + len(output["symptoms"])
        + len(output["formulas"])
        + len(output["herbs"])
        + len(output["contraindications"])
    )

    print()
    print(
        f"Tổng entity có ID : {total}"
    )

    print()
    print(
        f"Output: {OUTPUT_FILE}"
    )

    print()
    print(
        "LƯU Ý: Chưa resolve relations "
        "và chưa load PostgreSQL."
    )


if __name__ == "__main__":
    main()