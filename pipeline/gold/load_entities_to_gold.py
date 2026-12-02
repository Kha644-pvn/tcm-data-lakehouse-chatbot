import argparse
import json
import os
from pathlib import Path

import psycopg


# ============================================================
# CONFIG
# ============================================================

MASTER_FILE = Path(
    r".\gold-draft\entity_extraction_reviewed.json"
)

DB_CONFIG = {
    "host": os.getenv(
        "YHCT_DB_HOST",
        "localhost"
    ),
    "port": int(
        os.getenv(
            "YHCT_DB_PORT",
            "5432"
        )
    ),
    "dbname": os.getenv(
        "YHCT_DB_NAME",
        os.getenv("POSTGRES_DB", "yhct_db")
    ),
    "user": os.getenv(
        "YHCT_DB_USER",
        os.getenv("POSTGRES_USER", "postgres")
    ),
    "password": os.getenv(
        "YHCT_DB_PASSWORD",
        os.getenv("POSTGRES_PASSWORD")
    ),
}


EXPECTED_BATCH_01 = {
    "diseases": 2,
    "symptoms": 13,
    "formulas": 4,
    "herbs": 30,
    "contraindications": 0,
    "formula_herb": 34,
    "formula_disease": 4,
    "disease_symptom": 18,
}


# ============================================================
# LOAD JSON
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


# ============================================================
# VALIDATE SOURCE COUNTS
# ============================================================

def validate_source(data):

    errors = []

    for key, expected in EXPECTED_BATCH_01.items():

        actual = len(
            data.get(
                key,
                []
            )
        )

        if actual != expected:

            errors.append(
                f"{key}: "
                f"expected={expected}, "
                f"actual={actual}"
            )

    if len(
        data.get(
            "documents",
            []
        )
    ) != 9:

        errors.append(
            "Gold master phải có 9 documents."
        )

    if errors:

        print()
        print("SOURCE VALIDATION: FAIL")

        for error in errors:

            print(
                f"[ERROR] {error}"
            )

        raise SystemExit(1)

    print(
        "SOURCE VALIDATION: PASS"
    )


# ============================================================
# CHECK DOCUMENT FK
# ============================================================

def check_origin_documents(
    cursor,
    formulas
):

    required_ids = {
        row["origin_document_id"]
        for row in formulas
    }

    if not required_ids:

        return

    placeholders = ", ".join(
        ["%s"] * len(required_ids)
    )

    sql = f"""
        SELECT document_id
        FROM yhct_gold.document
        WHERE document_id IN ({placeholders})
    """

    cursor.execute(
        sql,
        tuple(required_ids)
    )

    found_ids = {
        row[0]
        for row in cursor.fetchall()
    }

    missing = (
        required_ids
        - found_ids
    )

    if missing:

        raise ValueError(
            "Thiếu document FK trong PostgreSQL: "
            + ", ".join(
                sorted(missing)
            )
        )


# ============================================================
# INSERT HELPERS
# ============================================================

def insert_rows(
    cursor,
    table_name,
    columns,
    rows,
    conflict_columns
):

    if not rows:

        return 0, 0

    column_sql = ", ".join(
        columns
    )

    placeholders = ", ".join(
        ["%s"] * len(columns)
    )

    conflict_sql = ", ".join(
        conflict_columns
    )

    sql = f"""
        INSERT INTO {table_name}
        ({column_sql})
        VALUES ({placeholders})
        ON CONFLICT ({conflict_sql})
        DO NOTHING
    """

    inserted = 0
    skipped = 0

    for row in rows:

        values = tuple(
            row.get(column)
            for column in columns
        )

        cursor.execute(
            sql,
            values
        )

        if cursor.rowcount == 1:

            inserted += 1

        else:

            skipped += 1

    return inserted, skipped


# ============================================================
# DB COUNTS
# ============================================================

