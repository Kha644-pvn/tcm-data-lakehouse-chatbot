"""Interpret the current question without treating conversation turns as evidence."""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, model_validator

from rag.answer_output_guard import fold
from rag.config import MAX_HISTORY_MESSAGE_CHARS, MAX_HISTORY_SOURCES
from rag.ollama_client import OllamaUnavailable, chat_for_interpretation
from rag.symptom_intake import reference_scope

SourceValue = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


class SourceReference(BaseModel):
    source_label: str = Field(pattern=r"^SOURCE-[1-9][0-9]{0,2}$")
    document_id: SourceValue
    version: SourceValue
    manifest_id: SourceValue
    passage_id: SourceValue
    page_or_section: SourceValue


def unique_page_source(question, sources):
    labels = {f"SOURCE-{int(label)}" for label in SOURCE_LABEL.findall(question)}
    matches = [
        source for source in sources if not labels or source.source_label in labels
    ]
    return matches[0] if len(matches) == 1 and len(labels) <= 1 else None


class HistoryMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: Literal["user", "assistant"]
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_HISTORY_MESSAGE_CHARS)]
    status: Literal["needs_clarification"] | None = None
    sources: list[SourceReference] = Field(default_factory=list, max_length=MAX_HISTORY_SOURCES)

    @model_validator(mode="after")
    def validate_assistant_metadata(self):
        if (self.role == "user" or self.status == "needs_clarification") and self.sources:
            raise ValueError("Chỉ lượt assistant có câu trả lời mới được đính kèm nguồn.")
        if self.role == "user" and self.status is not None:
            raise ValueError("status chỉ dùng cho lượt assistant.")
        if len({source.source_label for source in self.sources}) != len(self.sources):
            raise ValueError("Nhãn nguồn trong một lượt phải duy nhất.")
        return self


class SearchIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["search"]
    standalone_query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class ClarifyIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["clarify"]
    clarification: Annotated[str, StringConstraints(strip_whitespace=True, min_length=4, max_length=300,
                                                    pattern=r"^[^?\r\n]+\?$")]


MODEL_INTENT = TypeAdapter(SearchIntent | ClarifyIntent)
INTENT_SCHEMA = MODEL_INTENT.json_schema()
INTENT_SCHEMA["oneOf"] = INTENT_SCHEMA.pop("anyOf")


@dataclass(frozen=True)
class SearchQuestion:
    query: str
    source: SourceReference | None = None
    evidence_terms: tuple[str, ...] = ()
    medication_choice: bool = False


@dataclass(frozen=True)
class ClarifyingQuestion:
    question: str


SOURCE_LABEL = re.compile(r"\[?\b(?:source|nguồn|nguon)[-:\s]+([0-9]{1,3})\b\]?", re.IGNORECASE)
SOURCE_REFERENCE = re.compile(r"\b(?:nguon|trich dan|tai lieu|doan|trang) (?:do|nay|vua (?:dan|neu|trich))\b")
SOURCE_LOCATION = re.compile(r"\b(?:trang nao|muc nao|trich o dau)\b")
REFERENCE = re.compile(
    r"\b(?:bai(?: thuoc)?|thuoc|benh|chung|trieu chung|tinh huong|truong hop|noi dung|phan) (?:do|nay|vua neu)\b"
    r"|\b(?:nhu tren|o tren|cai do|cai nay|no la gi|vua noi|tiep tuc|noi them|giai thich them)\b"
)
FACETS = (r"trieu chung|dau hieu|nguyen nhan|bieu hien|chan doan|phan loai|dieu tri|"
          r"cach dung|lieu luong|tac dung|chong chi dinh|bang chung")
