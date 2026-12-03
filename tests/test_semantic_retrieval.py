"""Tests for consent-gated NVIDIA semantic evidence ranking."""

import unittest
from unittest.mock import patch

from seepsight import semantic_retrieval


class SemanticRetrievalTests(unittest.TestCase):
    def test_semantically_relevant_row_is_ranked_first_and_case_notes_are_preserved(self):
        context = (
            "Authenticated company workspace: Northstar\n"
            "Reporting currency: NGN\n"
            "Detector coverage: short_delivery=ready\n"
            "Findings (2 retrieved record(s)):\n"
            "- finding_id=F-1; supplier=Apex; issue=short delivery; ordered=100; received=80\n"
            "- finding_id=F-2; supplier=Beacon; issue=invoice price; amount=NGN 500\n"
            "Cases and actions:\n"
            "- Case F-99: status=Open; owner=Reviewer; note=Check receiving evidence\n"
        )
        with patch.object(semantic_retrieval, "_api_key", return_value="test-key"):
            with patch.object(
                semantic_retrieval,
                "_embed",
                side_effect=[
                    [[1.0, 0.0]],
                    [[1.0, 0.0], [0.1, 0.9]],
                ],
            ) as embed:
                result = semantic_retrieval.semantic_rank_context(
                    "Which supplier delivered fewer units than ordered?",
                    context,
                )

        self.assertLess(result.index("supplier=Apex"), result.index("supplier=Beacon"))
        self.assertIn("Authenticated company workspace: Northstar", result)
        self.assertIn("Detector coverage: short_delivery=ready", result)
        self.assertIn("Semantic retrieval ranked", result)
        self.assertIn("- Case F-99: status=Open", result)
        self.assertEqual(embed.call_count, 2)

    def test_no_evidence_rows_returns_original_context_without_api_key(self):
        context = "Authenticated company workspace: Northstar\nNo saved evidence rows."
        with patch.object(
            semantic_retrieval,
            "_api_key",
            side_effect=AssertionError("must not request key"),
        ):
            result = semantic_retrieval.semantic_rank_context("Explain the finding", context)
        self.assertEqual(result, context)

    def test_embedding_failure_is_returned_to_caller_for_lexical_fallback(self):
        context = (
            "Workspace: Northstar\n"
            "Findings (1 retrieved record(s)):\n"
            "- finding_id=F-1; supplier=Apex"
        )
        with patch.object(semantic_retrieval, "_api_key", return_value="test-key"):
            with patch.object(
                semantic_retrieval,
                "_embed",
                side_effect=RuntimeError("embedding endpoint unavailable"),
            ):
                with self.assertRaisesRegex(RuntimeError, "embedding endpoint unavailable"):
                    semantic_retrieval.semantic_rank_context("What happened?", context)

    def test_embed_uses_nvidia_query_passage_contract_and_orders_vectors(self):
        class FakeResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {
                    "data": [
                        {"index": 1, "embedding": [0.0, 1.0]},
                        {"index": 0, "embedding": [1.0, 0.0]},
                    ]
                }

        with patch.object(semantic_retrieval.requests, "post", return_value=FakeResponse()) as post:
            vectors = semantic_retrieval._embed(
                ["first passage", "second passage"],
                "passage",
                "test-key",
            )

        self.assertEqual(vectors, [[1.0, 0.0], [0.0, 1.0]])
        args, kwargs = post.call_args
        self.assertEqual(args[0], semantic_retrieval.EMBEDDINGS_URL)
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(kwargs["json"]["model"], "nvidia/nemotron-3.5-embed-1b")
        self.assertEqual(kwargs["json"]["input_type"], "passage")
        self.assertEqual(kwargs["json"]["input"], ["first passage", "second passage"])
        self.assertEqual(kwargs["json"]["encoding_format"], "float")


    def test_cosine_similarity(self):
        self.assertAlmostEqual(semantic_retrieval._cosine([1.0, 0.0], [1.0, 0.0]), 1.0)
        self.assertAlmostEqual(semantic_retrieval._cosine([1.0, 0.0], [0.0, 1.0]), 0.0)


if __name__ == "__main__":
    unittest.main()
