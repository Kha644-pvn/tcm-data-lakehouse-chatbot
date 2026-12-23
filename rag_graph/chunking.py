"""Keep headings, sentence boundaries and the original Silver passage key."""
import re

from rag.chunking import build_chunk_id

SENTENCE = re.compile(r"(?<=[.!?…])\s+(?=[A-ZÀ-ỸĐ])")
HEADING = re.compile(r"^(?:#{1,6}\s+|\d+(?:\.\d+)*[.)]?\s+)")


def semantic_chunks(text: str, *, limit: int = 1000, overlap: int = 160) -> list[str]:
    if not 0 <= overlap < limit or limit < 40:
        raise ValueError("Chunking requires 0 <= overlap < limit and limit >= 40.")
    sections = []
    heading = ""
    paragraphs = []
    lines = []

    def flush_paragraph():
        if lines:
            paragraphs.extend(SENTENCE.split(" ".join(lines)))
            lines.clear()

    for line in text.splitlines():
        line = line.strip()
        if not line:
            flush_paragraph()
        elif len(line) <= min(120, limit // 3) and (
            HEADING.match(line) or (line.isupper() and any(ch.isalpha() for ch in line))
        ):
            flush_paragraph()
            if paragraphs:
                sections.append((heading, paragraphs))
                heading, paragraphs = line, []
            elif heading and len(heading) + len(line) + 3 <= limit // 2:
                heading = f"{heading} / {line}"
            else:
                heading = line
        else:
            lines.append(line)
    flush_paragraph()
    if paragraphs:
        sections.append((heading, paragraphs))

    chunks = []
    for heading, sentences in sections:
        prefix = f"{heading}\n" if heading else ""
        budget = limit - len(prefix)
        window = []
        for sentence in sentences:
            # Split unusually long OCR sentences at a word boundary first.
            while len(sentence) > budget:
                cut = sentence.rfind(" ", 0, budget + 1)
                cut = cut if cut > 0 else budget
                if window:
                    chunks.append(prefix + " ".join(window))
                    window = []
                chunks.append(prefix + sentence[:cut].strip())
                sentence = sentence[cut:].lstrip()
            if not sentence:
                continue
            if window and len(" ".join([*window, sentence])) > budget:
                chunks.append(prefix + " ".join(window))
                tail = []
                for previous in reversed(window):
                    if len(" ".join([previous, *tail])) > overlap:
                        break
                    tail.insert(0, previous)
                while tail and len(" ".join([*tail, sentence])) > budget:
                    tail.pop(0)
                window = tail
            window.append(sentence)
        if window:
            chunks.append(prefix + " ".join(window))
    return chunks


def chunks_for_passage(passage: dict, version: str):
    keys = ("document_id", "manifest_id", "file_name", "page_or_section", "passage_id")
    identifiers = {key: str(passage[key]) for key in keys}
    for index, text in enumerate(semantic_chunks(passage["cleaned_text"])):
        yield {
            **identifiers, "version": version, "chunk_index": index, "chunk_text": text,
            "chunk_id": build_chunk_id(identifiers["passage_id"], index, text),
            "kind": "chunk",
        }
