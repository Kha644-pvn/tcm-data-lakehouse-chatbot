"""Chatbot MVP giao tiếp với FastAPI POST /rag/answer.

Chạy: python -m streamlit run chatbot/app.py
"""
from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

import streamlit as st

from api.services.manifest_service import baseline_source_ids
from rag.answer_view import to_display_markdown


st.set_page_config(page_title="Tra cứu Y học cổ truyền", page_icon="🌿", layout="wide")

# ---------------------------------------------------------------------------
# Giao diện "Thư viện dược điển": ngọc bích + mực + đồng thau, dấu son
# Điểm nhấn: vòng Bát quái xoay chậm quanh Thái cực ở banner.
# ---------------------------------------------------------------------------
THEME_CSS = """
<style>
@import url('https://fonts.googleapis.com/css2?family=Cormorant+Garamond:ital,wght@0,500;0,600;0,700;1,500;1,600&family=Be+Vietnam+Pro:wght@300;400;500;600&display=swap');

:root {
  --ink: #0F2823;
  --ink-2: #163A32;
  --jade: #1F4A3F;
  --jade-soft: #2F6455;
  --celadon: #E2EBE4;
  --mist: #F1F4EF;
  --paper: #FCFDFB;
  --brass: #B38B45;
  --brass-light: #D9BE82;
  --seal: #A4372B;
  --text: #1B2B26;
  --muted: #5E7068;
  --line: #D3DFD6;
}

html, body, [class*="css"], .stApp, .stMarkdown, input, textarea, button {
  font-family: 'Be Vietnam Pro', system-ui, sans-serif;
}
.stApp {
  color: var(--text);
  background-color: var(--mist);
  background-image: url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' width='64' height='32' viewBox='0 0 64 32'%3E%3Cg fill='none' stroke='%231F4A3F' stroke-opacity='.075' stroke-width='1'%3E%3Ccircle cx='32' cy='32' r='30'/%3E%3Ccircle cx='32' cy='32' r='22'/%3E%3Ccircle cx='32' cy='32' r='14'/%3E%3Ccircle cx='0' cy='0' r='30'/%3E%3Ccircle cx='0' cy='0' r='22'/%3E%3Ccircle cx='0' cy='0' r='14'/%3E%3Ccircle cx='64' cy='0' r='30'/%3E%3Ccircle cx='64' cy='0' r='22'/%3E%3Ccircle cx='64' cy='0' r='14'/%3E%3C/g%3E%3C/svg%3E");
}
#MainMenu, footer { visibility: hidden; }
[data-testid="stHeader"] { background: transparent; }
.block-container { padding-top: 1.4rem; padding-bottom: 6rem; max-width: 860px; }

/* ---------- Banner ---------- */
.hero {
  position: relative; overflow: hidden;
  display: flex; align-items: center; justify-content: space-between; gap: 1rem;
  background: radial-gradient(120% 140% at 85% 50%, #1D4A3F 0%, var(--ink) 62%);
  border: 1px solid var(--brass);
  border-radius: 6px;
  padding: 1.7rem 1.2rem 1.7rem 2rem;
  box-shadow: 0 18px 40px -22px rgba(15,40,35,.7);
}
.hero::before {
  content: ""; position: absolute; inset: 7px; pointer-events: none;
  border: 1px solid rgba(217,190,130,.35); border-radius: 3px;
}
.hero-text { position: relative; z-index: 1; max-width: 520px; }
.hero-mark { display: flex; align-items: center; gap: .8rem; margin-bottom: .85rem; }
.hero-seal {
  width: 44px; height: 44px; flex: 0 0 auto;
  background: var(--seal); color: #F7E9D2;
  display: flex; align-items: center; justify-content: center;
  font-family: 'Noto Serif SC', 'Songti SC', 'SimSun', serif;
  font-size: 1.7rem; font-weight: 700;
  border-radius: 3px; transform: rotate(-4deg);
  box-shadow: 0 0 0 2px rgba(247,233,210,.28) inset;
}
.hero-sub-title {
  font-family: 'Cormorant Garamond', Georgia, serif; font-style: italic;
  font-size: 1.1rem; color: var(--brass-light);
}
.hero h1 {
  font-family: 'Cormorant Garamond', Georgia, serif;
  font-weight: 700; font-size: 2.9rem; line-height: 1.05;
  color: #F6EFDD; margin: 0; padding: 0; letter-spacing: .005em;
}
.hero-desc { margin: .8rem 0 1rem; color: #B7CAC1; font-size: .9rem; line-height: 1.65; }
.chips { display: flex; flex-wrap: wrap; gap: .45rem; }
.chip {
  font-size: .76rem; color: #E8DDBF;
  border: 1px solid rgba(217,190,130,.55); border-radius: 999px;
  padding: .22rem .75rem; background: rgba(217,190,130,.08);
}
.hero-art { position: relative; z-index: 1; flex: 0 0 auto; width: 210px; height: 210px; margin-right: .4rem; }
.hero-art svg { width: 100%; height: 100%; display: block; }
.ring { transform-origin: 100px 100px; animation: ringspin 120s linear infinite; }
@keyframes ringspin { to { transform: rotate(360deg); } }
@media (prefers-reduced-motion: reduce) { .ring { animation: none; } }

/* Đường phân cách trang trí */
.ornament {
  display: flex; align-items: center; gap: .8rem; margin: 1.3rem 0 1.1rem;
  color: var(--brass);
}
.ornament::before, .ornament::after {
  content: ""; flex: 1; height: 1px;
  background: linear-gradient(90deg, transparent, var(--brass-light));
}
.ornament::after { transform: scaleX(-1); }
.ornament span { font-size: .8rem; }

/* ---------- Thanh bên ---------- */
[data-testid="stSidebar"] {
  background: var(--celadon);
  border-right: 1px solid var(--brass-light);
}
.brand { display: flex; align-items: center; gap: .7rem; padding: .3rem 0 1rem; border-bottom: 1px solid var(--brass-light); margin-bottom: 1rem; }
.brand .hero-seal { width: 38px; height: 38px; font-size: 1.4rem; }
.brand b { display: block; font-family: 'Cormorant Garamond', Georgia, serif; font-size: 1.25rem; color: var(--ink); line-height: 1.15; }
.brand small { color: var(--muted); font-size: .74rem; }
[data-testid="stSidebar"] h3 {
  font-family: 'Cormorant Garamond', Georgia, serif;
  font-size: 1.4rem; color: var(--ink);
}
[data-testid="stSidebar"] label p { color: var(--jade); font-weight: 500; font-size: .84rem; }
[data-testid="stSidebar"] .stButton > button {
  background: transparent; color: var(--seal);
  border: 1px solid var(--seal); border-radius: 4px; font-weight: 500;
}
[data-testid="stSidebar"] .stButton > button:hover { background: var(--seal); color: #fff; }

/* ---------- Màn hình chào ---------- */
.welcome-title {
  font-family: 'Cormorant Garamond', Georgia, serif;
  font-size: 1.9rem; font-weight: 600; color: var(--ink); margin: 0 0 .15rem;
}
.welcome-sub { color: var(--muted); font-size: .92rem; margin-bottom: 1.1rem; line-height: 1.65; max-width: 640px; }

[data-testid="stMain"] .stButton > button {
  width: 100%; height: 100%; min-height: 84px;
  text-align: left; justify-content: flex-start; align-items: flex-start;
  background: var(--paper); color: var(--text);
  border: 1px solid var(--line); border-top: 3px solid var(--accent, var(--brass));
  border-radius: 5px; padding: .75rem .95rem;
  box-shadow: 0 8px 18px -16px rgba(15,40,35,.8);
  transition: transform .18s ease, box-shadow .18s ease, border-color .18s ease;
}
[data-testid="stMain"] .stButton > button p { margin: 0; font-size: .8rem; line-height: 1.5; color: var(--muted); text-align: left; }
[data-testid="stMain"] .stButton > button p::first-line {
  font-family: 'Cormorant Garamond', Georgia, serif; font-size: 1.25rem; font-weight: 700; color: var(--ink);
}
[data-testid="stMain"] .stButton > button:hover {
  transform: translateY(-2px); border-color: var(--accent, var(--brass));
  box-shadow: 0 16px 24px -16px rgba(15,40,35,.75); color: var(--text);
}
.st-key-el0 { --accent: #1B2B26; }
.st-key-el1 { --accent: #3E7B4F; }
.st-key-el2 { --accent: #B5432F; }
.st-key-el3 { --accent: #B88A3A; }
.st-key-el4 { --accent: #7B8794; }
.st-key-el5 { --accent: #2E5E86; }

/* ---------- Tin nhắn ---------- */
[data-testid="stChatMessage"] {
  background: var(--paper);
  border: 1px solid var(--line);
  border-radius: 6px;
  padding: 1.1rem 1.3rem;
  margin-bottom: .9rem;
  box-shadow: 0 10px 24px -20px rgba(15,40,35,.8);
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarAssistant"]) {
  border-left: 4px solid var(--jade);
  background-image: linear-gradient(180deg, rgba(179,139,69,.06), transparent 90px);
}
[data-testid="stChatMessage"]:has([data-testid="stChatMessageAvatarUser"]) {
  background: var(--celadon); border-color: #C3D3C8; box-shadow: none;
}
[data-testid="stChatMessageAvatarAssistant"] { background: var(--ink); border: 1px solid var(--brass); }
[data-testid="stChatMessageAvatarUser"] { background: var(--brass-light); }
[data-testid="stChatMessage"] p, [data-testid="stChatMessage"] li { line-height: 1.8; font-size: .96rem; }
[data-testid="stChatMessage"] h1, [data-testid="stChatMessage"] h2,
[data-testid="stChatMessage"] h3, [data-testid="stChatMessage"] h4 {
  font-family: 'Cormorant Garamond', Georgia, serif; color: var(--ink); font-weight: 700;
}
[data-testid="stChatMessage"] h3, [data-testid="stChatMessage"] h4 {
  border-bottom: 1px solid var(--brass-light); padding-bottom: .25rem;
}
[data-testid="stChatMessage"] strong { color: var(--jade); }
[data-testid="stChatMessage"] blockquote { border-left: 3px solid var(--brass); background: rgba(179,139,69,.08); padding: .3rem .9rem; }
[data-testid="stChatMessage"] table { border-collapse: collapse; }
[data-testid="stChatMessage"] th { background: var(--celadon); color: var(--ink); }
[data-testid="stChatMessage"] th, [data-testid="stChatMessage"] td { border: 1px solid var(--line); padding: .4rem .7rem; }
[data-testid="stCaptionContainer"] { color: var(--muted); }

/* ---------- Nguồn trích dẫn ---------- */
[data-testid="stExpander"] {
  border: 1px solid var(--brass-light); border-radius: 5px; background: #FAF6EA;
}
[data-testid="stExpander"] summary { color: var(--ink); font-weight: 600; }
[data-testid="stExpander"] a { color: var(--seal); text-decoration: none; border-bottom: 1px solid var(--seal); }

/* ---------- Ô nhập ---------- */
[data-testid="stChatInput"] {
  border: 1px solid var(--jade); border-radius: 6px; background: var(--paper);
  box-shadow: 0 14px 30px -20px rgba(15,40,35,.8);
}
[data-testid="stChatInput"]:focus-within { border-color: var(--brass); box-shadow: 0 0 0 3px rgba(179,139,69,.25); }
[data-testid="stChatInput"] button { background: var(--jade); color: #fff; border-radius: 4px; }
[data-testid="stBottom"] > div { background: transparent; }

[data-testid="stAlert"] { border-radius: 4px; }
:focus-visible { outline: 2px solid var(--brass); outline-offset: 2px; }

@media (max-width: 700px) {
  .hero { flex-direction: column-reverse; align-items: flex-start; padding: 1.3rem; }
  .hero-art { width: 130px; height: 130px; align-self: flex-end; margin: 0; }
  .hero h1 { font-size: 2.1rem; }
}
</style>
"""
st.markdown(THEME_CSS, unsafe_allow_html=True)

