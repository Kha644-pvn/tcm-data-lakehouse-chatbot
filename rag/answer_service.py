"""RAG answer generation with a checked citation-repair attempt.

Citation validity here means that the cited SOURCE labels exist in the retrieved
context. It does NOT establish that the answer is medically correct or entailed
by those sources.
"""
from __future__ import annotations

import os
import re
from collections.abc import Callable
from api.services.manifest_service import retired_source_ids

from rag.context_builder import build_context
from rag.answer_quality import classify_answer_consistency
from rag.answer_output_guard import check_answer_output, fold
from rag.context_quality import validate_context_package
from rag.community_question import ChapterRequest, reference_request
from rag.community_reference import answer_chapter
from rag.disease_comparison import compare_diseases
from rag.conversation import (
    SOURCE_LABEL, ClarifyingQuestion, HistoryMessage, SearchQuestion, interpret_question, unique_page_source,
)
from rag.knowledge_lookup import RelationshipRequest, answer_relationship, relationship_request
from rag.page_lookup import PageRequest, answer_page, page_request
from rag import document_transcription as transcription
from rag import treatment_lookup as treatment
from rag.hybrid_service import REAL_DOCS
from rag.medical_guidance import care_guidance
from rag.ollama_client import chat_with_evidence
from rag.section_question import (
    DiseaseComparison, IngredientQuestion, IngredientUses, SectionQuestion, TopicSelection, disease_comparison,
    ingredient_question, ingredient_uses, section_question, topic_declaration,
)
from rag.symptom_intake import IntakeReply, assess_symptoms
from rag.symptom_reference import compare_symptoms

# Accept a few common formatting differences while insisting on a source label:
# [SOURCE-1], [source 1], [Source: 1], [Nguồn 1], [Nguon-1].
# We only accept labels that really belong to this request's context.
CITE_RE = re.compile(
    r"\[\s*(?:source|nguồn|nguon)\s*[-:\s]*\s*(\d+)\s*\]",
    flags=re.IGNORECASE,
)
DOSAGE_DETAIL = re.compile(r"(?<!\w)\d+(?:[.,]\d+)?\s*(?:mg|mcg|µg|μg|ml|gam|gram|g)\b", re.IGNORECASE)
DOSAGE_REQUEST = re.compile(
    r"\b(?:liều|(?:lieu (?:luong|dung))|(?:định lượng|dinh luong)|"
    r"(?:bao nhiêu|bao nhieu) (?:gam|gram|mg|ml))\b", re.IGNORECASE,
)
ABSTAIN = "Chưa có đủ bằng chứng đã được truy xuất để trả lời câu hỏi này."
REVIEW_MESSAGE = "Câu trả lời chưa đạt kiểm tra trích dẫn hoặc tính nhất quán; cần xem xét bằng chứng."


def validate_and_normalize_citations(answer: str, allowed_labels: set[str]):
    """Return (normalized_answer, cited_labels, invalid_labels) safely."""
    labels: list[str] = []
    invalid: list[str] = []

    def replace(match: re.Match) -> str:
        label = f"SOURCE-{int(match.group(1))}"
        if label not in allowed_labels:
            if label not in invalid:
                invalid.append(label)
            return match.group(0)  # Do not silently map a nonexistent source.
        if label not in labels:
            labels.append(label)
        return f"[{label}]"

    normalized = CITE_RE.sub(replace, str(answer or ""))
    return normalized, labels, invalid