def get_db_counts(cursor):

    tables = {
        "document":
            "yhct_gold.document",

        "disease_syndrome":
            "yhct_gold.disease_syndrome",

        "symptom":
            "yhct_gold.symptom",

        "herbal_formula":
            "yhct_gold.herbal_formula",

        "herb":
            "yhct_gold.herb",

        "contraindication":
            "yhct_gold.contraindication",

        "formula_herb":
            "yhct_gold.formula_herb",

        "formula_disease":
            "yhct_gold.formula_disease",

        "disease_symptom":
            "yhct_gold.disease_symptom",
    }

    result = {}

    for name, table in tables.items():

        cursor.execute(
            f"SELECT COUNT(*) FROM {table}"
        )

        result[name] = (
            cursor.fetchone()[0]
        )

    return result


def print_counts(
    title,
    counts
):

    print()
    print(title)
    print("-" * 60)

    for table, count in counts.items():

        print(
            f"{table:<20}: {count}"
        )


# ============================================================
# DRY RUN
# ============================================================

def dry_run(
    cursor,
    data
):

    print()
    print("=" * 72)
    print("DRY RUN")
    print("=" * 72)

    check_origin_documents(
        cursor,
        data["formulas"]
    )

    counts = get_db_counts(
        cursor
    )

    print_counts(
        "CURRENT POSTGRESQL COUNTS",
        counts
    )

    print()
    print("PLANNED BATCH 01 LOAD")
    print("-" * 60)

    print(
        f"disease_syndrome : "
        f"{len(data['diseases'])}"
    )

    print(
        f"symptom          : "
        f"{len(data['symptoms'])}"
    )

    print(
        f"herbal_formula   : "
        f"{len(data['formulas'])}"
    )

    print(
        f"herb             : "
        f"{len(data['herbs'])}"
    )

    print(
        f"contraindication : "
        f"{len(data['contraindications'])}"
    )

    print(
        f"formula_herb     : "
        f"{len(data['formula_herb'])}"
    )

    print(
        f"formula_disease  : "
        f"{len(data['formula_disease'])}"
    )

    print(
        f"disease_symptom  : "
        f"{len(data['disease_symptom'])}"
    )

    print()
    print(
        "Document FK check : PASS"
    )

    print(
        "Không có dữ liệu nào được ghi."
    )

    print()
    print(
        "DRY RUN: PASS"
    )


# ============================================================
# COMMIT LOAD
# ============================================================