FACET_ONLY = re.compile(
    rf"^(?:con )?(?:ve )?(?:{FACETS})"
    r"(?: (?:thi sao|la gi|gom nhung gi|nhu the nao|the nao|do dau))?[?.!]*$"
)
EXPLICIT_FACET = re.compile(rf"^(?:the )?con (?:{FACETS}) (?:cua|doi voi|ve) .+")
FOLLOW_UP = re.compile(r"^(?:con\b|the con\b|vay\b|the thi\b|"
                       r"y toi la\b|toi muon noi den\b|toi noi nham\b|them thong tin\b|bo sung\b|"
                       r"toi chi hoi\b|chi xet\b)")
CONDITIONAL_FOLLOW_UP = re.compile(r"^(?:neu|voi|(?:trong )?truong hop)\b.*\b(?:thi sao|thi the nao|co khac khong)[?.!]*$")
EXPLICIT_CORRECTION = re.compile(
    r"^(?:y toi la|toi muon noi den) .{3,}[,;.]\s*(?:toi muon (?:xem|biet|tra)|cho toi (?:xem|biet)) .+"
)
WORK_TYPE = r"bài thuốc|bài|tài liệu|nguồn"
WORK_REFERENCE = re.compile(rf"\b(?:{WORK_TYPE})\s+(?:đó|này)\b", re.IGNORECASE)
NAMED_WORKS = re.compile(
    rf"\b(?P<kind>{WORK_TYPE})\s+(?P<first>[^.,?!;:\r\n]{{1,80}}?)\s+(?:và|hoặc)\s+"
    r"(?P=kind)\s+(?P<second>[^.,?!;:\r\n]{1,80})(?=[.,?!;:\r\n]|$)",
    re.IGNORECASE,
)
ABBREVIATED_WORKS = re.compile(
    rf"\b(?P<kind>(?i:{WORK_TYPE}))\s+(?P<first>[A-Z][A-Z0-9-]*)\s+"
    r"(?:và|hoặc)\s+(?P<second>[A-Z][A-Z0-9-]*)\b"
)
GENERIC_CLARIFICATION = "Bạn muốn tra cứu chủ đề nào hoặc làm rõ thông tin nào trong tài liệu?"
SOURCE_CLARIFICATION = "Bạn muốn tra cứu tài liệu hoặc đoạn trích nào?"


def _source_reference(query: str, normalized: str, assistants: list[HistoryMessage], pending: bool):
    """Resolve turn-local labels and explicit identifiers before calling the model."""
    labels = {f"SOURCE-{int(label)}" for label in SOURCE_LABEL.findall(query)}
    refers_to_source = bool(SOURCE_REFERENCE.search(normalized))
    # A clarification may ask the user to select from the immediately preceding answer.
    answers = assistants[1:] if pending else assistants
    sources = answers[0].sources if answers else []
    if labels:
        candidates = [source for source in sources if source.source_label in labels]
        if len(candidates) != len(labels):
            return ClarifyingQuestion(SOURCE_CLARIFICATION)
    else:
        def mentions(identifier: str) -> bool:
            return bool(re.search(rf"(?<![\w-]){re.escape(identifier)}(?![\w-])", query, re.IGNORECASE))

        # Passage IDs are stable across turns, unlike display labels.
        candidates = []
        for answer in assistants:
            candidates = [source for source in answer.sources if mentions(source.passage_id)]
            if candidates:
                break
        if not candidates and (refers_to_source or pending or SOURCE_LOCATION.search(normalized)):
            candidates = [source for source in sources if mentions(source.document_id)]
        if not candidates and refers_to_source:
            candidates = sources

    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1:
        choices = ", ".join(f"[{source.source_label}]" for source in candidates)
        return ClarifyingQuestion(f"Bạn muốn xem nguồn nào ở lượt trước ({choices})?")
    return None


