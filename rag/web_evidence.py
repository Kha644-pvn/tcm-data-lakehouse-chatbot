"""Read public article abstracts and stable PubMed links from Europe PMC."""
import json
import re
from html import unescape
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from rag.answer_output_guard import fold

EUROPE_PMC_SEARCH = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
WEB_LIMIT = 4
SEARCH_TERMS = {
    "cham cuu": "acupuncture", "dien cham": "electroacupuncture", "bam huyet": "acupressure",
    "cuu ngai": "moxibustion", "giac hoi": "cupping", "xoa bop": "massage",
    "mat ngu": "insomnia", "dot quy": "stroke", "dau lung": "low back pain", "dau dau": "headache",
    "tang huyet ap": "hypertension", "tram cam": "depression", "viem khop": "arthritis",
    "dai thao duong": "diabetes", "roi loan lo au": "anxiety", "viem mui di ung": "allergic rhinitis",
}


class WebSearchUnavailable(RuntimeError):
    pass


def _plain(value: str) -> str:
    return " ".join(unescape(re.sub(r"<[^>]+>", " ", value)).split())


def _known_concepts(question: str) -> list[str]:
    normalized = fold(question)
    return [target for phrase, target in SEARCH_TERMS.items() if re.search(rf"\b{phrase}\b", normalized)]


def academic_keywords(question: str, proposed: str) -> str:
    """Normalize known Vietnamese concepts without sending the question itself."""
    concepts = _known_concepts(question)
    # A small vocabulary can correct a transliteration when the main concepts are known.
    if len(concepts) >= 2:
        if "tong quan he thong" in fold(question):
            concepts.append("systematic review")
        return " ".join(concepts)
    return proposed


def matches_topic(hit: dict, question: str, query: str) -> bool:
    """Require textual support for the main search concepts before using an abstract."""
    evidence = fold(f"{hit['title']} {hit['chunk_text']}").replace("-", " ")
    concepts = _known_concepts(question)
    if len(concepts) >= 2:
        return all(re.search(rf"\b{concept}\b", evidence) for concept in concepts)
    terms = set(re.findall(r"[a-z]{3,}", query.lower())) - {
        "and", "the", "for", "with", "systematic", "review", "study", "studies", "effect", "research",
    }
    return bool(terms) and sum(bool(re.search(rf"\b{term}\b", evidence)) for term in terms) >= min(2, len(terms))


def _read_results(url: str) -> list[dict]:
    for attempt in range(2):
        try:
            with urlopen(url, timeout=25) as response:
                payload = json.loads(response.read(512_000))
            records = payload["resultList"]["result"]
            if not isinstance(records, list):
                raise ValueError("Invalid Europe PMC results")
            return records
        except (OSError, KeyError, TypeError, ValueError) as exc:
            retryable = isinstance(exc, OSError) and (
                not isinstance(exc, HTTPError) or exc.code in (502, 503, 504)
            )
            if attempt or not retryable:
                raise WebSearchUnavailable("Europe PMC không phản hồi hoặc trả dữ liệu sai định dạng.") from exc


def search_abstracts(query: str) -> list[dict]:
    # Build the provider query from terms only, with fixed filters and destination.
    terms = [word.lower() for word in re.findall(r"[a-zA-Z]{2,}", query)
             if word.lower() not in {"and", "or", "not", "the", "of", "in", "for", "with", "on"}][:10]
    if not terms:
        return []
    query_string = "SRC:MED AND HAS_ABSTRACT:Y AND " + " AND ".join(dict.fromkeys(terms))
    params = urlencode({"query": query_string, "format": "json", "resultType": "core", "pageSize": WEB_LIMIT})
    hits = {}
    for item in _read_results(f"{EUROPE_PMC_SEARCH}?{params}")[:WEB_LIMIT]:
        if not isinstance(item, dict) or item.get("source") != "MED":
            continue
        pmid = str(item.get("pmid") or "")
        title = _plain(str(item.get("title") or ""))
        abstract = _plain(str(item.get("abstractText") or ""))
        if not re.fullmatch(r"[0-9]{1,12}", pmid) or not title or not abstract:
            continue
        publications = item.get("pubTypeList")
        types = (publications.get("pubType") or []) if isinstance(publications, dict) else []
        if any("retract" in str(kind).lower() for kind in types):
            continue
        key = f"PMID:{pmid}"
        hits[key] = {"chunk_id": key, "source_kind": "web", "pmid": pmid, "title": title[:350],
                     "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/", "year": str(item.get("pubYear") or ""),
                     "chunk_text": abstract[:1800]}
    return list(hits.values())
