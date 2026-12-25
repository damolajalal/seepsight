"""Regression checks for the unified Phase 8 Ask Seepsight workflow."""

import ast
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class Phase8AssistantIntegrationTests(unittest.TestCase):
    def test_assistant_is_named_and_available_globally(self):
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
        self.assertIn('title="Seepsight AI Agent"', source)
        self.assertIn("global_agent.render(", source)
        agent_source = (ROOT / "seepsight/global_agent.py").read_text(encoding="utf-8")
        self.assertIn('st.page_link("pages/ask.py"', agent_source)
        self.assertIn('title="Ask Gemini Hybrid AI"', source)


    def test_global_agent_renders_before_selected_page_content(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        agent_index = source.index("global_agent.render(")
        selected_page_index = source.index("page.run()", agent_index)
        self.assertLess(agent_index, selected_page_index)
        self.assertIn("getattr(page, \"title\"", source[agent_index:agent_index + 300])


    def test_navigation_groups_keep_every_workspace_page_once(self):
        source = (ROOT / "app.py").read_text(encoding="utf-8")
        tree = ast.parse(source)
        function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == "authenticated_pages")
        returned = next(node.value for node in function.body if isinstance(node, ast.Return))
        self.assertIsInstance(returned, ast.Dict)
        groups = {key.value: value for key, value in zip(returned.keys, returned.values) if isinstance(key, ast.Constant) and isinstance(key.value, str)}
        self.assertEqual(set(groups), {"Procurement", "Suppliers & market", "Findings & performance", "Data & intelligence", "Account"})
        paths = [call.args[0].value for call in ast.walk(returned) if isinstance(call, ast.Call) and isinstance(call.func, ast.Attribute) and call.func.attr == "Page" and call.args and isinstance(call.args[0], ast.Constant) and isinstance(call.args[0].value, str)]
        self.assertEqual(len(paths), 18)
        self.assertEqual(len(paths), len(set(paths)))
        self.assertIn("pages/overview.py", paths)
        self.assertIn("pages/ask.py", paths)
        self.assertIn("pages/connect.py", paths)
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

    def test_global_agent_loads_company_memory_only_after_authorization(self):
        source = (ROOT / "seepsight/global_agent.py").read_text(encoding="utf-8")
        self.assertIn("procurement_memory.get_company_memory(", source)
        self.assertIn("procurement_memory.format_memory_context(", source)
        auth_gate = source.index("if (")
        memory_read = source.index("procurement_memory.get_company_memory(")
        self.assertLess(auth_gate, memory_read)
        self.assertIn("dataset_group_id=dataset_group_id", source)
        self.assertIn("except Exception:", source[memory_read:memory_read + 800])
        self.assertIn("if memory_context:", source)
        self.assertIn("context = context +", source)

    def test_ask_session_state_is_scoped_to_active_dataset(self):
        source = (ROOT / "pages/ask.py").read_text(encoding="utf-8")
        self.assertIn("w.get('dataset_group_id') or w.get('analysis_id')", source)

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
