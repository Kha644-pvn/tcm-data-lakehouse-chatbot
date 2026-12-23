"""Resolve a turn from server-owned conversation state and retained sources."""
import re
from collections import deque
from dataclasses import dataclass, replace
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter, ValidationError, model_validator

from rag.answer_output_guard import fold
from rag.conversation import (
    ClarifyIntent, ClarifyingQuestion, FACET_ONLY, GENERIC_CLARIFICATION, SOURCE_CLARIFICATION,
    REFERENCE, SOURCE_LABEL, SOURCE_LOCATION, SOURCE_REFERENCE, SearchQuestion, SourceReference, interpret_question,
    unique_page_source,
)
from rag.config import history_size
from rag.community_question import FORMULA_DETAILS, FORMULA_REFERENCE, LUNG_YIN, reference_request
from rag.document_transcription import TOPIC, context_query, is_personal
from rag.knowledge_lookup import relationship_request
from rag.ollama_client import chat_for_session
from rag.page_lookup import page_request
from rag.section_question import (
    BARE_TOPIC, MEDICATION_TOPIC, IngredientQuestion, TopicSelection, disease_comparison, ingredient_question,
    ingredient_uses, section_question,
    topic_declaration,
)
from rag.symptom_intake import IntakeReply, SymptomState, assess_symptoms, reference_scope
from rag.treatment_lookup import identity, medication_request, short_request, subject_candidates

MAX_TURNS = 64
RECENT_TURNS = 4
ARCHIVE_TURNS = 12
PROMPT_MEMORY_CHARS = 8000
FIRST_SOURCE = re.compile(r"\b(?:nguon|trich dan) (?:dau tien|so mot)\b")
PASSAGE_ID = re.compile(r"\bPSG-[a-z0-9]+\b", re.IGNORECASE)
# These complete forms provide enough information even when a small model overuses the prior topic.
DIRECT_TOPIC = re.compile(
    r"^(?:tài liệu|giáo trình|sách)\s+(?:mô tả|trình bày|nói|đề cập)\s+(?:về\s+)?"
    r"(?P<topic>.+?)\s+(?:như thế nào|thế nào|ra sao|gồm những gì)[?.!]*$",
    re.IGNORECASE,
)
ONLY_SECTION = re.compile(
    r"^chỉ\s+(?:(?:lấy|xét|xem)\s+)?(?:phần|thể)\s+(?P<section>.+?)(?:\s+nhé)?[?.!]*$",
    re.IGNORECASE,
)

ShortText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
QueryText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)]


class SourceChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    turn: int = Field(ge=1, strict=True)
    label: str = Field(pattern=r"^SOURCE-[1-9][0-9]{0,2}$")


class SearchPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["search"]
    action: Literal["new", "follow_up", "correction", "return", "source"]
    topic: ShortText
    conditions: list[ShortText] = Field(max_length=5)
    query: QueryText
    source: SourceChoice | None = None

    @model_validator(mode="after")
    def check_source(self):
        if (self.action == "source") != (self.source is not None):
            raise ValueError("Khi hỏi về nguồn, cần chỉ rõ lượt và nhãn đã thấy.")
        return self


class SymptomIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    intent: Literal["symptom_intake"]


SESSION_PLAN = TypeAdapter(SearchPlan | ClarifyIntent | SymptomIntent)
SESSION_SCHEMA = SESSION_PLAN.json_schema()
SESSION_SCHEMA["oneOf"] = SESSION_SCHEMA.pop("anyOf")


@dataclass(frozen=True)
class _Turn:
    number: int
    question: str
    answer: str
    status: str
    plan: SearchPlan | None
    sources: tuple[SourceReference, ...]
    treatment_choices: tuple[str, ...] = ()
    symptom_intake: bool = False


