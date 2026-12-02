import json
from pathlib import Path


RELATION_FILE = Path(
    r".\gold-draft\relation_id_draft.json"
)

ENTITY_FILE = Path(
    r".\gold-draft\entity_id_draft.json"
)

OUTPUT_FILE = Path(
    r".\gold-draft\relation_id_reviewed.json"
)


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


def main():

    relations = load_json(
        RELATION_FILE
    )

    entities = load_json(
        ENTITY_FILE
    )

    # ========================================================
    # Reverse maps để in tên entity
    # ========================================================

    disease_names = {
        item["disease_id"]:
            item["name_vi"]
        for item in entities.get(
            "diseases",
            []
        )
    }

    symptom_names = {
        item["symptom_id"]:
            item["name"]
        for item in entities.get(
            "symptoms",
            []
        )
    }

    formula_names = {
        item["formula_id"]:
            item["name_vi"]
        for item in entities.get(
            "formulas",
            []
        )
    }

    herb_names = {
        item["herb_id"]:
            item["name_vi"]
        for item in entities.get(
            "herbs",
            []
        )
    }

    output = {
        "metadata": {
            "stage":
                "relation_business_review",

            "primary_policy":
                (
                    "true = triệu chứng/dấu hiệu được "
                    "liệt kê trực tiếp trong mục Triệu chứng "
                    "của disease/syndrome; "
                    "false = chỉ xuất hiện trong ngữ cảnh liên quan."
                ),

            "reviewed":
                False
        },

        "formula_herb":
            relations.get(
                "formula_herb",
                []
            ),

        "formula_disease":
            relations.get(
                "formula_disease",
                []
            ),

        "disease_symptom": []
    }

    # ========================================================
    # Disease-Symptom review
    # ========================================================

    for relation in relations.get(
        "disease_symptom",
        []
    ):

        disease_id = relation[
            "disease_id"
        ]

        symptom_id = relation[
            "symptom_id"
        ]

        output[
            "disease_symptom"
        ].append({

            "disease_id":
                disease_id,

            "disease_name":
                disease_names.get(
                    disease_id
                ),

            "symptom_id":
                symptom_id,

            "symptom_name":
                symptom_names.get(
                    symptom_id
                ),

            "is_primary":
                True,

            "reviewed":
                False,

            "review_note":
                (
                    "Tạm gán true theo policy: "
                    "relation được Human Review trích "
                    "từ mục Triệu chứng. Reviewer cần xác nhận."
                ),

            "source_evidence":
                relation.get(
                    "source_evidence",
                    []
                )
        })

    # ========================================================
    # Thêm tên đọc dễ cho formula relations
    # ========================================================

    for relation in output[
        "formula_herb"
    ]:

        relation[
            "formula_name"
        ] = formula_names.get(
            relation["formula_id"]
        )

        relation[
            "herb_name"
        ] = herb_names.get(
            relation["herb_id"]
        )

    for relation in output[
        "formula_disease"
    ]:

        relation[
            "formula_name"
        ] = formula_names.get(
            relation["formula_id"]
        )

        relation[
            "disease_name"
        ] = disease_names.get(
            relation["disease_id"]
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

    print("=" * 70)
    print("PREPARE RELATION BUSINESS REVIEW")
    print("=" * 70)

    print(
        f"formula_herb    : "
        f"{len(output['formula_herb'])}"
    )

    print(
        f"formula_disease : "
        f"{len(output['formula_disease'])}"
    )

    print(
        f"disease_symptom : "
        f"{len(output['disease_symptom'])}"
    )

    print()

    print(
        f"Output: {OUTPUT_FILE}"
    )

    print()

    print(
        "Hãy kiểm tra 18 disease_symptom "
        "và xác nhận is_primary."
    )


if __name__ == "__main__":
    main()