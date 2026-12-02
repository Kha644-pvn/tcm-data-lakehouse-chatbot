import re
import unicodedata
from io import BytesIO
from pathlib import Path

import pymupdf
import pytesseract
from bs4 import BeautifulSoup
from docx import Document as DocxDocument
from PIL import Image, ImageOps


# ============================================================
# TCVN3 (ABC) -> Unicode
# Dùng cho các font legacy như:
# VnArial, VnTime, VnCenturySchoolbook...
# ============================================================

TCVN3TAB = (
    "µ¸¶·¹¨»¾¼½Æ©ÇÊÈÉË®ÌÐÎÏÑªÒÕÓÔÖ×ÝØÜÞß"
    "ãáâä«åèæçé¬êíëìîïóñòô­õøö÷ùúýûüþ¡¢§£¤¥¦"
)

UNICODETAB = (
    "àáảãạăằắẳẵặâầấẩẫậđèéẻẽẹêềếểễệ"
    "ìíỉĩịòóỏõọôồốổỗộơờớởỡợùúủũụưừứửữự"
    "ỳýỷỹỵĂÂĐÊÔƠƯ"
)

TCVN3_MAP = dict(zip(TCVN3TAB, UNICODETAB))


# ============================================================
# Font TCVN3/ABC thường gặp
# ============================================================

LEGACY_VIETNAMESE_FONT_PREFIXES = (
    "VnArial",
    "VnTime",
    "VnCentury",
    "VnHelvet",
    "VnTahoma",
    "VnCourier",
    "VnBookman",
    "VnPalatino",
)


# ============================================================
# Watermark đã xác nhận trong SRC-02 / SRC-03
# ============================================================

KNOWN_WATERMARKS = (
    "www.thuvien247.net",
    "thuvien247.net",
)


# ============================================================
# TCVN3 helpers
# ============================================================

def tcvn3_to_unicode(text):
    """
    Chuyển chuỗi TCVN3/ABC sang Unicode.
    """
    if not text:
        return ""

    return "".join(
        TCVN3_MAP.get(char, char)
        for char in text
    )


def is_legacy_vietnamese_font(font_name):
    """
    Kiểm tra font có thuộc nhóm font TCVN3/ABC hay không.
    """
    if not font_name:
        return False

    return font_name.startswith(
        LEGACY_VIETNAMESE_FONT_PREFIXES
    )


# ============================================================
# Fix artifact do PDF legacy / text extraction
# ============================================================

def fix_legacy_artifacts(text):
    """
    Chỉ sửa các artifact đã xác nhận từ dữ liệu thực tế.

    Ví dụ:
        h−         -> hư
        l−ỡng      -> lưỡng
        D−ơng      -> Dương
        trung −ơng -> trung ương
        −ớt        -> ướt
        Æ          -> →

    Không thay dấu '−' nếu nó đang được dùng làm bullet:

        − Có thể do...
        − Triệu chứng...

    Hàm này KHÔNG tự sửa lỗi chính tả OCR bằng suy đoán.
    """

    if not text:
        return ""

    text = unicodedata.normalize(
        "NFC",
        str(text)
    )

    # --------------------------------------------------------
    # Loại một số ký tự ẩn không mang nội dung
    # --------------------------------------------------------

    text = text.replace(
        "\u00ad",
        ""
    )  # soft hyphen

    text = text.replace(
        "\u200b",
        ""
    )  # zero-width space

    text = text.replace(
        "\ufeff",
        ""
    )  # BOM / zero-width no-break space

    text = text.replace(
        "\xa0",
        " "
    )  # non-breaking space

    # --------------------------------------------------------
    # Artifact dạng:
    #
    # −ơng -> ương
    # −ớt  -> ướt
    #
    # Không ảnh hưởng bullet "− " vì sau dấu − là khoảng trắng.
    # --------------------------------------------------------

    text = re.sub(
        r"−(?=[ơớờởỡợƠỚỜỞỠỢ])",
        "ư",
        text
    )

    # --------------------------------------------------------
    # Artifact dạng:
    #
    # h−     -> hư
    # l−ỡng  -> lưỡng
    # D−ơng  -> Dương
    # --------------------------------------------------------

    text = re.sub(
        r"(?<=[A-Za-zÀ-ỹĐđ])−",
        "ư",
        text
    )

    # --------------------------------------------------------
    # Một số PDF legacy trích ký hiệu mũi tên thành Æ
    #
    # Ví dụ:
    # trơn ướt Æ Hàn thấp
    #
    # -> trơn ướt → Hàn thấp
    # --------------------------------------------------------

    text = re.sub(
        r"[ \t]*Æ[ \t]*",
        " → ",
        text
    )

    return text


