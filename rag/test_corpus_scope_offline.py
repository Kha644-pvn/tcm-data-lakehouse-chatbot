import unittest

from fastapi.testclient import TestClient

from api.main import app
from api.services.manifest_service import baseline_source_ids, retired_source_ids
from rag.retrieval import build_query_filter


class CorpusScopeTests(unittest.TestCase):
    def test_retired_sources_are_absent_from_baseline_and_excluded_from_dense_query(self):
        self.assertEqual(baseline_source_ids(), ("SRC-03", "SRC-05", "SRC-06", "SRC-07", "SRC-08", "SRC-09"))
        self.assertEqual(retired_source_ids(), ("SRC-01", "SRC-02", "SRC-04"))
        for scope in ({}, {"document_ids": ["SRC-01", "SRC-05"]}, {"passage_id": "PSG-old"}):
            with self.subTest(scope=scope):
                exclusion, = build_query_filter(**scope).must_not
                self.assertEqual(exclusion.key, "document_id")
                self.assertEqual(set(exclusion.match.any), {"SRC-01", "SRC-02", "SRC-04"})

    def test_retired_ids_are_hidden_by_document_endpoints(self):
        with TestClient(app) as client:
            for source in retired_source_ids():
                for endpoint in (
                    f"/documents/{source}/versions",
                    f"/sources/{source}/silver-passages",
                    f"/sources/{source}/traceability/PSG-old",
                    f"/processing/{source}/status",
                ):
                    with self.subTest(endpoint=endpoint):
                        self.assertEqual(client.get(endpoint).status_code, 404)
