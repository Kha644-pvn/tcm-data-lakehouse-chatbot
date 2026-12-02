"""Normalize LLM table tags for display only; preserve source citations and factual text.

This module never changes medical claims or creates/remaps SOURCE labels.
"""
from __future__ import annotations

import re

_TABLE_OPEN = re.compile(r"^\s*\[TABLE\]\s*$", flags=re.IGNORECASE)
_TABLE_CLOSE = re.compile(r"\[/TABLE\]", flags=re.IGNORECASE)
_TITLE = re.compile(r"^\s*\[TITLE\s+([^\]\r\n]+)\]\s*$", flags=re.IGNORECASE)
_ROW_MARKER = re.compile(r"^\s*\[ROW\]\s*$", flags=re.IGNORECASE)
_CELL = re.compile(r"\[(COLUMN|ROW)\s+C(\d+):\s*([^\]]+)\]", flags=re.IGNORECASE)


def _cell_value(value: str) -> str:
    """Keep text, escaping only markdown table delimiters."""
    return re.sub(r"\s+", " ", str(value).strip()).replace("|", r"\|")


def to_display_markdown(raw_answer: str) -> str:
    """Render known [TABLE]/[COLUMN C1]/[ROW C1] syntax as Markdown.

    Unknown markup is preserved instead of silently deleting source content.
    """
    lines: list[str] = []
    column_count = 0
    in_table = False
    for raw_line in str(raw_answer or "").replace("\r\n", "\n").split("\n"):
        line = raw_line.strip()
        if not line:
            if not in_table:
                lines.append("")
            continue
        if _TABLE_OPEN.fullmatch(line):
            in_table = True
            continue
        if _ROW_MARKER.fullmatch(line):
            continue
        if _TABLE_CLOSE.search(line):
            in_table = False
            line = _TABLE_CLOSE.sub("", line).strip()
            if not line:
                continue

        title = _TITLE.fullmatch(line)
        if title:
            caption = re.sub(r"^COLUMNS\s*:\s*", "", title.group(1).strip(), flags=re.I)
            lines.append(f"**{caption}**")
            continue

        matches = list(_CELL.finditer(line))
        if matches:
            types = {m.group(1).upper() for m in matches}
            remaining = _CELL.sub("", line).strip()
            # Convert only when all bracketed cells have the same role, and
            # leftover text is just SOURCE citations, not arbitrary content.
            citation_only = (not remaining) or bool(
                re.fullmatch(r"(?:\[SOURCE-\d+\]\s*)+", remaining, flags=re.I)
            )
            if len(types) == 1 and citation_only:
                ordered = sorted(matches, key=lambda m: int(m.group(2)))
                values = [_cell_value(m.group(3)) for m in ordered]
                if "COLUMN" in types and len(values) >= 2:
                    column_count = len(values)
                    lines.append("| " + " | ".join(values) + " |")
                    lines.append("| " + " | ".join(["---"] * len(values)) + " |")
                elif "ROW" in types and len(values) >= 2:
                    # Legacy tables can also omit the surrounding [TABLE] tags.
                    while lines and not lines[-1]:
                        lines.pop()
                    lines.append("| " + " | ".join(values) + " |")
                elif "ROW" in types and len(values) == 1:
                    lines.append("- " + values[0])
                else:
                    lines.append(line)
                if remaining:
                    lines.append(remaining)
                continue

        lines.append(line)

    text = "\n".join(lines)
    return re.sub(r"\n[ \t]*\n[ \t]*\n+", "\n\n", text).strip()