# ============================================================
# Remove known watermark
# ============================================================

def remove_known_watermark_lines(text):
    """
    Loại các dòng watermark đã xác nhận.

    Ví dụ:

        www.thuvien247.net
        - www.thuvien247.net
        www.thuvien247.net ;
        Ộ www.thuvien247.net

    Nếu một dòng chứa watermark đã biết,
    toàn bộ dòng đó được bỏ.
    """

    if not text:
        return ""

    kept_lines = []

    for line in str(text).splitlines():

        normalized_line = line.lower()

        contains_watermark = any(
            watermark in normalized_line
            for watermark in KNOWN_WATERMARKS
        )

        if contains_watermark:
            continue

        kept_lines.append(line)

    return "\n".join(
        kept_lines
    )


# ============================================================
# Normalize parser output
# ============================================================

def normalize_extracted_text(text):
    """
    Chuẩn hóa ở mức parser.

    Chỉ xử lý:
    - Unicode NFC
    - artifact legacy đã xác nhận
    - watermark đã xác nhận

    Không:
    - sửa chính tả OCR bằng suy đoán
    - paraphrase
    - thay đổi nội dung nghiệp vụ
    """

    if not text:
        return ""

    text = fix_legacy_artifacts(
        text
    )

    text = remove_known_watermark_lines(
        text
    )

    return text.strip()


# ============================================================
# Extract PDF text layer
# ============================================================

def extract_pdf_page(page):
    """
    Trích xuất PDF theo:

        block
          -> line
              -> span

    Mỗi span có font riêng.

    Nếu span sử dụng font legacy TCVN3/ABC,
    chỉ chuyển riêng span đó sang Unicode.

    Điều này tránh làm hỏng các span vốn đã là Unicode.
    """

    data = page.get_text(
        "dict"
    )

    blocks_text = []

    for block in data.get(
        "blocks",
        []
    ):

        if "lines" not in block:
            continue

        lines_text = []

        for line in block["lines"]:

            line_parts = []

            for span in line.get(
                "spans",
                []
            ):

                text = span.get(
                    "text",
                    ""
                )

                font_name = span.get(
                    "font",
                    ""
                )

                # --------------------------------------------
                # TCVN3 -> Unicode
                # --------------------------------------------

                if is_legacy_vietnamese_font(
                    font_name
                ):
                    text = tcvn3_to_unicode(
                        text
                    )

                line_parts.append(
                    text
                )

            # --------------------------------------------
            # Ghép các span thành một dòng
            # --------------------------------------------

            line_text = "".join(
                line_parts
            )

            # --------------------------------------------
            # Fix artifact legacy sau khi ghép span
            # --------------------------------------------

            line_text = fix_legacy_artifacts(
                line_text
            )

            if line_text.strip():

                lines_text.append(
                    line_text
                )

        if lines_text:

            blocks_text.append(
                "\n".join(
                    lines_text
                )
            )

    parsed_text = "\n\n".join(
        blocks_text
    )

    return normalize_extracted_text(
        parsed_text
    )


# ============================================================
# OCR preprocessing
# ============================================================

def prepare_image_for_ocr(image):
    """
    Tiền xử lý nhẹ ảnh trước OCR.

    Chỉ:
    - chuyển grayscale
    - tăng contrast tự động

    Không threshold mạnh vì tài liệu scan có chất lượng
    khác nhau và threshold cứng có thể làm mất dấu tiếng Việt.
    """

    gray = ImageOps.grayscale(
        image
    )

    gray = ImageOps.autocontrast(
        gray
    )

    return gray


# ============================================================
# OCR
# ============================================================

def ocr_page(page, dpi=300):
    """
    OCR một trang PDF bằng Tesseract.

    Ngôn ngữ:
        Vietnamese + English

    --psm 3:
        Tesseract tự nhận diện bố cục trang.

    preserve_interword_spaces:
        Hạn chế việc dính các từ vào nhau.
    """

    zoom = dpi / 72

    matrix = pymupdf.Matrix(
        zoom,
        zoom
    )

    pix = page.get_pixmap(
        matrix=matrix,
        alpha=False
    )

    image = Image.open(
        BytesIO(
            pix.tobytes(
                "png"
            )
        )
    )

    image = prepare_image_for_ocr(
        image
    )

    text = pytesseract.image_to_string(
        image,
        lang="vie+eng",
        config=(
            "--oem 3 "
            "--psm 3 "
            "-c preserve_interword_spaces=1"
        )
    )

    return normalize_extracted_text(
        text
    )


# ============================================================
# Check watermark-only text layer
# ============================================================

