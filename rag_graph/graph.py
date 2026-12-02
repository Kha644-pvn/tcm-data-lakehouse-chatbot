"""LangGraph orchestration for one turn. Profile writes happen outside the graph."""
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from rag.answer_output_guard import fold
from rag.answer_service import answer_question
from rag.context_builder import pack_context
from rag.conversation import ClarifyIntent, ClarifyingQuestion, SearchIntent, SearchQuestion
from rag_graph.rewrite import rewrite

METHOD = "dense_bm25_rrf_rerank"
NAME_QUESTION = re.compile(r"^(?:ban (?:co )?nho )?(?:toi|minh|em) ten gi(?: khong)?[?.!]*$")


class TurnState(TypedDict, total=False):
    question: str
    history: list[dict]
    profile: list[dict]
    intent: SearchIntent | ClarifyIntent
    context: dict
    result: dict
    route: str


def build_graph(retriever, *, rewriter=rewrite, answerer=answer_question):
    def understand(state: TurnState):
        if NAME_QUESTION.fullmatch(fold(state["question"])):
            return {"route": "profile"}
        intent = rewriter(state["question"], state.get("history", []), state.get("profile", []))
        return {"intent": intent, "route": intent.intent}

    def recall_profile(state: TurnState):
        name = next((item["value"] for item in state.get("profile", []) if item["kind"] == "name"), None)
        answer = f"Hồ sơ của bạn lưu tên {name}." if name else "Hồ sơ hiện chưa lưu tên của bạn."
        return {"result": {"status": "profile", "answer": answer, "sources": [], "citations": []}}

    def retrieve(state: TurnState):
        query = state["intent"].standalone_query
        return {"context": pack_context(query, METHOD, retriever.search(query))}

    def answer(state: TurnState):
        intent = state["intent"]
        preference = next(
            (item["value"] for item in state.get("profile", []) if item["kind"] == "preference"), None
        )
        result = answerer(
            query_text=state["question"], method=METHOD, interpretation=SearchQuestion(intent.standalone_query),
            context_package=state["context"], response_preferences=preference,
        )
        return {"result": {**result, "resolved_query": intent.standalone_query,
                           "retrieval_candidates": state["context"]["sources"]}}

    def clarify(state: TurnState):
        return {"result": answerer(
            query_text=state["question"], method=METHOD,
            interpretation=ClarifyingQuestion(state["intent"].clarification),
        )}

    graph = StateGraph(TurnState)
    graph.add_node("rewrite", understand)
    graph.add_node("retrieve_rerank", retrieve)
    graph.add_node("answer", answer)
    graph.add_node("clarify", clarify)
    graph.add_node("profile", recall_profile)
    graph.add_edge(START, "rewrite")
    graph.add_conditional_edges("rewrite", lambda state: state["route"],
                                {"search": "retrieve_rerank", "clarify": "clarify", "profile": "profile"})
    graph.add_edge("retrieve_rerank", "answer")
    graph.add_edge("answer", END)
    graph.add_edge("clarify", END)
    graph.add_edge("profile", END)
    return graph.compile()
