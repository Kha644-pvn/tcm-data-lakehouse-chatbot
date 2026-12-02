import os
import re
import json
import hashlib

from deltalake import DeltaTable


# ============================================================
# CONFIG
# ============================================================

SILVER_PATH = r".\delta-tables\silver_cleaned"

OUTPUT_DIR = r".\gold-draft"

OUTPUT_FILE = os.path.join(
    OUTPUT_DIR,
    "entity_extraction_draft_v2.json"
)


# ============================================================
# Các section không dùng để trích xuất thực thể
# ============================================================

SKIP_PATTERNS = [
    r"\bmục lục\b",
    r"\bchữ viết tắt\b",
    r"\btài liệu tham khảo\b",
]


# ============================================================
# Phát hiện passage dạng câu hỏi trắc nghiệm
#
# Ví dụ:
# A. ...
# B. ...
# C. ...
# D. ...
#
# Batch 01 cho thấy các trang câu hỏi tạo khá nhiều
# false positive cho symptom.
# ============================================================

QUIZ_OPTION_PATTERN = re.compile(
    r"(?im)^\s*[A-E]\.\s+"
)


# ============================================================
# Rule nhận diện passage có khả năng chứa thực thể
#
# Đây chỉ là Candidate Detection.
# KHÔNG coi đây là kết quả entity cuối cùng.
# ============================================================

ENTITY_PATTERNS = {

    # --------------------------------------------------------
    # Disease / Syndrome
    #
    # Chẩn đoán được anchor ở đầu dòng để tránh:
    #
    #   "Dấu hiệu chẩn đoán:"
    #
    # bị nhận nhầm là disease.
    # --------------------------------------------------------

    "disease": [
        r"(?m)^\s*tên bệnh\s*[:\-]",
        r"(?m)^\s*bệnh danh\s*[:\-]",
        r"(?m)^\s*chẩn đoán\s*[:\-]",
    ],

    # --------------------------------------------------------
    # Symptom
    # --------------------------------------------------------

    "symptom": [
        r"\btriệu chứng\s*[:\-]",
        r"\bbiểu hiện\s*[:\-]",
        r"\bchứng trạng\s*[:\-]",
        r"\blâm sàng\s*[:\-]",
    ],

    # --------------------------------------------------------
    # Herbal Formula
    #
    # Bỏ "chủ trị" vì mục từ vị thuốc thường có:
    #
    #   Công dụng, chủ trị:
    #
    # nhưng đó không phải tên bài thuốc.
    #
    # Bổ sung:
    #   Đơn thuốc
    #   Thường dùng bài ...
    #   Dùng bài ...
    # --------------------------------------------------------

    "formula": [
        r"\bbài thuốc\s*[:\-]",
        r"\bphương thuốc\s*[:\-]",
        r"\bphương dược\s*[:\-]",
        r"\bđơn thuốc\s*[:\-]",
        r"\bđơn thuốc\s+(?:dùng|có|chữa)\b",
        r"\bthường dùng bài\s+",
        r"\bdùng bài\s+",
    ],

    # --------------------------------------------------------
    # Herb
    #
    # Không dùng "dược liệu" vì Batch 01 chứng minh:
    #
    #   "Về công tác sản xuất dược liệu:"
    #
    # tạo false positive.
    # --------------------------------------------------------

    "herb": [
        r"\bvị thuốc\s*[:\-]",
        r"\bthành phần\s*[:\-]",
        r"\bliều lượng\s*[:\-]",
    ],

    # --------------------------------------------------------
    # Contraindication
    #
    # Không dùng keyword "kiêng" đơn lẻ.
    # --------------------------------------------------------

    "contraindication": [
        r"\bchống chỉ định\s*[:\-]?",
        r"\bkhông dùng cho\b",
        r"\bkhông dùng khi\b",
        r"\bkhông được dùng\b",
        r"\bkhông nên dùng cho\b",
        r"\bcấm dùng cho\b",
        r"\bthận trọng khi\b",
        r"\bkiêng dùng\b",
    ],
}


# ============================================================
# Pattern phát hiện liều lượng
#
# Chỉ dùng như tín hiệu bổ sung.
#
# Không còn quy tắc:
#
#   có >= 2 dosage -> herb
#
# vì 50 ml / 100 ml trong đoạn về kinh nguyệt
# từng gây false positive.
# ============================================================

DOSAGE_PATTERN = re.compile(
    r"\b\d+(?:[.,]\d+)?\s*(?:g|mg|ml)\b",
    flags=re.IGNORECASE
)


# ============================================================
# Context cho danh sách bài thuốc / vị thuốc
#
# Chỉ khi passage có context này + nhiều dosage
# mới bổ sung candidate herb.
# ============================================================

FORMULA_CONTEXT_PATTERN = re.compile(
    (
        r"\b("
        r"bài thuốc|"
        r"đơn thuốc|"
        r"phương thuốc|"
        r"phương dược|"
        r"thường dùng bài|"
        r"dùng bài|"
        r"thành phần"
        r")\b"
    ),
    flags=re.IGNORECASE
)


# ============================================================
# SKIP SECTION
# ============================================================

def should_skip(text):

    text_lower = str(text).lower()

    for pattern in SKIP_PATTERNS:

        if re.search(
            pattern,
            text_lower,
            flags=re.IGNORECASE
        ):
            return True

    return False


# ============================================================
# QUIZ DETECTION
# ============================================================

def looks_like_quiz(text):
    """
    Loại các passage chủ yếu là câu hỏi trắc nghiệm.

    Hai tín hiệu:
    1. Có "Đáp án"
    2. Có ít nhất 4 option dạng A. B. C. D.
    """

    text_str = str(text)

    text_lower = text_str.lower()

    # Có bảng đáp án -> gần như chắc chắn là quiz
    if re.search(
        r"\bđáp án\b",
        text_lower,
        flags=re.IGNORECASE
    ):
        return True

    options = QUIZ_OPTION_PATTERN.findall(
        text_str
    )

    if len(options) >= 4:
        return True

    return False