def _explicit_work_choices(query: str, history: list[HistoryMessage], pending: bool):
    """Handle explicitly listed works and an exact selection from a prior question."""
    if pending and len(history) >= 2 and history[-1].role == "assistant" and history[-2].role == "user":
        prior = history[-2].content
        choice = fold(query).strip(".?!")
        options = re.split(r"\s+(?:hay|hoac)\s+", fold(history[-1].content).rstrip("?"), maxsplit=1)
        if (WORK_REFERENCE.search(prior) and len(options) == 2
                and (choice == options[1] or options[0].endswith(" " + choice))):
            return SearchQuestion(WORK_REFERENCE.sub(lambda _: query.strip().rstrip(".?!"), prior, count=1))

    if WORK_REFERENCE.search(query):
        for message in reversed(history[-2:]):
            match = NAMED_WORKS.search(message.content) or ABBREVIATED_WORKS.search(message.content)
            if match:
                kind = match["kind"].lower()
                first, second = match["first"].strip(), match["second"].strip()
                if fold(first) != fold(second):
                    return ClarifyingQuestion(f"Bạn muốn xem {kind} {first} hay {kind} {second}?")
    return None


def interpret_question(query: str, history: list[HistoryMessage] | None) -> SearchQuestion | ClarifyingQuestion:
    """Return a retrieval query with an optional source, or one clarification."""
    if history is None:
        if FACET_ONLY.fullmatch(fold(query)):
            return ClarifyingQuestion(GENERIC_CLARIFICATION)
        return SearchQuestion(query, evidence_terms=reference_scope(query))

    normalized = fold(query)
    assistants = [message for message in reversed(history) if message.role == "assistant"]
    pending = bool(assistants and assistants[0].status == "needs_clarification")
    source = _source_reference(query, normalized, assistants, pending)
    if isinstance(source, ClarifyingQuestion):
        return source
    if source is not None:
        # Drop the old label from the retrieval query and identify the current passage by metadata.
        prior_question = next((m.content for m in reversed(history) if m.role == "user"), "") if pending else ""
        request = SOURCE_LABEL.sub("nguồn đã chọn", " ".join(filter(None, (prior_question, query))))
        return SearchQuestion(
            f"{request} (tài liệu {source.document_id}, {source.page_or_section})", source
        )

    explicit_choice = _explicit_work_choices(query, history, pending)
    if explicit_choice is not None:
        return explicit_choice

    refers_back = bool(REFERENCE.search(normalized) or SOURCE_REFERENCE.search(normalized))
    if not refers_back and not SOURCE_LABEL.search(query) and (scope := reference_scope(query)):
        return SearchQuestion(query, evidence_terms=scope)
    if not refers_back and EXPLICIT_FACET.match(normalized):
        return SearchQuestion(query)

    dependent = bool(FACET_ONLY.fullmatch(normalized) or refers_back or FOLLOW_UP.match(normalized)
                     or CONDITIONAL_FOLLOW_UP.fullmatch(normalized) or pending)
    if not dependent:
        return SearchQuestion(query)

    if history:
        payload = [message.model_dump(exclude_defaults=True) for message in history]
        try:
            raw = chat_for_interpretation(query, payload, INTENT_SCHEMA)
            result = MODEL_INTENT.validate_json(raw)
        except (OllamaUnavailable, ValidationError):
            pass
        else:
            if isinstance(result, ClarifyIntent) and not SOURCE_LABEL.search(result.clarification):
                return ClarifyingQuestion(result.clarification)
            if isinstance(result, SearchIntent):
                resolved = fold(result.standalone_query)
                if not (FACET_ONLY.fullmatch(resolved) or REFERENCE.search(resolved)
                        or SOURCE_REFERENCE.search(resolved) or SOURCE_LABEL.search(result.standalone_query)
                        or resolved == normalized and (FOLLOW_UP.match(normalized)
                                                      or CONDITIONAL_FOLLOW_UP.fullmatch(normalized) or pending)):
                    return SearchQuestion(result.standalone_query)

    if not refers_back and EXPLICIT_CORRECTION.match(normalized):
        return SearchQuestion(query)
    return ClarifyingQuestion(GENERIC_CLARIFICATION)