def commit_load(
    cursor,
    data
):

    print()
    print("=" * 72)
    print("LOAD BATCH 01 TO POSTGRESQL GOLD")
    print("=" * 72)

    check_origin_documents(
        cursor,
        data["formulas"]
    )

    results = {}

    # ========================================================
    # 1. DISEASE
    # ========================================================

    results[
        "disease_syndrome"
    ] = insert_rows(

        cursor,

        "yhct_gold.disease_syndrome",

        [
            "disease_id",
            "name_vi",
            "category",
            "description",
            "disease_prevention_methods",
        ],

        data["diseases"],

        [
            "disease_id"
        ]
    )

    # ========================================================
    # 2. SYMPTOM
    # ========================================================

    results[
        "symptom"
    ] = insert_rows(

        cursor,

        "yhct_gold.symptom",

        [
            "symptom_id",
            "name",
            "description",
        ],

        data["symptoms"],

        [
            "symptom_id"
        ]
    )

    # ========================================================
    # 3. HERB
    # ========================================================

    results[
        "herb"
    ] = insert_rows(

        cursor,

        "yhct_gold.herb",

        [
            "herb_id",
            "name_vi",
            "origin",
            "properties",
        ],

        data["herbs"],

        [
            "herb_id"
        ]
    )

    # ========================================================
    # 4. FORMULA
    #
    # origin_document_id FK -> document
    # ========================================================

    results[
        "herbal_formula"
    ] = insert_rows(

        cursor,

        "yhct_gold.herbal_formula",

        [
            "formula_id",
            "name_vi",
            "origin_document_id",
            "preparation_method",
            "usage_note",
        ],

        data["formulas"],

        [
            "formula_id"
        ]
    )

    # ========================================================
    # 5. CONTRAINDICATION
    # ========================================================

    results[
        "contraindication"
    ] = insert_rows(

        cursor,

        "yhct_gold.contraindication",

        [
            "contraindication_id",
            "target_type",
            "target_id",
            "description",
            "severity",
        ],

        data[
            "contraindications"
        ],

        [
            "contraindication_id"
        ]
    )

    # ========================================================
    # 6. FORMULA_HERB
    # ========================================================

    results[
        "formula_herb"
    ] = insert_rows(

        cursor,

        "yhct_gold.formula_herb",

        [
            "formula_id",
            "herb_id",
            "role_in_formula",
            "note",
            "dosage_amount",
            "dosage_unit",
            "dosage_note",
        ],

        data["formula_herb"],

        [
            "formula_id",
            "herb_id",
        ]
    )

    # ========================================================
    # 7. FORMULA_DISEASE
    # ========================================================

    results[
        "formula_disease"
    ] = insert_rows(

        cursor,

        "yhct_gold.formula_disease",

        [
            "formula_id",
            "disease_id",
            "effectiveness_note",
        ],

        data[
            "formula_disease"
        ],

        [
            "formula_id",
            "disease_id",
        ]
    )

    # ========================================================
    # 8. DISEASE_SYMPTOM
    # ========================================================

    results[
        "disease_symptom"
    ] = insert_rows(

        cursor,

        "yhct_gold.disease_symptom",

        [
            "disease_id",
            "symptom_id",
            "is_primary",
        ],

        data[
            "disease_symptom"
        ],

        [
            "disease_id",
            "symptom_id",
        ]
    )

    # ========================================================
    # REPORT
    # ========================================================

    print()
    print("LOAD RESULTS")
    print("-" * 72)

    for table, (
        inserted,
        skipped
    ) in results.items():

        print(
            f"{table:<20} "
            f"inserted={inserted:<3} "
            f"skipped_existing={skipped}"
        )

    return results


# ============================================================
# MAIN
# ============================================================

def main():

    parser = argparse.ArgumentParser()

    parser.add_argument(
        "--commit",
        action="store_true",
        help=(
            "Thực sự INSERT dữ liệu. "
            "Không có flag này thì chỉ dry-run."
        )
    )

    args = parser.parse_args()

    print("=" * 72)
    print("YHCT GOLD LOADER")
    print("=" * 72)

    print(
        f"Source: {MASTER_FILE}"
    )

    data = load_json(
        MASTER_FILE
    )

    validate_source(
        data
    )

    print()
    print(
        "Connecting PostgreSQL..."
    )

    try:

        with psycopg.connect(
            **DB_CONFIG
        ) as conn:

            with conn.cursor() as cursor:

                cursor.execute(
                    "SELECT current_database(), current_user"
                )

                db_name, db_user = (
                    cursor.fetchone()
                )

                print(
                    f"Connected: "
                    f"{db_name} / {db_user}"
                )

                if not args.commit:

                    dry_run(
                        cursor,
                        data
                    )

                    # Không commit bất kỳ thay đổi nào
                    conn.rollback()

                    return

                # ============================================
                # Transaction load
                # ============================================

                results = commit_load(
                    cursor,
                    data
                )

                # Nếu bất kỳ câu INSERT nào lỗi,
                # exception xảy ra trước dòng này
                # và toàn transaction rollback.
                conn.commit()

                print()
                print(
                    "TRANSACTION: COMMIT"
                )

                final_counts = (
                    get_db_counts(
                        cursor
                    )
                )

                print_counts(
                    "POSTGRESQL COUNTS AFTER LOAD",
                    final_counts
                )

                print()
                print("=" * 72)
                print("GOLD LOAD: PASS")
                print("=" * 72)

    except Exception as exc:

        print()
        print("=" * 72)
        print("GOLD LOAD: FAIL")
        print("=" * 72)

        print(
            f"{type(exc).__name__}: {exc}"
        )

        print()
        print(
            "Transaction không hoàn tất. "
            "Không xóa/reset database."
        )

        raise SystemExit(1)


if __name__ == "__main__":
    main()