# ============================================================
# DETECT CANDIDATE TYPES
# ============================================================

def detect_candidate_types(text):

    text_str = str(text)

    text_lower = text_str.lower()

    candidate_types = []

    matched_rules = {}

    # --------------------------------------------------------
    # Rule-based detection
    # --------------------------------------------------------

    for (
        entity_type,
        patterns
    ) in ENTITY_PATTERNS.items():

        matches = []

        for pattern in patterns:

            if re.search(
                pattern,
                text_lower,
                flags=(
                    re.IGNORECASE
                    | re.MULTILINE
                )
            ):

                matches.append(
                    pattern
                )

        if matches:

            candidate_types.append(
                entity_type
            )

            matched_rules[
                entity_type
            ] = matches

    # --------------------------------------------------------
    # Dosage detection
    #
    # Chỉ dùng khi có context liên quan bài thuốc /
    # đơn thuốc / thành phần.
    #
    # Đây là sửa lỗi quan trọng so với bản cũ.
    # --------------------------------------------------------

    dosage_matches = (
        DOSAGE_PATTERN.findall(
            text_str
        )
    )

    has_formula_context = bool(
        FORMULA_CONTEXT_PATTERN.search(
            text_str
        )
    )

    if (
        len(dosage_matches) >= 2
        and has_formula_context
    ):

        if "herb" not in candidate_types:

            candidate_types.append(
                "herb"
            )

        matched_rules.setdefault(
            "herb",
            []
        ).append(
            "multiple_dosages_with_formula_context"
        )

    return (
        candidate_types,
        matched_rules
    )


# ============================================================
# SOURCE REF
# ============================================================

def make_source_ref(
    document_id,
    page_or_section,
    text
):

    raw = (
        f"{document_id}|"
        f"{page_or_section}|"
        f"{text}"
    )

    return hashlib.sha1(
        raw.encode(
            "utf-8"
        )
    ).hexdigest()[:16]


# ============================================================
# MAIN
# ============================================================

def main():

    os.makedirs(
        OUTPUT_DIR,
        exist_ok=True
    )

    print(
        "=" * 70
    )

    print(
        "ĐỌC SILVER"
    )

    print(
        "=" * 70
    )

    # --------------------------------------------------------
    # Load Silver Delta
    # --------------------------------------------------------

    df = DeltaTable(
        SILVER_PATH
    ).to_pandas()

    print(
        f"Số passage Silver: {len(df)}"
    )

    draft_records = []

    skipped_sections = 0

    skipped_quizzes = 0

    # --------------------------------------------------------
    # Scan Silver
    # --------------------------------------------------------

    for _, row in df.iterrows():

        text = str(
            row["cleaned_text"]
        ).strip()

        if not text:
            continue

        # ----------------------------------------------------
        # Loại mục lục / viết tắt / tài liệu tham khảo
        # ----------------------------------------------------

        if should_skip(
            text
        ):

            skipped_sections += 1

            continue

        # ----------------------------------------------------
        # Loại câu hỏi trắc nghiệm
        # ----------------------------------------------------

        if looks_like_quiz(
            text
        ):

            skipped_quizzes += 1

            continue

        # ----------------------------------------------------
        # Candidate detection
        # ----------------------------------------------------

        (
            candidate_types,
            matched_rules
        ) = detect_candidate_types(
            text
        )

        if not candidate_types:
            continue

        # ----------------------------------------------------
        # Traceability
        # ----------------------------------------------------

        source_ref = make_source_ref(
            row["document_id"],
            row["page_or_section"],
            text
        )

        # ----------------------------------------------------
        # Draft record
        # ----------------------------------------------------

        draft_records.append({

            "source_ref":
                source_ref,

            "document_id":
                row["document_id"],

            "file_name":
                row["file_name"],

            "page_or_section":
                row["page_or_section"],

            # Giữ toàn bộ passage.
            #
            # Không cắt 1500 ký tự nữa vì có thể làm mất
            # danh sách thành phần / chống chỉ định ở cuối.
            "text_snippet":
                text,

            "candidate_types":
                candidate_types,

            "matched_rules":
                matched_rules,

            # Human reviewer điền sau
            "entities": [],

            "reviewed":
                False,

            "review_note":
                ""
        })

    # ========================================================
    # WRITE JSON
    # ========================================================

    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as f:

        json.dump(
            draft_records,
            f,
            ensure_ascii=False,
            indent=2
        )

    # ========================================================
    # SUMMARY
    # ========================================================

    print(
        "\n" + "=" * 70
    )

    print(
        "KẾT QUẢ"
    )

    print(
        "=" * 70
    )

    print(
        f"Silver passages    : {len(df)}"
    )

    print(
        f"Skipped sections   : {skipped_sections}"
    )

    print(
        f"Skipped quizzes    : {skipped_quizzes}"
    )

    print(
        f"Candidate passages : {len(draft_records)}"
    )

    print(
        f"Đã tạo             : {OUTPUT_FILE}"
    )

    print(
        "\nCandidate theo loại:"
    )

    counts = {}

    for record in draft_records:

        for entity_type in record[
            "candidate_types"
        ]:

            counts[
                entity_type
            ] = (
                counts.get(
                    entity_type,
                    0
                )
                + 1
            )

    for (
        entity_type,
        count
    ) in sorted(
        counts.items()
    ):

        print(
            f"{entity_type:20}: {count}"
        )


# ============================================================
# ENTRY POINT
# ============================================================

if __name__ == "__main__":
    main()