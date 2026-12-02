
import csv
from pathlib import Path

from deltalake import DeltaTable

from api.database import open_connection


MANIFEST_PATH = Path(
    "bronze/_manifest/data_manifest_v1.csv"
)


def main():

    with MANIFEST_PATH.open(
        encoding="utf-8-sig",
        newline="",
    ) as f:
        manifest_rows = list(csv.DictReader(f))

    bronze = DeltaTable(
        "delta-tables/bronze_raw_text"
    ).to_pandas()

    silver = DeltaTable(
        "delta-tables/silver_cleaned"
    ).to_pandas()

    print("=" * 100)
    print("LEGACY SOURCE INVENTORY")
    print("=" * 100)

    with open_connection() as conn:
        with conn.cursor() as cur:

            for number in range(1, 10):

                document_id = f"SRC-{number:02d}"

                manifests = [
                    row for row in manifest_rows
                    if row["source_id"] == document_id
                ]

                bronze_rows = bronze[
                    bronze["document_id"] == document_id
                ]

                silver_rows = silver[
                    silver["document_id"] == document_id
                ]

                cur.execute(
                    """
                    SELECT EXISTS (
                        SELECT 1
                        FROM yhct_gold.document
                        WHERE document_id = %s
                    )
                    """,
                    (document_id,),
                )

                has_gold = cur.fetchone()[0]

                cur.execute(
                    """
                    SELECT version
                    FROM yhct_ops.document_version_history
                    WHERE document_id = %s
                    """,
                    (document_id,),
                )

                versions = [
                    row[0] for row in cur.fetchall()
                ]

                cur.execute(
                    """
                    SELECT DISTINCT stage
                    FROM yhct_ops.document_processing_log
                    WHERE document_id = %s
                    """,
                    (document_id,),
                )

                stages = {
                    row[0] for row in cur.fetchall()
                }

                non_empty = 0

                if len(silver_rows):
                    texts = (
                        silver_rows["cleaned_text"]
                        .fillna("")
                        .astype(str)
                        .str.strip()
                    )
                    non_empty = int((texts != "").sum())

                manifest_ids = [
                    row["manifest_id"]
                    for row in manifests
                ]

                print()
                print("Document:", document_id)
                print("Manifest:", manifest_ids)
                print("Bronze rows:", len(bronze_rows))
                print("Silver rows:", len(silver_rows))
                print("Non-empty Silver:", non_empty)
                print("Gold registered:", has_gold)
                print("Versions:", versions)
                print("Processing stages:", sorted(stages))

    print()
    print("=" * 100)
    print("LEGACY INVENTORY: COMPLETE")
    print("=" * 100)


if __name__ == "__main__":
    main()
