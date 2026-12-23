"""Summarize true candidate-pool positions from hybrid fusion diagnostics JSON."""
import json
from pathlib import Path

path = Path("rag/hybrid_fusion_diagnostics_report.json")
data = json.loads(path.read_text(encoding="utf-8-sig"))
print("Candidate positions from the stored diagnostics (not only Top-5):")
for item in data["cases"]:
    ranks = item["in_candidate_pool"]
    d = ranks.get("dense")
    b = ranks.get("bm25")
    u = ranks.get("union")
    print(f'{item["id"]}: dense50={d or "-"} bm25_50={b or "-"} union={u or "-"}')