class Dialogue:
    def __init__(self):
        self._turns: deque[_Turn] = deque(maxlen=MAX_TURNS)
        self._next_turn = 1
        self._symptoms: SymptomState | None = None

    def respond(self, question, answer, **options):
        """Resolve, call the existing RAG pipeline and commit a completed turn."""
        relationship = relationship_request(question)
        intake = assess_symptoms(question, self._symptoms, academic_relation=bool(relationship))
        document_ids = options.get("document_ids")
        if options.get("document_id"):
            document_id = options["document_id"]
            document_ids = [document_id] if document_ids is None or document_id in document_ids else []
        active = self._active_plan()
        bare = BARE_TOPIC.fullmatch(fold(question).rstrip(" ?."))
        bare_options = ()
        if (active and not self._symptoms and bare and not self._turns[-1].treatment_choices
                and (not intake or intake.status == "needs_clarification")):
            bare_options = subject_candidates(bare["topic"], previous_topic=active.topic, document_ids=document_ids)
        if bare_options:
            interpretation, plan = self._select_topic(question, bare_options)
        elif intake:
            interpretation, plan = intake, None
        else:
            interpretation, plan = self._resolve(question, document_ids, active, relationship)
        result = answer(query_text=question, interpretation=interpretation, **options)
        is_intake = isinstance(interpretation, IntakeReply)
        if is_intake and result.get("answer_origin") == "symptom_reference":
            previous_count = self._symptoms.questions if self._symptoms else 0
            self._symptoms = replace(interpretation.state, pending=None, questions=previous_count)
        else:
            self._symptoms = interpretation.state if is_intake else None
        sources = tuple(self._valid_source(item) for item in result.get("sources", []))
        status = result["status"]
        treatment_choices = tuple(result.get("treatment_choices", ()))
        if status == "needs_clarification" and not treatment_choices:
            plan = None
        turn = _Turn(
            number=self._next_turn, question="" if is_intake else question,
            answer="" if is_intake else (result.get("answer") or "")[:1600],
            status=status, plan=plan, sources=tuple(source for source in sources if source is not None),
            treatment_choices=treatment_choices,
            symptom_intake=is_intake,
        )
        self._turns.append(turn)
        self._next_turn += 1
        result["conversation"] = {"turn": turn.number}
        if plan is not None:
            result["conversation"].update(action=plan.action, topic=plan.topic, conditions=plan.conditions,
                                          search_query=interpretation.query)
        return result

    @staticmethod
    def _valid_source(item):
        try:
            return SourceReference.model_validate(item)
        except ValidationError:
            return None

    def _active_plan(self):
        for turn in reversed(self._turns):
            if turn.plan is not None or topic_declaration(turn.question):
                return turn.plan
        return None

    @staticmethod
    def _select_topic(question, choices):
        if len(choices) > 1:
            return ClarifyingQuestion(f"Bạn muốn tra cứu thể nào: {' hoặc '.join(choices[:4])}?"), None
        topic = choices[0]
        return TopicSelection(question, topic), SearchPlan(
            intent="search", action="new", topic=topic, conditions=[], query=question,
        )

    def _resolve(self, question, document_ids, active, relationship):
        prior_sources = self._turns[-1].sources if self._turns else ()
        if page := page_request(question, source=unique_page_source(question, prior_sources)):
            return page, None
        if relationship:
            return relationship, None
        if comparison := disease_comparison(question):
            return comparison, None
        if uses := ingredient_uses(question):
            return uses, None
        last = self._turns[-1] if self._turns else None
        previous_topic = active.topic if active else ""
        if active:
            for condition in active.conditions:
                if fold(condition) not in fold(previous_topic):
                    previous_topic += f" thể {condition}"
        if subject := topic_declaration(question):
            choices = subject_candidates(subject, previous_topic=previous_topic, document_ids=document_ids)
            return self._select_topic(question, choices or (subject,))
        if member := ingredient_question(question):
            if active and is_personal(active.query) and not member.topic:
                return ClarifyingQuestion("Bạn muốn đối chiếu thành phần trong mục thuốc của tài liệu nào?"), None
            prefix = MEDICATION_TOPIC.match(fold(previous_topic))
            anchor = previous_topic[prefix.end():] if prefix else previous_topic
            choices = subject_candidates(member.topic, previous_topic=anchor, document_ids=document_ids) if member.topic else ()
            if len(choices) > 1:
                return ClarifyingQuestion(f"Bạn muốn kiểm tra vị thuốc trong mục nào: {' hoặc '.join(choices[:4])}?"), None
            topic = (choices[0] if choices else member.topic) or anchor
            if not topic:
                return ClarifyingQuestion("Bạn muốn kiểm tra vị này trong bài thuốc của bệnh hoặc thể nào?"), None
            follow_up = bool(active and (not member.topic or identity(topic) == identity(anchor)))
            lookup = IngredientQuestion(topic, member.ingredient)
            return lookup, SearchPlan(
                intent="search", action="follow_up" if follow_up else "new",
                topic=topic, conditions=[], query=lookup.query,
            )
        section = section_question(question, previous_topic=previous_topic)
        chapter = reference_request(
            question, previous_topic=active.topic if active else "",
            formula_source=bool(last and last.plan and last.plan.topic == LUNG_YIN and any(
                source.document_id == "SRC-05" and source.page_or_section == "trang 443"
                for source in last.sources
            )),
        )
        if chapter and not (section and section.kind == "symptoms" and section.patterns_requested):
            return chapter, SearchPlan(
                intent="search", action="follow_up" if chapter.follow_up else "new", topic=chapter.topic,
                conditions=["phế âm hư"] if chapter.topic == LUNG_YIN else [], query=chapter.query,
            )
        if section:
            if not section.topic:
                return ClarifyingQuestion(GENERIC_CLARIFICATION), None
            if section.follow_up:
                topic, conditions = active.topic, active.conditions
            elif section.kind == "symptoms" and (scope := reference_scope(question)) and len(scope) > 1:
                topic, *conditions = scope
            else:
                topic, conditions = section.topic, []
            return section, SearchPlan(
                intent="search", action="follow_up" if section.follow_up else "new",
                topic=topic, conditions=conditions, query=section.query,
            )
        normalized = fold(question)
        if active and active.topic == LUNG_YIN and FORMULA_REFERENCE.search(normalized) and FORMULA_DETAILS.search(normalized):
            return ClarifyingQuestion("Lượt trước chưa xác minh được mục thuốc. Bạn muốn đối chiếu lại trong giáo trình không?"), None
        previous = (last.question, last.plan.query if last.plan else "") if last else ()
        exact_query = context_query(question, *previous)
        if exact_query is not None and not SOURCE_LABEL.search(question):
            plan = SearchPlan(
                intent="search",
                action="new" if exact_query == question else "follow_up",
                topic=TOPIC,
                conditions=[],
                query=exact_query,
            )
            return SearchQuestion(exact_query), plan
        if last and last.treatment_choices and last.plan:
            reply = re.sub(r"^(?:toi chon|cho minh xem|the) ", "", identity(question))
            choices = [choice for choice in last.treatment_choices if reply and (
                identity(choice) == reply or identity(choice).endswith(" " + reply)
            )]
            if len(choices) == 1:
                requested = last.plan.model_copy(update={
                    "action": "follow_up", "query": f"{last.plan.query.rstrip('?.!')} {choices[0]}",
                    "conditions": choices, "source": None,
                })
                return SearchQuestion(f"Thuốc điều trị {requested.query}", medication_choice=True), requested
        if not active and (FACET_ONLY.fullmatch(normalized) or short_request(question)):
            return ClarifyingQuestion(GENERIC_CLARIFICATION), None
        if medication_request(question) and not (SOURCE_LABEL.search(question) or SOURCE_REFERENCE.search(normalized)):
            if active and short_request(question):
                context = ", ".join([active.topic, *active.conditions])
                if last and (is_personal(last.question) or is_personal(active.query)):
                    context += ", tình huống cá nhân"
                query = f"{question} ({context})"
                plan = active.model_copy(update={"action": "follow_up", "query": query, "source": None})
            else:
                query = question
                plan = SearchPlan(intent="search", action="new", topic=question[:120], conditions=[], query=query)
            return SearchQuestion(query), plan
        try:
            plan = self._explicit_source(question) or self._explicit_topic(question, active)
            if plan is None:
                raw = chat_for_session(question, self._context(question), SESSION_SCHEMA)
                plan = SESSION_PLAN.validate_json(raw)
        except ValidationError:
            if self._turns:
                return ClarifyingQuestion(GENERIC_CLARIFICATION), None
            return interpret_question(question, []), None
        if isinstance(plan, ClarifyIntent):
            return ClarifyingQuestion(plan.clarification), None
        if isinstance(plan, SymptomIntent):
            if intake := assess_symptoms(question, force_intake=True):
                return intake, None
            return SearchQuestion(question), None

        plan = plan.model_copy(update={"conditions": [
            condition for condition in plan.conditions if not FACET_ONLY.fullmatch(fold(condition))
        ]})
        if (
            active and plan.action == "new" and REFERENCE.search(fold(question))
            and fold(active.topic) in fold(plan.topic)
        ):
            plan = plan.model_copy(update={"action": "follow_up", "topic": active.topic})
        source = None
        if plan.source is not None:
            turn = next((turn for turn in self._turns if turn.number == plan.source.turn), None)
            source = next((item for item in turn.sources if item.source_label == plan.source.label), None) if turn else None
            explicit_labels = {f"SOURCE-{int(label)}" for label in SOURCE_LABEL.findall(question)}
            if source is None or (explicit_labels and explicit_labels != {source.source_label}):
                return ClarifyingQuestion(SOURCE_CLARIFICATION), None
            if turn.plan:
                plan = plan.model_copy(update={"topic": turn.plan.topic, "conditions": turn.plan.conditions})
            # Pass IDs already verified against the conversation to the existing scope check.
            query = SOURCE_LABEL.sub("nguồn đã chọn", plan.query)
            query = f"{query} (tài liệu {source.document_id}, {source.page_or_section})"
        else:
            if SOURCE_LABEL.search(plan.query) or SOURCE_LABEL.search(question):
                return ClarifyingQuestion(SOURCE_CLARIFICATION), None
            if plan.action == "return":
                previous = next((
                    turn.plan for turn in reversed(self._turns)
                    if turn.plan and fold(turn.plan.topic) == fold(plan.topic)
                ), None)
                if previous is None:
                    return ClarifyingQuestion("Bạn muốn quay lại chủ đề nào đã trao đổi?"), None
                plan = plan.model_copy(update={"topic": previous.topic, "conditions": previous.conditions})
            elif plan.action == "follow_up" and active and fold(active.topic) == fold(plan.topic):
                conditions = list(dict.fromkeys([*active.conditions, *plan.conditions]))[:5]
                plan = plan.model_copy(update={"topic": active.topic, "conditions": conditions})
            query = plan.query
        terms = () if source is not None else (plan.topic, *plan.conditions)
        missing = [term for term in terms if fold(term) not in fold(query)]
        if missing:
            query = f"{query} (phạm vi: {', '.join(missing)})"
        return SearchQuestion(query, source, terms), plan

    def _explicit_topic(self, question, active):
        normalized = fold(question)
        if REFERENCE.search(normalized) or SOURCE_REFERENCE.search(normalized):
            return None
        if not SOURCE_LABEL.search(question) and (scope := reference_scope(question)):
            topic, *conditions = scope
            return SearchPlan(intent="search", action="new", topic=topic, conditions=conditions, query=question)
        direct = DIRECT_TOPIC.fullmatch(question.strip())
        if direct and 2 <= len(direct["topic"].strip()) <= 120:
            topic = direct["topic"].strip()
            if FACET_ONLY.fullmatch(fold(topic)):
                return None
            same_topic = active and fold(active.topic) == fold(topic)
            return SearchPlan(
                intent="search", action="follow_up" if same_topic else "new",
                topic=topic, conditions=active.conditions if same_topic else [], query=question,
            )
        restriction = ONLY_SECTION.fullmatch(question.strip())
        if active and not active.conditions and restriction and 2 <= len(restriction["section"].strip()) <= 120:
            section = restriction["section"].strip()
            if not FACET_ONLY.fullmatch(fold(section)):
                query = f"{active.query.rstrip('?.!')} (chỉ phần {section})?"
                if len(query) <= 1000:
                    return SearchPlan(
                        intent="search", action="correction", topic=active.topic,
                        conditions=[section], query=query,
                    )
        return None

    def _explicit_source(self, question):
        """Bind unambiguous location questions to an exact source already seen."""
        normalized = fold(question)
        if not SOURCE_LOCATION.search(normalized):
            return None
        ids = {item.casefold() for item in PASSAGE_ID.findall(question)}
        if len(ids) == 1:
            matches = ((turn, source) for turn in reversed(self._turns) for source in turn.sources
                       if source.passage_id.casefold() in ids)
        elif not ids and FIRST_SOURCE.search(normalized) and (
            "chu de ban dau" in normalized or normalized.startswith("nguon dau tien minh")
        ):
            matches = ((turn, source) for turn in self._turns for source in turn.sources)
        else:
            return None
        found = next(matches, None)
        if found is None:
            return None
        turn, source = found
        return SearchPlan(
            intent="search", action="source", topic=turn.plan.topic if turn.plan else source.document_id,
            conditions=turn.plan.conditions if turn.plan else [], query="Đoạn tài liệu đã xem nằm ở trang nào?",
            source=SourceChoice(turn=turn.number, label=source.source_label),
        )

    def _context(self, question):
        turns = [turn for turn in self._turns if not turn.symptom_intake]
        plan = self._active_plan()
        active = next((turn for turn in reversed(turns) if plan is not None and turn.plan is plan), None)
        pending = None
        if turns and turns[-1].status == "needs_clarification":
            original = turns[-1].question
            for turn in reversed(turns[:-1]):
                if turn.status != "needs_clarification":
                    break
                original = turn.question
            pending = {"user": original, "question": turns[-1].answer}
        recent = turns[-RECENT_TURNS:]
        earlier = turns[:-RECENT_TURNS]
        words = {word for word in fold(question).split() if len(word) >= 3}

        def relevance(turn):
            topic = turn.plan.topic if turn.plan else ""
            # Prefer explicit topic overlap, then more recent turns with sources.
            return (len(words & set(fold(topic).split())), bool(turn.sources), turn.number)

        # Retain the opening turn when still in memory, plus useful older topics/sources.
        state = {
            "active": self._topic(active) if active else None,
            "pending": pending,
            "archive": [],
            "recent": [],
        }
        for turn in reversed(recent):
            state["recent"].insert(0, self._brief(turn, recent=True))
            if history_size([state]) > PROMPT_MEMORY_CHARS:
                state["recent"].pop(0)
                break
        candidates = earlier[:1] + sorted(earlier[1:], key=relevance, reverse=True)
        topics = set()
        for turn in candidates:
            group = (fold(turn.plan.topic), tuple(map(fold, turn.plan.conditions))) if turn.plan else turn.number
            if group in topics:
                continue
            state["archive"].append(self._brief(turn))
            if history_size([state]) > PROMPT_MEMORY_CHARS:
                state["archive"].pop()
                continue
            topics.add(group)
            if len(state["archive"]) >= ARCHIVE_TURNS:
                break
        state["archive"].sort(key=lambda row: row["turn"])
        return state

    @staticmethod
    def _topic(turn):
        return {"turn": turn.number, "topic": turn.plan.topic, "conditions": turn.plan.conditions}

    @staticmethod
    def _brief(turn, *, recent=False):
        row = {"turn": turn.number, "user": turn.question[:400 if recent else 180]}
        if turn.plan:
            row["topic"] = turn.plan.topic
            row["conditions"] = turn.plan.conditions
            row["previous_query"] = turn.plan.query[:300 if recent else 160]
        if recent:
            row["status"] = turn.status
            if turn.status in {"answered", "needs_clarification"}:
                row["reply"] = turn.answer[:240]
        if turn.sources:
            row["sources"] = [
                {"label": source.source_label, "document": source.document_id[:80],
                 "page": source.page_or_section[:100], "passage": source.passage_id[:80]}
                for source in turn.sources
            ]
        return row
