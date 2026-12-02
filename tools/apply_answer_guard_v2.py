"""Apply a focused patch to the previously supplied V1 answer service.

Abort on unexpected local source rather than overwrite user edits. Keep backups.
Run from project root: python -m tools.apply_answer_guard_v2
"""
from __future__ import annotations

from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent.parent
SERVICE = ROOT / "rag" / "answer_service.py"
OLLAMA = ROOT / "rag" / "ollama_client.py"
BACKUP = ROOT / "checkpoints" / "answer_guard_before_v2"


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if text.count(old) != 1:
        raise RuntimeError(f"Unexpected {label}: expected 1 anchor, found {text.count(old)}. No files changed.")
    return text.replace(old, new, 1)


def main():
    old_service = SERVICE.read_text(encoding="utf-8-sig")
    old_ollama = OLLAMA.read_text(encoding="utf-8-sig")
    if "from rag.answer_output_guard import check_answer_output" in old_service:
        print("ANSWER GUARD V2: ALREADY APPLIED")
        return

    service = replace_once(
        old_service,
        "from rag.answer_quality import classify_answer_consistency",
        "from rag.answer_quality import classify_answer_consistency\nfrom rag.answer_output_guard import check_answer_output",
        "answer_service import",
    )
    service = replace_once(
        service,
        '    last_consistency = "normal"',
        '    last_consistency = "normal"\n    last_guard_issues: list[str] = []',
        "answer_service state",
    )
    service = replace_once(
        service,
        "        if labels:\n            cited_sources = [source_by_label[label] for label in labels]",
        "        if labels:\n"
        "            last_guard_issues = check_answer_output(\n"
        "                answer=normalized, query=query_text, citations=labels,\n"
        "                context=package['context'],\n"
        "            )\n"
        "            if last_guard_issues:\n"
        "                last_reason = 'answer_quality_guard_failed'\n"
        "                continue\n"
        "            cited_sources = [source_by_label[label] for label in labels]",
        "answer_service citation gate",
    )
    service = replace_once(
        service,
        '                "answer_consistency": "no_mixed_abstention",',
        '                "answer_consistency": "no_mixed_abstention",\n'
        '                "output_guard": "no_heuristic_issues_detected_not_medically_verified",',
        "answer_service answered return",
    )
    service = replace_once(
        service,
        '        "invalid_citations": last_invalid,',
        '        "invalid_citations": last_invalid,\n'
        '        "answer_guard_issues": last_guard_issues,',
        "answer_service review return",
    )

    ollama = replace_once(
        old_ollama,
        '        "Trả lời tiếng Việt súc tích, có dẫn nguồn hợp lệ."',
        '        "Không dùng bảng hoặc các thẻ [TABLE], [TITLE], [ROW], [CONTENT]. "\n'
        '        "Nếu câu hỏi hỏi nguyên nhân hay triệu chứng của một bệnh cụ thể, "\n'
        '        "chỉ lấy bằng chứng mô tả trực tiếp bệnh đó; không thay bằng lý luận "\n'
        '        "nguyên nhân bệnh nói chung. Không suy đoán thêm dấu hiệu, màu lưỡi, "\n'
        '        "mạch tượng hoặc lời giải thích không có trong nguồn được dẫn. "\n'
        '        "Không kết thúc câu ở giữa một ý. Trả lời bằng văn xuôi ngắn gọn. "\n'
        '        "Trả lời tiếng Việt súc tích, có dẫn nguồn hợp lệ."',
        "ollama system prompt",
    )
    ollama = replace_once(
        ollama,
        '    elif retry_reason == "model_abstained":',
        '    elif retry_reason == "answer_quality_guard_failed":\n'
        '        user_prompt += (\n'
        '            "\\n\\nCÂU TRẢ LỜI LƯỢT TRƯỚC CÓ VẤN ĐỀ CHẤT LƯỢNG: "\n'
        '            "không dùng ký hiệu bảng, không kết thúc câu giữa chừng, "\n'
        '            "không thêm màu lưỡi/mạch tượng hoặc nguyên nhân thiếu bằng chứng. "\n'
        '            "Chỉ dùng dữ kiện xuất hiện trực tiếp ở SOURCE được dẫn. "\n'
        '            "Nếu không đủ bằng chứng, từ chối không trích nguồn."\n'
        '        )\n'
        '    elif retry_reason == "model_abstained":',
        "ollama retry clause",
    )

    # All validation above succeeds before either on-disk source is replaced.
    BACKUP.mkdir(parents=True, exist_ok=True)
    for path in (SERVICE, OLLAMA):
        backup = BACKUP / path.name
        if not backup.exists():
            shutil.copy2(path, backup)
    SERVICE.write_text(service, encoding="utf-8")
    OLLAMA.write_text(ollama, encoding="utf-8")
    print("ANSWER GUARD V2 PATCH: APPLIED")
    print("Backup:", BACKUP)


if __name__ == "__main__":
    main()
