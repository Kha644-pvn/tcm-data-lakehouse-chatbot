import json
from pathlib import Path


ORIGINAL_FILE = Path(
    r".\gold-draft\entity_review_batch_01.json"
)

REVIEWED_FILE = Path(
    r".\gold-draft\entity_review_batch_01_reviewed.json"
)


ALLOWED_DECISIONS = {
    "accept",
    "reject",
    "defer",
}


ALLOWED_ENTITY_TYPES = {
    "disease",
    "symptom",
    "formula",
    "herb",
    "contraindication",
}


IMMUTABLE_FIELDS = [
    "review_id",
    "source_ref",
    "document_id",
    "file_name",
    "page_or_section",
    "text_snippet",
    "candidate_types",
    "matched_rules",
]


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
        data = json.load(f)

    if not isinstance(data, list):
        raise ValueError(
            f"{path.name} phải là JSON array."
        )

    return data


# ============================================================
# MAIN
# ============================================================

def main():

    original = load_json(
        ORIGINAL_FILE
    )

    reviewed = load_json(
        REVIEWED_FILE
    )

    errors = []
    warnings = []

    print("=" * 70)
    print("VALIDATE ENTITY HUMAN REVIEW")
    print("=" * 70)

    print(
        f"Original records : {len(original)}"
    )

    print(
        f"Reviewed records : {len(reviewed)}"
    )

    # --------------------------------------------------------
    # 1. Số lượng record
    # --------------------------------------------------------

    if len(original) != len(reviewed):

        errors.append(
            "Số record của file reviewed "
            "khác file candidate gốc."
        )

    # --------------------------------------------------------
    # 2. Index original theo review_id
    # --------------------------------------------------------

    original_map = {}

    for record in original:

        review_id = record.get(
            "review_id"
        )

        if not review_id:

            errors.append(
                "Original có record thiếu review_id."
            )

            continue

        if review_id in original_map:

            errors.append(
                f"Original duplicate review_id: "
                f"{review_id}"
            )

        original_map[
            review_id
        ] = record

    # --------------------------------------------------------
    # 3. Kiểm tra reviewed
    # --------------------------------------------------------

    reviewed_ids = []

    counts = {
        "accept": 0,
        "reject": 0,
        "defer": 0,
    }

    entity_counts = {}

    for record in reviewed:

        review_id = record.get(
            "review_id"
        )

        if not review_id:

            errors.append(
                "Reviewed có record thiếu review_id."
            )

            continue

        reviewed_ids.append(
            review_id
        )

        # ----------------------------------------------------
        # Review ID phải tồn tại trong original
        # ----------------------------------------------------

        if review_id not in original_map:

            errors.append(
                f"{review_id}: không tồn tại "
                f"trong candidate gốc."
            )

            continue

        original_record = (
            original_map[
                review_id
            ]
        )

        # ----------------------------------------------------
        # Các field nguồn không được sửa
        # ----------------------------------------------------

        for field in IMMUTABLE_FIELDS:

            if (
                record.get(field)
                != original_record.get(field)
            ):

                errors.append(
                    f"{review_id}: field nguồn "
                    f"'{field}' đã bị thay đổi."
                )

        # ----------------------------------------------------
        # reviewed
        # ----------------------------------------------------

        if record.get(
            "reviewed"
        ) is not True:

            errors.append(
                f"{review_id}: reviewed != true"
            )

        # ----------------------------------------------------
        # decision
        # ----------------------------------------------------

        decision = record.get(
            "decision"
        )

        if decision not in ALLOWED_DECISIONS:

            errors.append(
                f"{review_id}: decision "
                f"không hợp lệ: {decision}"
            )

            continue

        counts[
            decision
        ] += 1

        # ----------------------------------------------------
        # entities
        # ----------------------------------------------------

        entities = record.get(
            "entities",
            []
        )

        if not isinstance(
            entities,
            list
        ):

            errors.append(
                f"{review_id}: entities "
                f"phải là list."
            )

            continue

        # ACCEPT phải có entity
        if (
            decision == "accept"
            and len(entities) == 0
        ):

            errors.append(
                f"{review_id}: accept "
                f"nhưng entities đang rỗng."
            )

        # REJECT thường không nên có entity
        if (
            decision == "reject"
            and len(entities) > 0
        ):

            warnings.append(
                f"{review_id}: reject "
                f"nhưng vẫn có entities."
            )

        # ----------------------------------------------------
        # Validate từng entity
        # ----------------------------------------------------

        for i, entity in enumerate(
            entities,
            start=1
        ):

            if not isinstance(
                entity,
                dict
            ):

                errors.append(
                    f"{review_id}: "
                    f"entity #{i} không phải object."
                )

                continue

            entity_type = entity.get(
                "entity_type"
            )

            if (
                entity_type
                not in ALLOWED_ENTITY_TYPES
            ):

                errors.append(
                    f"{review_id}: "
                    f"entity_type không hợp lệ: "
                    f"{entity_type}"
                )

                continue

            entity_counts[
                entity_type
            ] = (
                entity_counts.get(
                    entity_type,
                    0
                )
                + 1
            )

            # -----------------------------------------------
            # Disease / Formula / Herb dùng name_vi
            # -----------------------------------------------

            if entity_type in {
                "disease",
                "formula",
                "herb",
            }:

                name = entity.get(
                    "name_vi"
                )

                if (
                    not isinstance(
                        name,
                        str
                    )
                    or not name.strip()
                ):

                    errors.append(
                        f"{review_id}: "
                        f"{entity_type} thiếu name_vi."
                    )

            # -----------------------------------------------
            # Symptom dùng name
            # -----------------------------------------------

            elif entity_type == "symptom":

                name = entity.get(
                    "name"
                )

                if (
                    not isinstance(
                        name,
                        str
                    )
                    or not name.strip()
                ):

                    errors.append(
                        f"{review_id}: "
                        f"symptom thiếu name."
                    )

            # -----------------------------------------------
            # Contraindication
            #
            # Giai đoạn review có thể chưa có target_id,
            # nên chỉ yêu cầu description nếu đã tạo entity.
            # -----------------------------------------------

            elif (
                entity_type
                == "contraindication"
            ):

                description = entity.get(
                    "description"
                )

                if (
                    not isinstance(
                        description,
                        str
                    )
                    or not description.strip()
                ):

                    errors.append(
                        f"{review_id}: "
                        f"contraindication "
                        f"thiếu description."
                    )

        # ----------------------------------------------------
        # relations
        # ----------------------------------------------------

        relations = record.get(
            "relations",
            []
        )

        if not isinstance(
            relations,
            list
        ):

            errors.append(
                f"{review_id}: relations "
                f"phải là list."
            )

    # --------------------------------------------------------
    # 4. Duplicate review_id
    # --------------------------------------------------------

    duplicate_ids = {
        x
        for x in reviewed_ids
        if reviewed_ids.count(x) > 1
    }

    if duplicate_ids:

        errors.append(
            "Duplicate review_id: "
            f"{sorted(duplicate_ids)}"
        )

    # ========================================================
    # REPORT
    # ========================================================

    print()
    print("Decision:")
    print(
        f"  accept : {counts['accept']}"
    )
    print(
        f"  reject : {counts['reject']}"
    )
    print(
        f"  defer  : {counts['defer']}"
    )

    print()
    print("Entities:")

    for (
        entity_type,
        count
    ) in sorted(
        entity_counts.items()
    ):

        print(
            f"  {entity_type:<20}: {count}"
        )

    # --------------------------------------------------------
    # Warning
    # --------------------------------------------------------

    if warnings:

        print()
        print("WARNINGS:")

        for warning in warnings:
            print(
                f"[WARNING] {warning}"
            )

    # --------------------------------------------------------
    # Errors
    # --------------------------------------------------------

    if errors:

        print()
        print("VALIDATION: FAIL")

        for error in errors:

            print(
                f"[ERROR] {error}"
            )

        raise SystemExit(1)

    print()
    print("VALIDATION: PASS")

    print(
        "Human Review hợp lệ."
    )


if __name__ == "__main__":
    main()