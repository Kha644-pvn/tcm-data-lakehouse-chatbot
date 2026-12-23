"""Run without Ollama, models or a Qdrant server."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from qdrant_client import QdrantClient

from rag.conversation import ClarifyIntent, SearchIntent
from rag_graph.graph import build_graph
from rag_graph.rewrite import rewrite

from rag_graph.chunking import semantic_chunks
from rag_graph.memory import ChatWindow, ProfileStore, ProfileWorker, extract_facts
from rag_graph.retrieval import HybridRetriever, adjacent_context, build_collection, reciprocal_rank


class ComponentsTests(unittest.TestCase):
    def test_keeps_sentence_boundaries_and_section_heading(self):
        text = "2. TRIỆU CHỨNG\nDấu hiệu thứ nhất xuất hiện ở đầu đoạn. Dấu hiệu thứ hai xuất hiện sau đó. " \
               "Dấu hiệu thứ ba xuất hiện vào cuối đoạn."
        chunks = semantic_chunks(text, limit=90, overlap=45)
        self.assertGreater(len(chunks), 1)
        self.assertTrue(all(len(x) <= 90 and x.startswith("2. TRIỆU CHỨNG") for x in chunks))
        self.assertTrue(all(x.endswith(".") for x in chunks))

    def test_joins_pdf_line_wraps_before_sentence_chunking(self):
        chunks = semantic_chunks(
            "Đoạn đầu mô tả một trường hợp\nhiếm gặp trong tài liệu. Câu kế tiếp nói về chủ đề khác.",
            limit=65, overlap=15,
        )
        self.assertEqual(chunks[0], "Đoạn đầu mô tả một trường hợp hiếm gặp trong tài liệu.")
        self.assertEqual(chunks[1], "Câu kế tiếp nói về chủ đề khác.")

    @patch("rag_graph.memory._chat", return_value='{"facts":[]}')
    def test_preserves_explicit_name_and_skips_personal_health(self, llm):
        self.assertEqual(extract_facts("Tôi tên An. Tôi đang chuẩn bị bài thuyết trình."), [("name", "An")])
        llm.reset_mock()
        self.assertEqual(extract_facts("Tôi đang bị mất ngủ."), [])
        llm.assert_not_called()

    def test_stacked_headings_stay_with_the_body(self):
        chunks = semantic_chunks("1. Ho do ngoại cảm\nPHONG NHIỆT\nChi tiết trong nguồn.")
        self.assertEqual(chunks, ["1. Ho do ngoại cảm / PHONG NHIỆT\nChi tiết trong nguồn."])

    def test_preserves_context_within_ranked_passage(self):
        lead = {"chunk_id":"lead","chunk_text":"Chủ đề chính"}
        hit = {"chunk_id":"hit","chunk_text":"Chi tiết nằm ở đoạn sau"}
        self.assertEqual(adjacent_context(hit, [lead, hit]), "Chủ đề chính\n\nChi tiết nằm ở đoạn sau")

    def test_rrf_merges_both_rankings(self):
        self.assertEqual(reciprocal_rank(["dense", "both"], ["keyword", "both"])[0], "both")

    def test_profile_isolated_and_clear_prevents_stale_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "profiles.sqlite"
            store = ProfileStore(path)
            first = store.start_job("demo")
            store.save("demo", first, [("name", "An")])
            self.assertEqual(ProfileStore(path).load("demo"), [{"kind":"name","value":"An"}])
            self.assertEqual(store.load("other"), [])
            store.clear("demo")
            store.save("demo", first, [("name", "An")])
            self.assertEqual(store.load("demo"), [])

    def test_window_is_bounded_and_worker_persists(self):
        window = ChatWindow(2)
        for question in ("Một", "Hai", "Ba"):
            window.add(question, "Đã trả lời", "answered", None)
        self.assertEqual([x["question"] for x in window.recent()], ["Hai", "Ba"])
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "test.sqlite"
            worker = ProfileWorker(ProfileStore(db), extract=lambda _: [("preference", "ngắn gọn")])
            self.assertTrue(worker.submit("demo", "Tôi thích ngắn gọn"))
            worker.close()
            self.assertEqual(ProfileStore(db).load("demo"), [{"kind":"preference","value":"ngắn gọn"}])

    def test_graph_routes_clarification_and_profile_without_retrieval(self):
        retriever = Mock()
        rewriter = Mock(return_value=ClarifyIntent(intent="clarify", clarification="Bạn muốn hỏi chủ đề nào?"))
        graph = build_graph(retriever, rewriter=rewriter)
        result = graph.invoke({"question":"Còn triệu chứng?"})["result"]
        self.assertEqual(result["status"], "needs_clarification")
        profile = graph.invoke({"question":"Bạn có nhớ tôi tên gì không?",
                                "profile":[{"kind":"name","value":"An"}]})["result"]
        self.assertEqual(profile["status"], "profile")
        self.assertIn("An", profile["answer"])
        retriever.search.assert_not_called()

    def test_graph_uses_rewritten_query_and_ranked_passage(self):
        retriever = Mock()
        retriever.search.return_value = [{
            "chunk_text": "Tài liệu mô tả một nhóm.", "chunk_id": "chunk", "passage_id": "PSG-test",
            "document_id": "SRC-05", "version": "v1.0", "manifest_id": "MF-0006",
            "page_or_section": "trang 442", "file_name": "source.pdf", "score": 1.0, "rank": 1,
        }]
        search = "Triệu chứng ho do ngoại cảm"
        graph = build_graph(retriever, rewriter=lambda *_: SearchIntent(intent="search", standalone_query=search))
        with patch("rag.answer_service.chat_with_evidence", return_value=("Tài liệu mô tả một nhóm [SOURCE-1].", "test")):
            result = graph.invoke({"question":"Còn triệu chứng?"})["result"]
        retriever.search.assert_called_once_with(search)
        self.assertEqual(result["status"], "answered")
        self.assertEqual(result["sources"][0]["passage_id"], "PSG-test")

    def test_hybrid_uses_local_qdrant_and_cross_encoder_ranking(self):
        import numpy as np
        from rag.config import EMBEDDING_DIMENSION
        client = QdrantClient(":memory:")
        axis = np.eye(EMBEDDING_DIMENSION)
        base = {"kind":"chunk", "version":"v1.0", "document_id":"SRC-05"}
        chunks = [
            {**base, "chunk_id":"dense", "passage_id":"PSG-dense", "chunk_text":"Ho do phong hàn."},
            {**base, "chunk_id":"keyword", "passage_id":"PSG-keyword", "chunk_text":"Mất ngủ kéo dài."},
        ]
        with patch("rag_graph.retrieval.embed_passages", return_value=axis[:2]):
            build_collection(client, "yhct_graph_fixture", chunks)
        retrieval = HybridRetriever(client, "yhct_graph_fixture", top_k=3, candidates=5)
        retrieval._ranker = Mock()
        retrieval._ranker.predict.side_effect = lambda pairs, **_: [1 if "Mất ngủ" in text else 0 for _, text in pairs]
        with patch("rag_graph.retrieval.embed_query", return_value=axis[0]):
            matches = retrieval.search("mất ngủ")
        self.assertEqual(matches[0]["passage_id"], "PSG-keyword")
        self.assertEqual(matches[0]["rank"], 1)
        self.assertEqual({item["passage_id"] for item in matches}, {"PSG-keyword", "PSG-dense"})


    @patch("rag_graph.rewrite._chat")
    def test_explicit_followup_combines_facet_and_previous_subject(self, llm):
        context = [{"status":"answered", "resolved_query":"Ho do ngoại cảm thể phong nhiệt là gì?"}]
        intent = rewrite("Còn dấu hiệu không sợ lạnh thì sao?", context, [])
        self.assertEqual(intent.intent, "search")
        self.assertIn("ho do ngoại cảm thể phong nhiệt", intent.standalone_query.lower())
        self.assertIn("dấu hiệu không sợ lạnh", intent.standalone_query)
        llm.assert_not_called()
