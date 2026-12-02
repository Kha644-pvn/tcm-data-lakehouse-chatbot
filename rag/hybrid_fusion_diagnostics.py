"""Read-only variants for dense/BM25 rank fusion and page diversity.

Requires the existing rag/hybrid_probe.py from the previous phase.
Does not edit PostgreSQL, Delta, FastAPI, or Qdrant.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from rag.hybrid_probe import (
    REAL_DOCS, BM25Index, load_real_points, map_dense_results, correct_rank,
)
from rag.retrieval import semantic_search


def weighted_rrf(dense: list[str], bm25: list[str], dense_weight: float,
                 bm25_weight: float, rrf_k: int = 60) -> list[str]:
    scores: dict[str, float] = {}
    for ranking, weight in ((dense, dense_weight), (bm25, bm25_weight)):
        for rank, key in enumerate(ranking, 1):
            scores[key] = scores.get(key, 0.0) + weight / (rrf_k + rank)
    return [key for key, _ in sorted(scores.items(), key=lambda x: (-x[1], x[0]))]


def unique_pages(ranking: list[str], records: dict) -> list[str]:
    """Keep top-scoring chunk for each (document,version,page) without altering DB."""
    seen: set[tuple] = set()
    result = []
    for key in ranking:
        data = records[key]
        page = (data.get('document_id'), data.get('version'), data.get('page_or_section'))
        if page in seen:
            continue
        seen.add(page)
        result.append(key)
    return result


def first_rank(ranking: list[str], case: dict, records: dict) -> int | None:
    return correct_rank(ranking, case, records, top_k=len(ranking))


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument('--cases', default='rag/eval_cases_full_yhct.json')
    p.add_argument('--output', default='rag/hybrid_fusion_diagnostics_report.json')
    p.add_argument('--candidate-k', type=int, default=50)
    p.add_argument('--top-k', type=int, default=5)
    args = p.parse_args()
    if not (1 <= args.top_k <= args.candidate_k):
        p.error('require 1 <= top-k <= candidate-k')

    cases = json.loads(Path(args.cases).read_text(encoding='utf-8-sig'))
    if not cases:
        raise ValueError('Evaluation cases are empty')
    records, by_chunk, by_exact = load_real_points()
    lexical = BM25Index(records)
    variants = ['dense', 'bm25', 'rrf_equal', 'rrf_dense2', 'rrf_bm25_2',
                'rrf_equal_unique_page', 'rrf_dense2_unique_page',
                'rrf_bm25_2_unique_page']
    rank_lists = {name: [] for name in variants}
    details = []
    for case in cases:
        dense_hits = semantic_search(query_text=case['query'], top_k=args.candidate_k,
                                     document_ids=list(REAL_DOCS))
        dense = map_dense_results(dense_hits, records, by_chunk, by_exact)
        bm25 = lexical.search(case['query'], args.candidate_k)
        eq = weighted_rrf(dense, bm25, 1.0, 1.0)
        d2 = weighted_rrf(dense, bm25, 2.0, 1.0)
        b2 = weighted_rrf(dense, bm25, 1.0, 2.0)
        rankings = {
            'dense': dense,
            'bm25': bm25,
            'rrf_equal': eq,
            'rrf_dense2': d2,
            'rrf_bm25_2': b2,
            'rrf_equal_unique_page': unique_pages(eq, records),
            'rrf_dense2_unique_page': unique_pages(d2, records),
            'rrf_bm25_2_unique_page': unique_pages(b2, records),
        }
        row = {'id': case['id'], 'query': case['query'],
               'expected_document_ids': case['expected_document_ids'],
               'expected_page': case['expected_page'], 'ranks': {},
               'in_candidate_pool': {
                   'dense': first_rank(dense, case, records),
                   'bm25': first_rank(bm25, case, records),
                   'union': first_rank(eq, case, records),
               }}
        for name in variants:
            rank = correct_rank(rankings[name], case, records, args.top_k)
            rank_lists[name].append(rank)
            row['ranks'][name] = rank
        details.append(row)
        cols = [f'{name}={row["ranks"][name] or "-"}' for name in
                ('dense', 'bm25', 'rrf_equal', 'rrf_dense2',
                 'rrf_bm25_2', 'rrf_equal_unique_page')]
        print(f'{case["id"]}: ' + ' | '.join(cols))
        if all(row['in_candidate_pool'][k] is None for k in ('dense', 'bm25')):
            print('  NOTE: expected page absent from both Top', args.candidate_k,
                  'candidate sets; investigate query, labels and OCR/chunk text')
    total = len(cases)
    summary = {}
    print('\n' + '=' * 78)
    for name, ranks in rank_lists.items():
        hits = sum(x is not None for x in ranks)
        mrr = sum(1.0 / x for x in ranks if x is not None) / total
        summary[name] = {'hits': hits, 'cases': total, 'hit_at_k': hits / total,
                         'mrr': mrr}
        print(f'{name:29s} Hit@{args.top_k}={hits / total:.4f} '
              f'MRR={mrr:.4f} ({hits}/{total})')
    out = Path(args.output)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps({
        'corpus': list(REAL_DOCS), 'chunk_count': len(records),
        'candidate_k': args.candidate_k, 'top_k': args.top_k,
        'note': 'Diagnostic only: same 14 questions must not be used as unbiased final test',
        'summary': summary, 'cases': details,
    }, ensure_ascii=False, indent=2), encoding='utf-8')
    print('FUSION DIAGNOSTICS: COMPLETE | saved:', out)


if __name__ == '__main__':
    main()