# Vòng Bát quái (xoay chậm) + Thái cực ở giữa
_TRIGRAMS = "☰☱☲☳☴☵☶☷"
_ring = "".join(
    f'<text x="100" y="30" transform="rotate({i * 45} 100 100)" text-anchor="middle" '
    f'font-size="17" fill="#D9BE82">{ch}</text>'
    for i, ch in enumerate(_TRIGRAMS)
)
_ticks = "".join(
    f'<line x1="100" y1="6" x2="100" y2="12" transform="rotate({i * 15} 100 100)" '
    f'stroke="#B38B45" stroke-width="1" stroke-opacity=".7"/>'
    for i in range(24)
)
HERO_ART = (
    '<svg viewBox="0 0 200 200" xmlns="http://www.w3.org/2000/svg" aria-hidden="true">'
    '<circle cx="100" cy="100" r="96" fill="none" stroke="#B38B45" stroke-opacity=".55"/>'
    '<circle cx="100" cy="100" r="62" fill="none" stroke="#B38B45" stroke-opacity=".45"/>'
    f'<g class="ring">{_ticks}{_ring}</g>'
    '<g transform="translate(100 100)">'
    '<circle r="40" fill="#F4ECD8"/>'
    '<path d="M0,-40 A40,40 0 0 1 0,40 A20,20 0 0 1 0,0 A20,20 0 0 0 0,-40" fill="#1F4A3F"/>'
    '<circle cy="-20" r="6" fill="#1F4A3F"/><circle cy="20" r="6" fill="#F4ECD8"/>'
    '<circle r="40" fill="none" stroke="#B38B45" stroke-width="1.5"/>'
    '</g></svg>'
)

