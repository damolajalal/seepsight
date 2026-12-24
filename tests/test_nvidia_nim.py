"""Tests for the server-side NVIDIA NIM integration."""

import unittest
from unittest.mock import MagicMock, patch

from seepsight import nvidia_nim


class NvidiaNimTests(unittest.TestCase):
    def test_requires_api_key(self):
        with patch.object(nvidia_nim, "_setting", return_value=""):
            with self.assertRaisesRegex(RuntimeError, "NVIDIA_API_KEY is missing"):
                nvidia_nim.answer_question("What happened?", "PO-1001: NGN 500")

    def test_calls_nvidia_and_returns_grounded_answer(self):
        response = MagicMock()
        response.json.return_value = {
            "choices": [{"message": {"content": "PO-1001 is recorded at NGN 500. Review the receiving note."}}]
        }
        response.raise_for_status.return_value = None
        with patch.object(
            nvidia_nim, "_setting",
            side_effect=lambda name, default="": "test-key" if name == "NVIDIA_API_KEY" else default,
        ):
            with patch.object(nvidia_nim.requests, "post", return_value=response) as post:
                result = nvidia_nim.answer_question(
                    "What should we review?",
                    "PO-1001 was recorded at NGN 500.",
                )
        self.assertEqual(result["text"], "PO-1001 is recorded at NGN 500. Review the receiving note.")
        self.assertEqual(post.call_args.kwargs["headers"]["Authorization"], "Bearer test-key")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "nvidia/nemotron-3.5-lightning-30b-a3b")
        self.assertTrue(post.call_args.kwargs["json"]["chat_template_kwargs"]["enable_thinking"])
        self.assertEqual(post.call_args.kwargs["json"]["reasoning_budget"], 2048)

    def test_replaces_retired_model_override(self):
        response = MagicMock()
        response.json.return_value = {
            "choices": [{"message": {"content": "Review PO-1001 at NGN 500."}}]
        }
        response.raise_for_status.return_value = None
        with patch.object(
            nvidia_nim, "_setting",
            side_effect=lambda name, default="": (
                "test-key" if name == "NVIDIA_API_KEY"
                else "nvidia/llama-3.3-nemotron-super-49b-v1.5" if name == "NVIDIA_NIM_MODEL"
                else default
            ),
        ):
            with patch.object(nvidia_nim.requests, "post", return_value=response) as post:
                nvidia_nim.answer_question("Review this PO", "PO-1001 at NGN 500.")
        self.assertEqual(post.call_args.kwargs["json"]["model"], "nvidia/nemotron-3.5-lightning-30b-a3b")

    def test_withholds_unsupported_numbers(self):
        with self.assertRaisesRegex(ValueError, "number not present"):
            nvidia_nim._validate_numeric_grounding(
                "The exposure is NGN 900.",
                "The exposure is NGN 500.",
            )

    def test_numbered_list_markers_are_not_treated_as_unsupported_figures(self):
        nvidia_nim._validate_numeric_grounding(
            "1. Review the supplier record.\n2. Compare the invoice with PO-1001 at NGN 500.",
            "PO-1001 at NGN 500.",
        )

    def test_build_prompt_requires_evidence(self):
        with self.assertRaisesRegex(ValueError, "No verified company evidence"):
            nvidia_nim.build_prompt("Explain", "")


    def test_prompt_requires_exact_evidence_references(self):
        prompt = nvidia_nim.build_prompt(
            "Explain this finding",
            "Finding F-1 is linked to purchase order PO-1001.",
        )
        self.assertIn("cite the exact evidence table and record identifier", prompt)
        self.assertIn("Never invent a citation", prompt)
        self.assertIn("evidence reference is unavailable", prompt)


if __name__ == "__main__":
    unittest.main()
