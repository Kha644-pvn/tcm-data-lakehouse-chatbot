"""Replay a Vietnamese topic switch and source reference against a running API."""
import argparse
from time import perf_counter

import requests


def run(base_url: str):
    base = base_url.rstrip("/")
    with requests.Session() as client:
        client.get(f"{base}/health", timeout=10).raise_for_status()
        opened = client.post(f"{base}/rag/sessions", timeout=10)
        opened.raise_for_status()
        token = opened.json()["session_id"]

        def ask(query):
            started = perf_counter()
            response = client.post(f"{base}/rag/answer", json={
                "session_id": token, "query": query, "method": "dense", "top_k": 1, "document_ids": ["SRC-05"],
            }, timeout=540)
            response.raise_for_status()
            turn = response.json()
            print(f"{perf_counter() - started:.1f}s | {turn['status']} | {turn.get('conversation')} | "
                  f"{[(s['document_id'], s['version'], s['page_or_section']) for s in turn['sources']]}", flush=True)
            return turn

        try:
            initial = ask("Triệu chứng của ho do ngoại cảm là gì?")
            narrowed = ask("Chỉ lấy phần phong nhiệt nhé.")
            switched = ask("Tài liệu mô tả mất ngủ như thế nào?")
            returned = ask("Quay lại chủ đề ban đầu, nguồn đầu tiên mình xem nằm ở trang nào?")
            if initial["status"] != "answered":
                raise RuntimeError("Chủ đề đầu tiên không trả lời được từ SRC-05.")
            if "phong nhiệt" not in narrowed["conversation"].get("conditions", []):
                raise RuntimeError("Hệ thống chưa giữ phạm vi phong nhiệt.")
            if "mất ngủ" not in switched["conversation"].get("topic", "").lower():
                raise RuntimeError("Hệ thống chưa chuyển sang chủ đề mất ngủ.")
            original = initial["sources"][0]
            if (returned["status"] != "answered" or not returned["sources"]
                    or returned["sources"][0]["passage_id"] != original["passage_id"]):
                raise RuntimeError("Hệ thống chưa lấy lại đúng passage của lượt đầu.")
            trace = client.get(
                f"{base}/sources/{original['document_id']}/traceability/{original['passage_id']}",
                params={"version": original["version"]}, timeout=30,
            )
            trace.raise_for_status()
            passage = trace.json()["passage"]
            if passage["page_or_section"] != original["page_or_section"] or passage["manifest_id"] != original["manifest_id"]:
                raise RuntimeError("Trang hoặc manifest API truy vết không khớp.")
        finally:
            client.delete(f"{base}/rag/session", headers={"X-YHCT-Session": token}, timeout=10).raise_for_status()

        cleared = client.post(f"{base}/rag/answer", json={
            "session_id": token, "query": "Còn triệu chứng thì sao?",
        }, timeout=10)
        if cleared.status_code != 410:
            raise RuntimeError("Phiên cũ vẫn truy cập được sau khi xóa.")
        print("OK. Truy vết khớp và phiên đã xóa.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    run(parser.parse_args().base_url)