RAG_HERO = (
    '<div class="hero"><div class="hero-text">'
    '<div class="hero-mark"><div class="hero-seal">醫</div>'
    '<div class="hero-sub-title">Thư viện dược điển số</div></div>'
    '<h1>Tra cứu Y học cổ truyền</h1>'
    '<p class="hero-desc">Hỏi về bệnh chứng, thể bệnh, vị thuốc và bài thuốc. '
    'Mỗi câu trả lời được truy xuất từ giáo trình và kèm số trang để bạn đối chiếu.</p>'
    '<div class="chips"><span class="chip">Dẫn nguồn từng câu</span>'
    '<span class="chip">Truy vết đến trang PDF</span>'
    '<span class="chip">Không thay thế tư vấn y tế</span></div></div>'
    f'<div class="hero-art">{HERO_ART}</div></div>'
)

with st.sidebar:
    st.markdown(
        '<div class="brand"><div class="hero-seal">醫</div>'
        '<div><b>Y học cổ truyền</b><small>Data Lakehouse + RAG</small></div></div>',
        unsafe_allow_html=True,
    )
    mode = st.radio("Chế độ hỏi đáp", ["RAG", "Agentic RAG", "So sánh"])
    st.subheader("Cấu hình")
    base_url = st.text_input("FastAPI URL", value=os.getenv("YHCT_CHATBOT_API_URL", "http://127.0.0.1:8000"))
    method = st.selectbox("Phương pháp tìm kiếm", ["hybrid", "dense"], index=0)
    top_k = st.slider("Số đoạn context", min_value=1, max_value=10, value=5)
    available_documents = baseline_source_ids()
    selected_documents = st.multiselect(
        "Giới hạn tài liệu (để trống = tất cả nguồn thật)",
        available_documents, default=[]
    )
    clear_history = st.button("Xóa lịch sử hội thoại", use_container_width=True)
    st.caption("Hiển thị tên tài liệu và trang PDF; không công bố toàn văn nguồn đang chờ rà soát bản quyền.")