def answer_question(
    query_text: str,
    *,
    method: str = "hybrid",
    top_k: int = 5,
    document_id=None,
    document_ids=None,
    version=None,
    manifest_id=None,
    passage_id=None,
    history: list[HistoryMessage] | None = None,
    interpretation: (
        SearchQuestion | ClarifyingQuestion | IntakeReply | ChapterRequest | SectionQuestion
        | IngredientQuestion | IngredientUses | TopicSelection | DiseaseComparison
        | RelationshipRequest | PageRequest | None
    ) = None,
    context_package: dict | None = None,
    response_preferences: str | None = None,
    context_builder: Callable[..., dict] | None = None,
):
    base = {
        "query": query_text,
        "method": method,
        "result_count": 0,
        "quality": {"passed": False, "ready_for_llm": False, "issues": []},
        "sources": [],
        "citations": [],
        "model": None,
        "medical_verified": False,
        "disclaimer": "Tra cứu học thuật; không thay thế tư vấn/chẩn đoán/điều trị của người có chuyên môn.",
    }
    managed_session = interpretation is not None
    if interpretation is None:
        symptoms = None
        for message in history or ():
            if message.role == "user":
                prior = assess_symptoms(
                    message.content, symptoms,
                    academic_relation=bool(relationship_request(message.content)),
                )
                symptoms = prior.state if prior else None
        relationship = relationship_request(query_text) if context_package is None else None
        interpretation = assess_symptoms(query_text, symptoms, academic_relation=bool(relationship))
        if interpretation is None and context_package is None:
            prior_sources = next((message.sources for message in reversed(history or ())
                                  if message.role == "assistant"), ())
            page = page_request(query_text, source=unique_page_source(query_text, prior_sources))
            if page:
                interpretation = page
            elif relationship:
                interpretation = relationship
            elif comparison := disease_comparison(query_text):
                interpretation = comparison
            elif uses := ingredient_uses(query_text):
                interpretation = uses
            elif member := ingredient_question(query_text):
                previous = next((message.content for message in reversed(history or []) if message.role == "user"), "")
                subject = member.topic or topic_declaration(previous)
                if not subject:
                    return {**base, "status": "needs_clarification",
                            "answer": "Bạn muốn kiểm tra vị này trong bài thuốc của bệnh hoặc thể nào?"}
                choices = treatment.subject_candidates(subject, document_ids=document_ids)
                if len(choices) > 1:
                    return {**base, "status": "needs_clarification",
                            "answer": f"Bạn muốn kiểm tra trong mục nào: {' hoặc '.join(choices[:4])}?"}
                interpretation = IngredientQuestion(choices[0] if choices else subject, member.ingredient)
            else:
                facet_request = section_question(query_text)
                if facet_request and facet_request.kind == "symptoms" and facet_request.patterns_requested and facet_request.topic:
                    interpretation = facet_request
                else:
                    interpretation = reference_request(query_text)
                    if interpretation is None and facet_request and facet_request.topic:
                        interpretation = facet_request
    if interpretation is None:
        previous = next((message.content for message in reversed(history or []) if message.role == "user"), "")
        exact_query = transcription.context_query(query_text, previous) if context_package is None else None
        if exact_query is None and treatment.medication_request(query_text) and not SOURCE_LABEL.search(query_text):
            if treatment.short_request(query_text):
                if previous and not treatment.short_request(previous):
                    exact_query = f"{query_text} ({previous})"
                elif not previous:
                    return {**base, "status": "needs_clarification", "answer": "Bạn muốn tra thuốc cho bệnh hoặc thể bệnh nào?"}
            else:
                exact_query = query_text
        interpretation = SearchQuestion(exact_query) if exact_query else interpret_question(query_text, history)
    if isinstance(interpretation, IntakeReply):
        if interpretation.review_ready and (review := compare_symptoms(
            interpretation.state, retrieve=build_context, method=method, document_ids=document_ids,
            document_id=document_id, version=version, manifest_id=manifest_id, passage_id=passage_id,
        )):
            return {**base, **review}
        return {
            **base, "status": interpretation.status, "answer": interpretation.answer,
            "answer_origin": "symptom_intake",
        }
    if isinstance(interpretation, ClarifyingQuestion):
        return {**base, "status": "needs_clarification", "answer": interpretation.question}
    if isinstance(interpretation, TopicSelection):
        return {**base, "status": "topic_selected", "answer": f"Đang tra cứu **{interpretation.heading}**. Bạn có thể hỏi tiếp về nguyên nhân, triệu chứng hoặc mục thuốc."}

    scope = {"document_id": document_id, "version": version, "manifest_id": manifest_id, "passage_id": passage_id}
    if isinstance(interpretation, PageRequest):
        return {**base, **answer_page(interpretation, document_ids=document_ids, **scope)}
    if isinstance(interpretation, RelationshipRequest):
        result = answer_relationship(interpretation, method=method, document_ids=document_ids, **scope)
        return {**base, **(result or {"status": "insufficient_context", "answer": ABSTAIN})}
    if isinstance(interpretation, DiseaseComparison):
        return {**base, **compare_diseases(interpretation, method=method, document_ids=document_ids, **scope)}
    if isinstance(interpretation, IngredientUses):
        return {**base, **treatment.answer_ingredient_uses(
            interpretation, method=method, document_ids=document_ids, **scope,
        )}
    if isinstance(interpretation, ChapterRequest):
        guidance = care_guidance(query_text)
        review = answer_chapter(interpretation, document_ids=document_ids, **scope)
        if review:
            if guidance:
                review["answer"] = f"{guidance.text}\n\n{review['answer']}"
            return {**base, **review}
        message = "Chưa xác minh được mục giáo trình trong phạm vi nguồn đã chọn."
        return {**base, "status": "insufficient_context",
                "answer": f"{guidance.text}\n\n{message}" if guidance else message}

    if isinstance(interpretation, SectionQuestion):
        if not interpretation.topic:
            return {**base, "status": "needs_clarification", "answer": "Bạn muốn tra cứu bệnh hoặc chứng nào?"}
        facet = treatment.answer_facet(
            interpretation, method=method, document_ids=document_ids, top_k=top_k, **scope
        )
        if facet:
            return {**base, **facet}
        interpretation = SearchQuestion(interpretation.query, evidence_terms=(interpretation.topic,))

    ingredient = interpretation.ingredient if isinstance(interpretation, IngredientQuestion) else None
    if ingredient:
        interpretation = SearchQuestion(interpretation.query)
    retrieval_query = interpretation.query
    if transcription.personal_lookup(query_text) or transcription.personal_lookup(retrieval_query):
        return {**base, "status": "insufficient_context", "answer": transcription.PERSONAL_RESPONSE}

    medication_intent = bool(ingredient) or treatment.medication_request(query_text) or interpretation.medication_choice
    if medication_intent and (transcription.is_personal(query_text)
                              or (treatment.short_request(query_text) and transcription.is_personal(retrieval_query))):
        return {**base, "status": "insufficient_context", "answer": transcription.PERSONAL_RESPONSE}

    use_transcription = context_package is None and (
        transcription.medication_lookup(query_text)
        or (
            (ingredient or transcription.short_medication_lookup(query_text) or interpretation.medication_choice)
            and transcription.medication_lookup(retrieval_query)
        )
    )
    section = transcription.PHONG_HAN if use_transcription else None
    source = interpretation.source
    retired = set(retired_source_ids())
    if context_package and any(item.get("document_id") in retired for item in context_package.get("sources", [])):
        return {**base, "status": "insufficient_context", "answer": ABSTAIN}
    if section:
        conflicting_reference = source is not None and any(
            getattr(source, key) != getattr(section.source, key) for key in (*scope, "page_or_section")
        )
        if (transcription.requested_other_source(query_text) or conflicting_reference
                or (SOURCE_LABEL.search(query_text) and source is None)):
            return {**base, "status": "insufficient_context", "answer": transcription.SOURCE_UNAVAILABLE}
        source = section.source
    if medication_intent and not section and SOURCE_LABEL.search(query_text) and source is None:
        return {**base, "status": "needs_clarification", "answer": "Bạn muốn tra thuốc trong nguồn nào đã dẫn?"}
    if source is not None:
        outside_scope = (
            (document_ids is not None and source.document_id not in document_ids)
            or source.document_id in retired
            or (method == "hybrid" and source.document_id not in REAL_DOCS)
            or any(value is not None and value != getattr(source, key) for key, value in scope.items())
        )
        if outside_scope:
            base["quality"]["issues"] = ["Nguồn được nhắc đến nằm ngoài phạm vi truy xuất hiện tại."]
            return {**base, "status": "insufficient_context",
                    "answer": transcription.SOURCE_UNAVAILABLE if section else ABSTAIN}
        scope = {key: getattr(source, key) for key in scope}
    if medication_intent and not section and context_package is None:
        return {
            **base,
            **treatment.answer_medication(
                retrieval_query, original_query=query_text, method=method, document_ids=document_ids,
                **({"ingredient": ingredient} if ingredient else {}), **scope
            ),
        }
    if section and not transcription.source_is_current(section, version):
        base["quality"]["issues"] = ["PDF hoặc phiên bản nguồn không khớp bản chép."]
        return {**base, "status": "insufficient_context", "answer": transcription.SOURCE_UNAVAILABLE}

    retrieval_options = {**scope, "document_ids": document_ids}
    if interpretation.evidence_terms and not scope["passage_id"]:
        retrieval_options["evidence_terms"] = interpretation.evidence_terms
    package = context_package
    if package is None:
        retrieve = context_builder or build_context
        package = retrieve(query_text=retrieval_query, method=method, top_k=1 if section else top_k, **retrieval_options)
    if source is not None and any(
        any(item.get(key) != value for key, value in scope.items()) for item in package.get("sources", [])
    ):
        base["quality"]["issues"] = ["Metadata của đoạn truy xuất không khớp nguồn đã chọn."]
        return {**base, "status": "insufficient_context", "answer": ABSTAIN}
    quality = validate_context_package(package)
    base["result_count"] = package.get("result_count", 0)
    base["quality"] = {key: quality[key] for key in ("passed", "ready_for_llm", "issues")}
    if not quality["ready_for_llm"]:
        return {**base, "status": "insufficient_context", "answer": ABSTAIN}

    source_by_label = {
        str(s["source_label"]).upper(): s for s in package["sources"]
    }
    allowed = set(source_by_label)
    if section:
        cited = next((
            (label, item) for label, item in source_by_label.items()
            if item["page_or_section"] == section.source.page_or_section and item["file_name"] == section.filename
        ), None)
        if cited is None:
            return {**base, "status": "insufficient_context", "answer": transcription.SOURCE_UNAVAILABLE}
        label, item = cited
        if ingredient:
            names = [name for name, _ in section.ingredients]
            verdict, match = treatment.ingredient_membership(ingredient, names, [label], complete=True)
            text = "\n\n".join([verdict, f"**{section.section_path}** [{label}]", ", ".join(names) + f". [{label}]"])
            return {
                **base, "status": "answered", "answer": text, "ingredient_match": match,
                "sources": [item], "citations": [label], "citation_validation": "pdf_transcription_source_matched",
                "answer_origin": "treatment_section", "generation_attempts": 0,
            }
        text, labels, invalid = validate_and_normalize_citations(section.format_answer(label), allowed)
        issues = check_answer_output(answer=text, query=retrieval_query, citations=labels, context=package["context"])
        if invalid or labels != [label] or issues:
            return {**base, "status": "needs_review", "answer": REVIEW_MESSAGE, "answer_guard_issues": issues}
        return {
            **base, "status": "answered", "answer": text, "sources": [item], "citations": labels,
            "citation_validation": "pdf_transcription_source_matched", "answer_origin": "pdf_transcription",
            "generation_attempts": 0,
        }
    model = None
    last_raw = ""
    last_invalid: list[str] = []
    last_reason = "missing_source_labels"
    last_consistency = "normal"
    last_guard_issues: list[str] = []

    profile_options = {"response_preferences": response_preferences} if response_preferences else {}
    external_evidence = any(source.get("source_kind") == "web" for source in source_by_label.values())
    if external_evidence:
        profile_options["external_evidence"] = True
    # Two attempts maximum. A contradictory answer must never be returned as
    # "answered", even when every SOURCE label technically exists.
    for attempt in (1, 2):
        repair_labels = (
            sorted(allowed, key=lambda label: int(label.split("-")[-1]))
            if attempt == 2 else None
        )
        raw_answer, model = chat_with_evidence(
            query_text,
            package["context"],
            standalone_query=retrieval_query,
            citation_repair_labels=repair_labels,
            retry_reason=last_reason if attempt == 2 else None,
            **profile_options,
        )
        last_raw = raw_answer
        normalized, labels, invalid = validate_and_normalize_citations(
            raw_answer, allowed
        )
        last_invalid = invalid
        consistency = classify_answer_consistency(normalized, labels)
        last_consistency = consistency

        if consistency == "mixed_answer_and_abstention":
            last_reason = "mixed_answer_and_abstention"
            continue

        if consistency == "pure_abstention":
            last_reason = "model_abstained"
            # A single unnecessary abstention can be a model formatting error.
            # Give it one opportunity to inspect the same evidence again.
            if attempt == 1:
                continue
            return {
                **base,
                "status": "insufficient_context",
                "answer": ABSTAIN,
                "model": model,
                "citation_validation": "model_abstained",
                "generation_attempts": attempt,
            }

        if invalid:
            last_reason = "invalid_source_labels"
            continue

        if labels:
            last_guard_issues = check_answer_output(
                answer=normalized, query=retrieval_query, citations=labels,
                context=package['context'],
            )
            if (
                (external_evidence or (managed_session and not DOSAGE_REQUEST.search(query_text)))
                and DOSAGE_DETAIL.search(normalized)
            ):
                last_guard_issues.append("unsolicited_dosage_details")
            if managed_session:
                last_citation = list(CITE_RE.finditer(normalized))[-1]
                if len(fold(normalized[last_citation.end():]).split()) >= 3:
                    last_guard_issues.append("uncited_trailing_content")
            if last_guard_issues:
                last_reason = 'answer_quality_guard_failed'
                continue
            cited_sources = [source_by_label[label] for label in labels]
            return {
                **base,
                "status": "answered",
                "answer": normalized,
                "citations": labels,
                "sources": cited_sources,
                "model": model,
                "citation_validation": "labels_valid_only",
                "answer_consistency": "no_mixed_abstention",
                "output_guard": "no_heuristic_issues_detected_not_medically_verified",
                "generation_attempts": attempt,
            }

        last_reason = "missing_source_labels"

    result = {
        **base,
        "status": "needs_review",
        "answer": REVIEW_MESSAGE,
        "model": model,
        "citation_validation": last_reason,
        "answer_consistency": last_consistency,
        "generation_attempts": 2,
        "invalid_citations": last_invalid,
        "answer_guard_issues": last_guard_issues,
    }
    # LOCAL DEV ONLY; never enable on publicly exposed services. We do not
    # return raw LLM output by default to avoid echoing unverified instructions.
    if os.getenv("YHCT_ANSWER_DEBUG") == "1":
        result["debug_raw_answer"] = last_raw[:2000]
    return result
