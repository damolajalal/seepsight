"""Tests for the server-side NVIDIA NIM integration."""

import os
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
        self.assertEqual(post.call_args.kwargs["json"]["model"], nvidia_nim.DEFAULT_MODEL)

    def test_withholds_unsupported_numbers(self):
        with self.assertRaisesRegex(ValueError, "number not present"):
            nvidia_nim._validate_numeric_grounding(
                "The exposure is NGN 900.",
                "The exposure is NGN 500.",
            )

    def test_build_prompt_requires_evidence(self):
        with self.assertRaisesRegex(ValueError, "No verified company evidence"):
            nvidia_nim.build_prompt("Explain", "")


if __name__ == "__main__":
    unittest.main()