if mode == "RAG":
    st.markdown(RAG_HERO, unsafe_allow_html=True)


# Ngũ hành ↔ ngũ tạng: mỗi thẻ là một lối vào tra cứu
TOPIC_CARDS = [
    ("el0", "太極 Âm dương  \nHọc thuyết nền tảng của YHCT",
     "Học thuyết Âm Dương được trình bày như thế nào trong giáo trình?"),
    ("el1", "木 Mộc · Can  \nChứng bệnh thuộc tạng Can",
     "Các chứng bệnh thuộc tạng Can theo Y học cổ truyền gồm những gì?"),
    ("el2", "火 Hỏa · Tâm  \nTâm thần, mất ngủ, hồi hộp",
     "Chứng mất ngủ theo Y học cổ truyền được phân thành những thể bệnh nào?"),
    ("el3", "土 Thổ · Tỳ  \nTiêu hóa, tỳ vị hư yếu",
     "Chứng tỳ vị hư yếu biểu hiện và được điều trị như thế nào?"),
    ("el4", "金 Kim · Phế  \nHô hấp, ho, đờm",
     "Chứng ho theo Y học cổ truyền gồm những thể nào và dùng thuốc gì?"),
    ("el5", "水 Thủy · Thận  \nThận âm hư, thận dương hư",
     "Thận âm hư và thận dương hư khác nhau như thế nào?"),
]


