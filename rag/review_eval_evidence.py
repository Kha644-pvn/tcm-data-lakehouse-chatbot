"""Read-only reviewer for expected page/chunk/keyword coverage.

Examples:
 python -m rag.review_eval_evidence --only EVAL-002 EVAL-004 EVAL-007
 python -m rag.review_eval_evidence --output rag/review_eval_evidence_report.json

Requires the pre-existing rag/hybrid_probe.py from the previous hybrid probe.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from rag.hybrid_probe import load_real_points, normalize_text


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--cases', default='rag/eval_cases_full_yhct.json')
    parser.add_argument('--only', nargs='*', default=None)
    parser.add_argument('--output', default='rag/review_eval_evidence_report.json')
    parser.add_argument('--preview-chars', type=int, default=850)
    args = parser.parse_args()
    if args.preview_chars < 1:
        parser.error('--preview-chars must be >= 1')
    cases = json.loads(Path(args.cases).read_text(encoding='utf-8-sig'))
    if args.only:
        requested = set(args.only)
        found_ids = {c['id'] for c in cases}
        missing = requested - found_ids
        if missing:
            raise ValueError(f'Unknown case IDs: {sorted(missing)}')
        cases = [case for case in cases if case['id'] in requested]
    records, _, _ = load_real_points()
    report = []
    for case in cases:
        docs = set(case['expected_document_ids'])
        page = str(case['expected_page']).strip()
        terms = [str(term).strip() for term in case.get('expected_terms', []) if str(term).strip()]
        found = [(key, rec) for key, rec in records.items()
                 if rec.get('document_id') in docs and
                 str(rec.get('page_or_section', '')).strip() == page]
        terms_by_chunk = []
        overall = set()
        for key, rec in found:
            normalized = normalize_text(rec.get('chunk_text'))
            matches = [term for term in terms if normalize_text(term) in normalized]
            overall.update(matches)
            terms_by_chunk.append({
                'point_id': key,
                'chunk_id': rec.get('chunk_id'),
                'document_id': rec.get('document_id'),
                'page_or_section': rec.get('page_or_section'),
                'matched_terms': matches,
                'preview': str(rec['chunk_text'])[:args.preview_chars],
            })
        missing_terms = [term for term in terms if term not in overall]
        row = {'id': case['id'], 'query': case['query'],
               'expected_document_ids': sorted(docs), 'expected_page': page,
               'chunk_count': len(found), 'terms_matched_in_page': sorted(overall),
               'terms_missing_in_page': missing_terms, 'chunks': terms_by_chunk}
        report.append(row)
        print('\n' + '=' * 72)
        print(f"{case['id']}: {case['query']}")
        print(f"Expected {sorted(docs)} / {page} | Indexed chunks={len(found)}")
        print(f"Matched expected terms={len(overall)}/{len(terms)}")
        if missing_terms:
            print('Not found on labeled page (check OCR/label):', missing_terms)
        for chunk in terms_by_chunk:
            print('\nChunk:', chunk['chunk_id'], '| matched:', chunk['matched_terms'])
            print('Preview:', chunk['preview'].replace('\n', ' '))
        if not found:
            print('WARNING: page does not exist in indexed Qdrant points')
        print('MANUAL REVIEW REQUIRED: keyword presence is not answer correctness')
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps({'cases': report}, ensure_ascii=False, indent=2), encoding='utf-8')
    print('\nEVIDENCE REVIEW: COMPLETE | saved:', output)


if __name__ == '__main__':
    main()
