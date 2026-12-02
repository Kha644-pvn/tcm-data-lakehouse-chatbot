"""Live API smoke test. Requires FastAPI and Ollama already running."""
import argparse
import json
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    payload = {
        "query": "Ỉa chảy cấp tính có mấy loại theo tài liệu YHCT?",
        "method": "hybrid", "top_k": 5,
        "document_ids": ["SRC-05", "SRC-06"],
    }
    req = Request(
        args.url.rstrip("/") + "/rag/answer",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json; charset=utf-8"},
        method="POST",
    )
    try:
        with urlopen(req, timeout=240) as res:
            body = json.loads(res.read().decode("utf-8"))
    except HTTPError as exc:
        print("HTTP status:", exc.code)
        print(exc.read().decode("utf-8", errors="replace"))
        raise
    except URLError as exc:
        raise RuntimeError("FastAPI không kết nối được: kiểm tra port 8000") from exc

    print("Status:", body.get("status"))
    print("Model:", body.get("model"))
    print("Method:", body.get("method"))
    print("Answer:\n", body.get("answer"))
    print("Citations:", body.get("citations"))
    for s in body.get("sources", []):
        print("  -", s.get("source_label"), s.get("document_id"), s.get("page_or_section"), s.get("passage_id"))
    assert body.get("method") == "hybrid", body
    assert body.get("status") == "answered", "Chưa thể xác nhận thành công tạo câu trả lời có dẫn nguồn"
    assert body.get("citations"), "Thiếu trích dẫn"
    assert body.get("sources"), "Thiếu nguồn"
    assert all(s.get("document_id") in ("SRC-05", "SRC-06") for s in body["sources"])
    print("RAG ANSWER API SMOKE: PASS (citation labels; content not medically verified)")


if __name__ == "__main__":
    main()