def is_watermark_only(text):
    """
    Kiểm tra text layer có thực sự chứa nội dung hay
    chỉ chứa watermark.

    Trường hợp đã gặp:

        SRC-02
        SRC-03

    Text layer chỉ có:
        www.thuvien247.net

    trong khi nội dung sách nằm trong ảnh.

    Khi đó parser phải chuyển sang OCR.
    """

    if not text:
        return True

    without_watermark = (
        remove_known_watermark_lines(
            text
        )
    )

    # --------------------------------------------------------
    # Bỏ whitespace và punctuation.
    #
    # Nếu không còn chữ/số nào thì text layer
    # không có nội dung thực.
    # --------------------------------------------------------

    meaningful = re.sub(
        r"[\W_]+",
        "",
        without_watermark,
        flags=re.UNICODE
    )

    return len(
        meaningful
    ) == 0


# ============================================================
# PDF parser
# ============================================================

def parse_pdf(filepath):
    """
    Parse PDF theo hai nhánh.

    NHÁNH 1
    -------
    PDF có text layer thực:

        PyMuPDF
            ↓
        detect font
            ↓
        TCVN3 -> Unicode nếu cần
            ↓
        fix legacy artifact
            ↓
        remove watermark

    NHÁNH 2
    -------
    PDF scan hoặc text layer chỉ có watermark:

        render page
            ↓
        grayscale/autocontrast
            ↓
        Tesseract OCR vie+eng
            ↓
        fix artifact
            ↓
        remove watermark

    Output:

        [
            {
                "page_or_section": "trang 1",
                "raw_text": "..."
            }
        ]
    """

    doc = pymupdf.open(
        filepath
    )

    results = []

    try:

        for page_num, page in enumerate(
            doc,
            start=1
        ):

            # --------------------------------------------------
            # Lấy text layer thô
            # --------------------------------------------------

            raw_text_layer = page.get_text(
                "text"
            ).strip()

            # --------------------------------------------------
            # Có text layer thực
            # --------------------------------------------------

            if (
                raw_text_layer
                and not is_watermark_only(
                    raw_text_layer
                )
            ):

                parsed_page = extract_pdf_page(
                    page
                )

                if parsed_page.strip():

                    results.append({
                        "page_or_section":
                            f"trang {page_num}",

                        "raw_text":
                            parsed_page
                    })

                    # Đã lấy được text hợp lệ,
                    # không cần OCR trang này.
                    continue

            # --------------------------------------------------
            # Không có text layer thực
            # hoặc chỉ có watermark
            # --------------------------------------------------

            print(
                f"OCR: {filepath} "
                f"- trang {page_num}"
            )

            ocr_text = ocr_page(
                page
            )

            if ocr_text.strip():

                results.append({
                    "page_or_section":
                        f"trang {page_num}",

                    "raw_text":
                        ocr_text
                })

    finally:

        doc.close()

    return results


# ============================================================
# HTML parser
# ============================================================

def parse_html(filepath):
    """
    Parse HTML theo:
        h1
        h2
        h3
        p
    """

    with open(
        filepath,
        "r",
        encoding="utf-8"
    ) as f:

        soup = BeautifulSoup(
            f,
            "lxml"
        )

    results = []

    for i, section in enumerate(
        soup.find_all(
            [
                "h1",
                "h2",
                "h3",
                "p"
            ]
        ),
        start=1
    ):

        text = section.get_text(
            separator=" ",
            strip=True
        )

        text = normalize_extracted_text(
            text
        )

        if text:

            results.append({
                "page_or_section":
                    f"mục {i}",

                "raw_text":
                    text
            })

    return results


# ============================================================
# DOCX parser
# ============================================================

def parse_docx(filepath):
    """
    Parse DOCX theo từng paragraph.
    """

    doc = DocxDocument(
        filepath
    )

    results = []

    for i, para in enumerate(
        doc.paragraphs,
        start=1
    ):

        text = normalize_extracted_text(
            para.text
        )

        if text:

            results.append({
                "page_or_section":
                    f"đoạn {i}",

                "raw_text":
                    text
            })

    return results


# ============================================================
# File router
# ============================================================

def parse_file(filepath):
    """
    Router chọn parser theo phần mở rộng file.

    Hiện hỗ trợ:
        PDF
        HTML / HTM
        DOCX
    """

    ext = Path(
        filepath
    ).suffix.lower()

    if ext == ".pdf":

        return parse_pdf(
            filepath
        )

    if ext in (
        ".html",
        ".htm"
    ):

        return parse_html(
            filepath
        )

    if ext == ".docx":

        return parse_docx(
            filepath
        )

    raise ValueError(
        f"Định dạng không hỗ trợ: {ext}"
    )