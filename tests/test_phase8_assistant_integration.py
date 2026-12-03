"""Regression checks for the unified Phase 8 Ask Seepsight workflow."""

import ast
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Phase8AssistantIntegrationTests(unittest.TestCase):
    def test_assistant_is_part_of_ask_seepsight_navigation(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        page_paths = {
            node.args[0].value
            for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "Page"
            and node.args
            and isinstance(node.args[0], ast.Constant)
            and isinstance(node.args[0].value, str)
        }
        # NVIDIA Ask Seepsight and Gemini Hybrid AI must be separate
        # destinations in the authenticated workspace navigation.
        self.assertIn("pages/ask.py", page_paths)
        self.assertIn("pages/ask_hybrid.py", page_paths)
        self.assertIn('title="Ask Seepsight"', source)
        self.assertIn('title="Ask Gemini Hybrid AI"', source)

    def test_nvidia_retrieval_is_scoped_to_active_company(self):
        source = (ROOT / "pages/ask.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        retrieval_calls = [
            node for node in ast.walk(tree)
            if isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "retrieve_workspace_context"
        ]
        # The primary Ask flow retrieves evidence once, only after the
        # persisted company-owner authorization gate; deterministic answering
        # itself remains local and needs no external retrieval.
        self.assertEqual(len(retrieval_calls), 1)
        call = retrieval_calls[0]
        keywords = {item.arg: item.value for item in call.keywords}
        self.assertIn("company_id", keywords)
        self.assertIn("cases", keywords)
        self.assertIsInstance(keywords["company_id"], ast.Name)
        self.assertEqual(keywords["company_id"].id, "company_id")
        self.assertIn("if not nvidia_authorized:", source)
        self.assertIn("nvidia_authorization.get_authorization(uid, company_id)", source)
        self.assertIn('company_id = w.get("company_id")', source)

    def test_nvidia_handoff_requires_one_time_company_owner_authorization(self):
        source = (ROOT / "pages/ask.py").read_text(encoding="utf-8")
        self.assertNotIn("nvidia_consent", source)
        self.assertIn("nvidia_authorization.get_authorization(uid, company_id)", source)
        self.assertIn("if not nvidia_authorized:", source)
        self.assertIn("def authorize(uid, company_id):", (ROOT / "seepsight/nvidia_authorization.py").read_text(encoding="utf-8"))
        settings = (ROOT / "pages/settings.py").read_text(encoding="utf-8")
        self.assertIn("Authorize automatic NVIDIA processing", settings)
        self.assertIn("nvidia_authorization.authorize(uid, company_id)", settings)
        self.assertIn("semantic_retrieval.semantic_rank_context(question, context)", source)
        self.assertIn("nvidia_nim.answer_question(question, context)", source)
        self.assertIn("Deterministic Seepsight answer (verified calculation and analysis)", source)
        self.assertIn("Seepsight's verified result", source)
        self.assertIn("External AI processing was blocked.", source)

    def test_ask_session_state_is_scoped_to_active_dataset(self):
        source = (ROOT / "pages/ask.py").read_text(encoding="utf-8")
        self.assertIn("w.get('dataset_group_id') or w.get('analysis_id')", source)

    def test_gemini_receives_the_same_verified_procurement_analytics(self):
        source = (ROOT / "pages/ask_hybrid.py").read_text(encoding="utf-8")
        self.assertIn("ask_engine.answer_question(w, question.strip())", source)
        self.assertIn("Verified Seepsight analytical result for this exact question", source)
        self.assertIn("Verified Seepsight result table", source)

    def test_temporal_analytics_are_called_before_the_unsupported_question_fallback(self):
        source = (ROOT / "seepsight/ask_engine.py").read_text(encoding="utf-8")
        self.assertIn("temporal_analytics.answer_question(", source)
        self.assertLess(source.index("temporal_analytics.answer_question("), source.index("examples = ("))
        workspace_source = (ROOT / "seepsight/workspace.py").read_text(encoding="utf-8")
        self.assertIn('"commodity_month": _read(folder, "commodity_month.csv")', workspace_source)
        self.assertIn('"commodity_month", "risk"', workspace_source)

    def test_hybrid_handoff_uses_existing_secure_bridge(self):
        source = (ROOT / "seepsight/hybrid_ai.py").read_text(encoding="utf-8")
        self.assertIn("def render_workspace_assistant(", source)
        self.assertIn("seepsight:ask-hybrid-ai", source)
        self.assertIn("postMessage(payload", source)
        self.assertIn("target_origin", source)
        self.assertIn("[:40000]", source)

    def test_hybrid_bridge_accepts_the_full_bounded_workspace_context(self):
        source = (ROOT / "web-hybrid-ai/src/main.js").read_text(encoding="utf-8")
        self.assertIn("facts: 40000", source)
        self.assertNotIn("facts: 12000", source)
        bridge = (ROOT / "seepsight/hybrid_ai.py").read_text(encoding="utf-8")
        self.assertIn("[:40000]", bridge)


if __name__ == "__main__":
    unittest.main()
