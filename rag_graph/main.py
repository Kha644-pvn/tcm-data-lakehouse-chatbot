"""Run the local YHCT LangGraph CLI or build a separate Silver index."""
import argparse
import json
import os
from pathlib import Path
from urllib.parse import quote, urlencode

import requests
from langsmith import tracing_context
from qdrant_client.http.exceptions import UnexpectedResponse

from rag.clients.qdrant_client import get_qdrant_client
from rag.config import API_BASE_URL
from rag.ollama_client import OllamaUnavailable
from rag_graph.graph import build_graph
from rag_graph.indexing import index_silver
from rag_graph.memory import ChatWindow, ProfileStore, ProfileWorker
from rag_graph.retrieval import DEFAULT_COLLECTION, DEFAULT_RERANKER, HybridRetriever

DEFAULT_MEMORY = Path.home() / ".yhct" / "graph_profiles.sqlite3"


def parser():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--api-url", default=API_BASE_URL, help="FastAPI đã có của repo.")
    cli.add_argument("--memory-db", type=Path, default=DEFAULT_MEMORY, help="Đường dẫn SQLite.")
    commands = cli.add_subparsers(dest="command", required=True)

    index = commands.add_parser("index", help="Tạo một collection mới từ Silver.")
    index.add_argument("--collection", default=DEFAULT_COLLECTION)
    index.add_argument("--document", action="append", required=True, help="Ví dụ SRC-05. Có thể lặp lại.")
    index.add_argument("--version", default="v1.0")
    index.add_argument("--page", action="append", default=[], help='Ví dụ "trang 442". Bỏ trống để lấy toàn tài liệu.')

    chat = commands.add_parser("chat", help="Mở một phiên hội thoại.")
    chat.add_argument("--collection", default=DEFAULT_COLLECTION)
    chat.add_argument("--reranker", default=os.getenv("YHCT_GRAPH_RERANKER", DEFAULT_RERANKER))
    chat.add_argument("--device", default="cpu")
    chat.add_argument("--top-k", type=int, default=4, choices=(3, 4, 5))
    chat.add_argument("--candidates", type=int, default=12, choices=range(5, 51), metavar="5..50")
    chat.add_argument("--profile", help="Tên hồ sơ cục bộ do bạn chọn.")
    chat.add_argument("--remember", action="store_true", help="Cho phép trích xuất hồ sơ từ các câu bạn gửi.")
    chat.add_argument("--ask", action="append", default=[], help="Chạy một lượt. Lặp nhiều lần để kiểm tra cùng phiên.")
    chat.add_argument("--show-query", action="store_true", help="Hiện câu diễn giải để kiểm tra.")

    profile = commands.add_parser("profile", help="Hiển thị hoặc xóa hồ sơ dài hạn.")
    profile.add_argument("name")
    profile.add_argument("--forget", action="store_true")
    return cli


def read_questions():
    while True:
        try:
            text = input("\nBạn> ").strip()
        except EOFError:
            return
        if text == "/exit":
            return
        if text:
            yield text


def run_chat(args):
    if args.remember and not (args.profile or "").strip():
        raise ValueError("--remember cần --profile.")
    profile_name = args.profile.strip() if args.profile else None
    if profile_name is not None and not 1 <= len(profile_name) <= 80:
        raise ValueError("Tên hồ sơ phải từ 1 đến 80 ký tự.")
    retriever = HybridRetriever(
        get_qdrant_client(), args.collection, reranker=args.reranker, device=args.device,
        top_k=args.top_k, candidates=args.candidates,
    )
    graph = build_graph(retriever)
    window = ChatWindow()
    store = ProfileStore(args.memory_db) if profile_name else None
    worker = ProfileWorker(store) if args.remember else None
    try:
        for question in args.ask or read_questions():
            question = question.strip()
            if not 3 <= len(question) <= 1000:
                print("Câu hỏi cần 3–1000 ký tự.")
                continue
            profile = store.load(profile_name) if store else []
            try:
                with tracing_context(enabled=False):
                    output = graph.invoke({"question": question, "history": window.recent(), "profile": profile})["result"]
            except OllamaUnavailable as error:
                if args.ask:
                    raise
                print(f"Lượt này chưa hoàn tất. {error}")
                continue
            answer = output["answer"]
            print(f"\n{answer}\n[{output['status']}]", flush=True)
            if args.show_query and output.get("resolved_query"):
                print(f"Câu truy xuất: {output['resolved_query']}")
                if output["status"] != "answered" and output.get("retrieval_candidates"):
                    candidates = ", ".join(
                        f"{item['document_id']} {item['page_or_section']}"
                        for item in output["retrieval_candidates"]
                    )
                    print(f"Ứng viên truy xuất: {candidates}")
            for source in output["sources"]:
                version = urlencode({"version": source["version"]})
                document = quote(source["document_id"], safe="")
                passage = quote(source["passage_id"], safe="")
                url = f"{args.api_url.rstrip('/')}/sources/{document}/traceability/{passage}?{version}"
                print(f"[{source['source_label']}] {source['file_name']} | {source['page_or_section']} | {url}")
            window.add(question, answer, output["status"], output.get("resolved_query"))
            if worker and not worker.submit(profile_name, question):
                print("Hàng đợi hồ sơ đang đầy. Lượt này được bỏ qua khi ghi hồ sơ.")
    finally:
        if worker:
            worker.close()
            if worker.failed:
                print(f"{worker.failed} lượt trích xuất hồ sơ không hoàn tất.")


def main():
    args = parser().parse_args()
    try:
        if args.command == "index":
            count = index_silver(get_qdrant_client(), api_url=args.api_url, collection=args.collection,
                                 documents=args.document, version=args.version, pages=args.page)
            print(f"Đã lập chỉ mục {count} đoạn trong {args.collection}.")
        elif args.command == "chat":
            run_chat(args)
        else:
            name = args.name.strip()
            if not 1 <= len(name) <= 80:
                raise ValueError("Tên hồ sơ phải từ 1 đến 80 ký tự.")
            store = ProfileStore(args.memory_db)
            if args.forget:
                store.clear(name)
                print("Đã xóa hồ sơ.")
            else:
                print(json.dumps(store.load(name), ensure_ascii=False, indent=2))
    except (ValueError, OSError, OllamaUnavailable, requests.RequestException, UnexpectedResponse) as exc:
        raise SystemExit(str(exc)) from None
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