def queue_question(text: str) -> None:
    st.session_state.pending_question = text


def request_api(path, *, method="POST", body=None, headers=None, timeout=15):
    request = Request(
        base_url.rstrip("/") + path,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None,
        headers={"Content-Type": "application/json; charset=utf-8", **(headers or {})},
        method=method,
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            payload = response.read()
            return json.loads(payload) if payload else None
    except HTTPError as error:
        if error.code == 410:
            raise RuntimeError("Phiên đã hết hạn. Bấm Xóa lịch sử hội thoại để bắt đầu lại.") from error
        if error.code == 409:
            raise RuntimeError("Phiên đang xử lý một câu hỏi khác. Hãy thử lại sau.") from error
        raise RuntimeError(f"API trả HTTP {error.code}.") from error
    except URLError as error:
        raise RuntimeError("Không thể kết nối FastAPI. Kiểm tra địa chỉ ở thanh bên.") from error


def get_answer(query: str) -> dict:
    if not st.session_state.get("conversation_token"):
        session = request_api("/rag/sessions")
        st.session_state.conversation_token = session["session_id"]
    payload = {
        "query": query, "method": method, "top_k": top_k,
        "session_id": st.session_state.conversation_token,
        "document_ids": selected_documents or list(available_documents),
    }
    return request_api("/rag/answer", body=payload, timeout=540)


def show_assistant(response: dict):
    status = response.get("status", "unknown")
    if status == "answered":
        st.markdown(to_display_markdown(response.get("answer") or ""))
        citations = response.get("citations") or []
        sources = response.get("sources") or []
        if not citations or not sources:
            st.warning("API báo answered nhưng thiếu trích dẫn; cần xem lại câu trả lời.")
        else:
            if response.get("answer_origin") == "gold_relationship":
                st.caption("Quan hệ đã duyệt trong Gold PostgreSQL. Mở nguồn để xem đoạn bằng chứng.")
            elif response.get("answer_origin") == "silver_relationship":
                st.caption("Đối chiếu các mục trong văn bản Silver.")
            elif response.get("answer_origin") == "exact_pdf_page":
                st.caption("Văn bản trích trực tiếp từ đúng trang PDF đã kiểm tra phiên bản.")
            elif response.get("answer_origin") == "silver_page":
                st.caption("Văn bản Silver của trang đã chọn. Mở PDF để đối chiếu bố cục và nội dung.")
            elif response.get("answer_origin") == "pdf_transcription":
                st.caption("Định lượng được chép từ PDF để tra cứu học thuật. Không dùng làm đơn thuốc cá nhân.")
            elif response.get("answer_origin") == "treatment_section":
                st.caption("Các mục thuốc được trích từ tài liệu theo bệnh và thể bệnh. Mở nguồn để đối chiếu toàn bộ mục điều trị.")
            elif response.get("answer_origin") == "ingredient_uses":
                st.caption("Kết quả tra cứu theo thành phần trong các mục thuốc đã trích xuất.")
            elif response.get("answer_origin") == "symptom_reference":
                st.caption("Đối chiếu với giáo trình YHCT. Việc xác định thể bệnh cần thăm khám.")
            elif response.get("answer_origin") == "reviewed_chapter":
                st.caption("Nội dung đối chiếu với các trang đã rà soát của giáo trình.")
            elif response.get("answer_origin") == "chapter_section":
                st.caption("Trích từ mục tương ứng trong tài liệu. Mở nguồn để đối chiếu văn bản.")
            else:
                st.caption("Nguồn đã được API gắn nhãn; chưa xác minh tự động tính đúng y khoa.")
            with st.expander(f"📜 Nguồn trích dẫn ({len(sources)})", expanded=True):
                for src in sources:
                    if src.get("source_kind") == "web":
                        st.text(f"[{src['source_label']}] · PubMed · {src['title']}")
                        st.caption(f"Tóm tắt bài báo · PMID {src['pmid']} · {src.get('year') or 'Chưa rõ năm'}")
                        st.link_button("Mở bản ghi PubMed", src["url"])
                        continue
                    st.markdown(
                        f"**{src.get('source_label', '?')}** — "
                        f"{src.get('document_id', '?')}, "
                        f"{src.get('page_or_section', '?')}"
                    )
                    st.caption(f"{src.get('file_name', '?')} | Phiên bản {src.get('version', '?')} | "
                               f"Manifest {src.get('manifest_id', '?')} | Passage {src.get('passage_id', '?')}")
                    if all(src.get(field) for field in ("document_id", "passage_id", "version")):
                        document = quote(src["document_id"], safe="")
                        passage = quote(src["passage_id"], safe="")
                        version = urlencode({"version": src["version"]})
                        st.markdown(f"[Truy vết nguồn PDF]({base_url.rstrip('/')}/sources/{document}/traceability/{passage}?{version})")
    elif status == "topic_selected":
        st.markdown(response["answer"])
    elif status == "needs_clarification":
        st.info(response["answer"])
    elif status == "urgent_care":
        st.error(response["answer"])
    elif status == "insufficient_context":
        st.info(response.get("answer") or "Chưa có đủ bằng chứng trong tài liệu để trả lời câu hỏi này.")
    elif status == "needs_review":
        st.warning("Câu trả lời chưa vượt qua kiểm tra trích dẫn hoặc tính nhất quán. Cần kiểm tra thêm trước khi hiển thị.")
    else:
        st.error(f"Không nhận được kết quả hợp lệ từ API (status: {status}).")
    topic = (response.get("conversation") or {}).get("topic")
    if topic:
        st.caption(f"Chủ đề đang tra cứu: {topic}")
    origin = response.get("answer_origin")
    generator = {"gold_relationship": "Quan hệ trong Gold", "silver_relationship": "Đối chiếu Silver",
                 "exact_pdf_page": "Trang PDF", "silver_page": "Trang trong Silver",
                 "pdf_transcription": "Bản chép PDF", "treatment_section": "Mục thuốc trong tài liệu",
                 "reviewed_chapter": "Mục giáo trình đã đối chiếu", "chapter_section": "Mục trong tài liệu",
                 "ingredient_uses": "Tra cứu bài thuốc theo thành phần"}.get(
        origin, response.get("model") or "—"
    )
    if origin not in {"symptom_intake", "symptom_reference"}:
        st.caption(f"Phương pháp: {response.get('method', '?')} | Nguồn trả lời: {generator} | Trạng thái: {status}")


SYSTEM_PATHS = {"RAG": "/rag", "Agentic RAG": "/agentic-rag"}
STOP_REASONS = {
    "shared_route": "Dùng nhánh tra cứu chuyên biệt hoặc hỏi làm rõ.",
    "fixed_passage": "Dừng ở đoạn đã được chỉ định.",
    "agent_stopped": "Agent quyết định dừng tìm kiếm.",
    "search_limit": "Đã dùng hết ba lượt tìm kiếm.",
    "repeated_query": "Dừng vì truy vấn đề xuất trùng với lượt trước.",
    "invalid_decision": "Dùng kết quả hiện có vì quyết định tìm tiếp sai định dạng.",
    "planner_unavailable": "Dùng kết quả hiện có vì bộ lập kế hoạch không phản hồi.",
}
GRADE_LABELS = {0: "Lạc đề", 1: "Bổ trợ", 2: "Bằng chứng trực tiếp"}
WEB_STATUS = {
    "disabled": "Tìm web đang tắt.",
    "scoped": "Phạm vi câu hỏi giới hạn ở nguồn nội bộ.",
    "not_needed": "Đủ bằng chứng nội bộ.",
    "no_query": "Agent chưa xác định được từ khóa học thuật để tìm web.",
    "unavailable": "Europe PMC chưa phản hồi.",
    "no_results": "Europe PMC chưa trả về bài phù hợp truy vấn.",
    "grading_failed": "Chưa hoàn tất đánh giá bằng chứng.",
    "no_relevant_results": "Các bài tìm được chưa có bằng chứng trực tiếp.",
    "accepted": "Đã bổ sung tóm tắt bài báo có bằng chứng trực tiếp.",
}


def run_system(system: str, token: str | None, payload: dict, web_fallback: bool) -> tuple[str | None, dict]:
    """Issue HTTP calls without accessing Streamlit state from the worker."""
    path = SYSTEM_PATHS[system]
    started = perf_counter()
    try:
        if not token:
            session = request_api(f"{path}/sessions")
            token = session.get("session_id") if isinstance(session, dict) else None
            if not isinstance(token, str) or not token:
                raise ValueError("missing session token")
        body = {**payload, "session_id": token}
        if system == "Agentic RAG":
            body["web_fallback"] = web_fallback
        answer = request_api(f"{path}/answer", body=body, timeout=1050 if system == "Agentic RAG" else 780)
        if not isinstance(answer, dict) or "status" not in answer:
            raise ValueError("missing answer status")
        outcome = {"response": answer}
    except TimeoutError:
        outcome = {"error": "Đã hết thời gian chờ FastAPI phản hồi."}
    except ValueError:
        outcome = {"error": "FastAPI trả dữ liệu sai định dạng."}
    except RuntimeError as error:
        outcome = {"error": str(error)}
    return token, {**outcome, "seconds": perf_counter() - started}


def show_outcomes(outcomes: dict):
    panels = st.columns(2) if len(outcomes) == 2 else [st.container()]
    for panel, (system, outcome) in zip(panels, outcomes.items()):
        with panel:
            st.subheader(system)
            if "error" in outcome:
                st.error(outcome["error"])
                continue
            answer = outcome["response"]
            show_assistant(answer)
            st.caption(f"Thời gian phản hồi {outcome['seconds']:.2f} giây · "
                       f"{answer.get('result_count', 0)} đoạn ngữ cảnh · "
                       f"{len(answer.get('citations') or [])} trích dẫn")
            if trace := answer.get("agentic_trace"):
                with st.expander(f"Lượt tìm kiếm của Agent ({len(trace['searches'])})"):
                    for step in trace["searches"]:
                        st.text(step["query"])
                        st.caption(f"{step['result_count']} đoạn · {step['elapsed_ms']} ms")
                        for entry in step.get("grades", []):
                            st.text(f"{GRADE_LABELS[entry['grade']]} · {entry['label']} · {entry['chunk_id']}")
                    st.caption(STOP_REASONS[trace["stop_reason"]])
                    if web := trace.get("web_fallback"):
                        st.markdown("**Tìm web dự phòng**")
                        st.caption(WEB_STATUS[web["status"]])
                        if web.get("query"):
                            st.text(f"Europe PMC · {web['query']} · {web.get('result_count', 0)} bài")
                        for entry in web.get("grades", []):
                            st.text(f"{GRADE_LABELS[entry['grade']]} · {entry['label']} · {entry['chunk_id']}")
                            if entry.get("url") and answer.get("status") != "answered":
                                st.link_button("Đối chiếu tóm tắt trên PubMed", entry["url"])


def render_parallel_chat():
    if mode == "So sánh":
        st.markdown("<style>.block-container { max-width: 1260px; }</style>", unsafe_allow_html=True)
    st.header("So sánh RAG và Agentic RAG" if mode == "So sánh" else "Hỏi đáp Agentic RAG")
    if mode == "So sánh":
        st.caption("Gửi cùng câu hỏi và bộ lọc cho hai hệ thống. Mỗi hệ thống giữ hội thoại riêng trong chế độ này.")
    st.caption("Tra cứu học thuật về tài liệu Y học cổ truyền.")
    web_fallback = st.checkbox(
        "Cho phép Agentic RAG tìm bài báo trên web khi thiếu nguồn nội bộ",
        value=True, disabled=bool(selected_documents), key=f"web_{mode}",
        help="Europe PMC nhận các từ khóa học thuật do Agent tạo. Khi chọn tài liệu cụ thể, lượt hỏi chỉ dùng nguồn nội bộ.",
    ) and not selected_documents
    systems = list(SYSTEM_PATHS) if mode == "So sánh" else ["Agentic RAG"]
    url = base_url.rstrip("/")
    if st.session_state.get("parallel_url") != url:
        st.session_state.parallel_url = url
        st.session_state.parallel_chats = {}
    chat = st.session_state.parallel_chats.setdefault(mode, {"tokens": {}, "turns": []})

    if clear_history:
        for system, token in list(chat["tokens"].items()):
            if token:
                try:
                    request_api(f"{SYSTEM_PATHS[system]}/session", method="DELETE", headers={"X-YHCT-Session": token})
                except (RuntimeError, TimeoutError) as error:
                    st.error(f"{system}: {error}")
                else:
                    del chat["tokens"][system]
        if not any(chat["tokens"].values()):
            chat["turns"].clear()

    for question, outcomes in chat["turns"]:
        with st.chat_message("user"):
            st.markdown(question)
        show_outcomes(outcomes)

    question = st.chat_input("Nhập câu hỏi về tài liệu Y học cổ truyền…", max_chars=1000, key=f"ask_{mode}")
    if not question or not (question := question.strip()):
        return
    payload = {"query": question, "method": method, "top_k": top_k,
               "document_ids": selected_documents or list(available_documents)}
    with st.chat_message("user"):
        st.markdown(question)
    with st.spinner("Đang tra cứu tài liệu…"), ThreadPoolExecutor(max_workers=len(systems)) as executor:
        requests = {name: executor.submit(run_system, name, chat["tokens"].get(name), payload, web_fallback)
                    for name in systems}
        outcomes = {}
        for name, request in requests.items():
            chat["tokens"][name], outcomes[name] = request.result()
    chat["turns"].append((question, outcomes))
    show_outcomes(outcomes)


if mode != "RAG":
    render_parallel_chat()
    st.stop()


if st.session_state.get("conversation_url") != base_url.rstrip("/"):
    st.session_state.conversation_url = base_url.rstrip("/")
    st.session_state.conversation_token = None
    st.session_state.messages = []

if clear_history:
    try:
        token = st.session_state.conversation_token
        if token:
            request_api("/rag/session", method="DELETE", headers={"X-YHCT-Session": token})
    except RuntimeError as error:
        st.error(str(error))
    else:
        st.session_state.messages = []
        st.session_state.conversation_token = None
        st.rerun()

USER_AVATAR, BOT_AVATAR = "🪷", "🌿"

st.markdown('<div class="ornament"><span>◆</span></div>', unsafe_allow_html=True)

for message in st.session_state.messages:
    avatar = BOT_AVATAR if message["role"] == "assistant" else USER_AVATAR
    with st.chat_message(message["role"], avatar=avatar):
        if message["role"] == "assistant":
            show_assistant(message["response"])
        else:
            st.markdown(message["content"])

# Màn hình chào + thẻ chủ đề (ẩn ngay khi bắt đầu hỏi)
welcome = st.empty()
pending = st.session_state.pop("pending_question", None)
if not st.session_state.messages and not pending:
    with welcome.container():
        st.markdown(
            '<div class="welcome-title">Bạn muốn tra cứu điều gì?</div>'
            '<div class="welcome-sub">Chọn một chủ đề để bắt đầu, hoặc gõ câu hỏi của riêng bạn ở ô bên dưới. '
            'Các thẻ theo Ngũ hành, mỗi hành ứng với một tạng.</div>',
            unsafe_allow_html=True,
        )
        for row in range(0, len(TOPIC_CARDS), 3):
            cols = st.columns(3)
            for col, (key, label, query) in zip(cols, TOPIC_CARDS[row:row + 3]):
                col.button(label, key=key, on_click=queue_question, args=(query,))

question = st.chat_input("Nhập câu hỏi về tài liệu Y học cổ truyền…", max_chars=1000) or pending
if question and (question := question.strip()):
    welcome.empty()
    with st.chat_message("user", avatar=USER_AVATAR):
        st.markdown(question)
    with st.chat_message("assistant", avatar=BOT_AVATAR):
        with st.spinner("Đang lật giở tài liệu và tổng hợp câu trả lời…"):
            try:
                answer = get_answer(question)
            except Exception as error:
                st.error(str(error))
            else:
                st.session_state.messages.extend([
                    {"role": "user", "content": question},
                    {"role": "assistant", "response": answer},
                ])
                show_assistant(answer)
