"""Tests for the persistent page-aware agent entry point."""
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import pandas as pd

from seepsight import global_agent
from seepsight.global_agent import _is_page_summary, _page_frames, _page_summary


class GlobalAgentTests(unittest.TestCase):
    def test_jira_action_proposal_builds_bounded_company_approval_request(self):
        workspace = {
            "company_id": "company-1",
            "demo_mode": False,
            "findings": pd.DataFrame([{"finding_id": "F-101"}]),
            "evidence": pd.DataFrame([
                {"finding_id": "F-101", "po_id": "PO-9"},
                {"finding_id": "F-102", "po_id": "PO-10"},
            ]),
        }
        request = global_agent._approval_request_for_question(
            workspace, "Create a Jira investigation for these findings", "Findings"
        )
        self.assertIsNotNone(request)
        self.assertEqual(request["tool_name"], "create_jira_follow_up")
        self.assertIn("Create a Jira investigation", request["objective"])
        self.assertIn("finding_id=F-101", request["evidence_refs"])
        self.assertLessEqual(len(request["evidence_refs"]), 25)

    def test_approval_request_is_not_created_for_demo_or_read_only_question(self):
        demo = {
            "company_id": "company-1", "demo_mode": True,
            "findings": pd.DataFrame([{"finding_id": "F-1"}]),
        }
        self.assertIsNone(global_agent._approval_request_for_question(
            demo, "Create a Jira investigation", "Findings"
        ))
        company = {
            "company_id": "company-1", "demo_mode": False,
            "findings": pd.DataFrame([{"finding_id": "F-1"}]),
        }
        self.assertIsNone(global_agent._approval_request_for_question(
            company, "Which findings need attention?", "Findings"
        ))

    def test_financial_exposure_intelligence_uses_company_findings(self):
        workspace = {
            "company_id": "company-1",
            "demo_mode": False,
            "findings": pd.DataFrame([
                {"finding_id": "F-1", "potential_exposure": 250, "currency": "NGN"},
            ]),
        }
        result = global_agent._financial_exposure_intelligence_context(
            workspace, "Show financial exposure intelligence"
        )
        self.assertIn("250", result)
        self.assertIn("not confirmed loss", result)

    def test_financial_exposure_intelligence_excludes_demo_workspace(self):
        workspace = {
            "company_id": "company-1",
            "demo_mode": True,
            "findings": pd.DataFrame([
                {"finding_id": "F-1", "potential_exposure": 250, "currency": "NGN"},
            ]),
        }
        result = global_agent._financial_exposure_intelligence_context(
            workspace, "Show financial exposure intelligence"
        )
        self.assertIn("shared demo records are not used", result)

    def test_requisition_intelligence_runs_only_for_company_requisition_questions(self):
        workspace = {
            "demo_mode": False,
            "requisitions": pd.DataFrame([
                {"requisition_id": "REQ-1", "requisition_status": "Approved",
                 "requisition_date": "2026-01-01", "approved_date": "2026-01-03"}
            ]),
        }
        result = global_agent._requisition_intelligence_context(
            workspace, "Show requisition approval cycle"
        )
        self.assertIn("1 uniquely identified requisitions", result)
        self.assertIn("2.0 days", result)

    def test_requisition_intelligence_does_not_use_shared_demo_records(self):
        workspace = {
            "demo_mode": True,
            "requisitions": pd.DataFrame([
                {"requisition_id": "REQ-1", "requisition_status": "Approved"}
            ]),
        }
        result = global_agent._requisition_intelligence_context(
            workspace, "Review purchase requisitions"
        )
        self.assertIn("shared demo records are not used", result)




    def test_contract_renewal_monitor_uses_explicit_notice_settings(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "contracts": pd.DataFrame([{
                    "contract_id": "C-1", "contract_end_date": "2026-07-15",
                    "renewal_notice_days": 60,
                }]),
            },
        }
        result = global_agent._contract_renewal_context(
            workspace, "Show contract renewal alerts", as_of="2026-06-01"
        )
        self.assertIn("inside their explicitly configured renewal window", result)

    def test_contract_renewal_monitor_does_not_use_demo_records(self):
        workspace = {
            "demo_mode": True,
            "contracts": pd.DataFrame([{
                "contract_id": "DEMO-1", "contract_end_date": "2026-07-15",
                "renewal_notice_days": 60,
            }]),
        }
        result = global_agent._contract_renewal_context(
            workspace, "Show contracts due for renewal"
        )
        self.assertIn("shared demo records are not used", result)

    def test_contract_intelligence_uses_company_contract_register(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "contracts": pd.DataFrame([{
                    "contract_id": "C-1", "supplier_id": "S-1",
                    "contract_start_date": "2026-01-01",
                    "contract_end_date": "2026-12-31",
                }]),
                "orders": pd.DataFrame([
                    {"po_id": "PO-1", "contract_id": "C-1", "supplier_id": "S-1"},
                ]),
            },
        }
        result = global_agent._contract_intelligence_context(
            workspace, "Review contract register and coverage"
        )
        self.assertIn("1 active", result)
        self.assertIn("1 unique PO references were linked", result)

    def test_contract_intelligence_does_not_use_demo_records(self):
        workspace = {
            "demo_mode": True,
            "contracts": pd.DataFrame([{"contract_id": "DEMO-1"}]),
        }
        result = global_agent._contract_intelligence_context(
            workspace, "Review contract status"
        )
        self.assertIn("shared demo records are not used", result)





    def test_expiry_intelligence_uses_company_stock_lots(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "stock_lots": pd.DataFrame([{
                    "batch_id": "B-1", "quantity_on_hand": 10,
                    "expiry_date": "2026-06-29",
                }]),
            },
        }
        result = global_agent._expiry_intelligence_context(
            workspace, "Show expired stock and expiry risk"
        )
        self.assertIn("1 are past their recorded expiry date", result)

    def test_expiry_intelligence_excludes_shared_demo_stock(self):
        workspace = {
            "demo_mode": True,
            "inventory": pd.DataFrame([{
                "batch_id": "DEMO-1", "quantity_on_hand": 10,
                "expiry_date": "2026-06-29",
            }]),
        }
        result = global_agent._expiry_intelligence_context(
            workspace, "Show expiry alerts"
        )
        self.assertIn("shared demo records are not used", result)

    def test_inventory_ageing_uses_company_stock_lot_receipt_dates(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "stock_lots": pd.DataFrame([{
                    "product_id": "P-1", "batch_id": "B-1",
                    "quantity_on_hand": 20, "received_date": "2026-05-01",
                }]),
            },
        }
        result = global_agent._inventory_ageing_context(
            workspace, "Show inventory ageing"
        )
        self.assertIn("Measured age for 1 stock records", result)
        self.assertIn("oldest measured stock", result)

    def test_inventory_ageing_does_not_use_shared_demo_inventory(self):
        workspace = {
            "demo_mode": True,
            "inventory": pd.DataFrame([{
                "batch_id": "DEMO-1", "quantity_on_hand": 20,
                "received_date": "2026-05-01",
            }]),
        }
        result = global_agent._inventory_ageing_context(
            workspace, "Show stock aging"
        )
        self.assertIn("shared demo records are not used", result)

    def test_excess_stock_intelligence_uses_explicit_company_maximum(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "inventory": pd.DataFrame([{
                    "product_id": "P-1", "warehouse": "Lagos",
                    "quantity_on_hand": 18, "maximum_stock_level": 10,
                }]),
            },
        }
        result = global_agent._excess_stock_context(
            workspace, "Identify excess stock and overstock"
        )
        self.assertIn("1 exceed those limits by 8", result)

    def test_excess_stock_intelligence_does_not_use_demo_inventory(self):
        workspace = {
            "demo_mode": True,
            "inventory": pd.DataFrame([{
                "product_id": "DEMO-1", "quantity_on_hand": 18,
                "maximum_stock_level": 10,
            }]),
        }
        result = global_agent._excess_stock_context(workspace, "Show overstock")
        self.assertIn("shared demo records are not used", result)

    def test_stockout_risk_uses_company_stock_and_usage_records(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "inventory": pd.DataFrame([{
                    "product_id": "P-1", "quantity_on_hand": 20,
                    "snapshot_date": "2026-06-10", "lead_time_days": 10,
                }]),
                "stock_issues": pd.DataFrame([
                    {"product_id": "P-1", "usage_date": "2026-06-01", "quantity_used": 5},
                    {"product_id": "P-1", "usage_date": "2026-06-05", "quantity_used": 5},
                ]),
            },
        }
        result = global_agent._stockout_risk_context(
            workspace, "Assess stockout risk"
        )
        self.assertIn("estimated cover no greater than their recorded replenishment lead time", result)

    def test_stockout_risk_excludes_shared_demo_inventory(self):
        workspace = {
            "demo_mode": True,
            "inventory": pd.DataFrame([{"product_id": "DEMO", "quantity_on_hand": 1}]),
        }
        result = global_agent._stockout_risk_context(workspace, "Will we run out of stock?")
        self.assertIn("shared demo records are not used", result)

    def test_demand_forecasting_uses_company_usage_history(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "stock_issues": pd.DataFrame([
                    {"product_id": "P-1", "usage_date": "2026-01-05", "quantity_used": 30},
                    {"product_id": "P-1", "usage_date": "2026-02-05", "quantity_used": 60},
                    {"product_id": "P-1", "usage_date": "2026-03-05", "quantity_used": 90},
                ]),
            },
        }
        result = global_agent._demand_forecasting_context(
            workspace, "Forecast demand for our products"
        )
        self.assertIn("three consecutive recorded months", result)

    def test_demand_forecasting_excludes_shared_demo_records(self):
        workspace = {
            "demo_mode": True,
            "stock_issues": pd.DataFrame([
                {"product_id": "DEMO", "usage_date": "2026-01-01", "quantity_used": 10},
            ]),
        }
        result = global_agent._demand_forecasting_context(workspace, "Forecast demand")
        self.assertIn("shared demo records are not used", result)

    def test_procurement_cycle_analysis_uses_company_tables(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "requisitions": pd.DataFrame([{
                    "requisition_id": "R-1", "requisition_date": "2026-01-01",
                    "approved_date": "2026-01-03",
                }]),
            },
        }
        result = global_agent._procurement_cycle_context(
            workspace, "Show procurement cycle time"
        )
        self.assertIn("1 valid durations", result)
        self.assertIn("requisition_to_approval", result)

    def test_procurement_cycle_analysis_excludes_demo_workspace(self):
        workspace = {
            "demo_mode": True,
            "requisitions": pd.DataFrame([{
                "requisition_id": "R-1", "requisition_date": "2026-01-01",
                "approved_date": "2026-01-03",
            }]),
        }
        result = global_agent._procurement_cycle_context(
            workspace, "Show approval turnaround"
        )
        self.assertIn("shared demo records are not used", result)

    def test_approval_limit_monitor_uses_company_matrix_and_po_values(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "approval_matrix": pd.DataFrame([{
                    "approval_level": "Procurement", "max_amount": 1000, "currency": "USD",
                }]),
                "approvals": pd.DataFrame([{
                    "po_id": "PO-1", "approval_level": "Procurement",
                }]),
                "orders": pd.DataFrame([{
                    "po_id": "PO-1", "amount": 1500, "currency": "USD",
                }]),
            },
        }
        result = global_agent._approval_limit_context(
            workspace, "Review approval limits and authority"
        )
        self.assertIn("1 exceed that configured limit", result)
        self.assertIn("not proof of an unauthorised purchase", result)

    def test_approval_limit_monitor_does_not_infer_missing_matrix(self):
        workspace = {
            "demo_mode": False,
            "orders": pd.DataFrame([{
                "po_id": "PO-1", "amount": 5000000, "currency": "NGN",
            }]),
        }
        result = global_agent._approval_limit_context(
            workspace, "Check approver limits"
        )
        self.assertIn("cannot infer approval limits", result)

    def test_approval_limit_monitor_excludes_shared_demo_records(self):
        workspace = {
            "demo_mode": True,
            "supplemental_tables": {
                "approval_matrix": pd.DataFrame([{
                    "approval_level": "Finance", "max_amount": 1000, "currency": "USD",
                }]),
            },
        }
        result = global_agent._approval_limit_context(
            workspace, "Check approval authority"
        )
        self.assertIn("shared demo records are not used", result)

    def test_policy_monitor_uses_explicit_company_policy_register(self):
        workspace = {
            "demo_mode": False,
            "supplemental_tables": {
                "policies": pd.DataFrame([{
                    "policy_id": "POL-1", "policy_name": "Approved suppliers",
                    "field": "supplier_status", "operator": "eq", "value": "approved",
                }]),
                "orders": pd.DataFrame([
                    {"po_id": "PO-1", "supplier_status": "suspended"},
                ]),
            },
        }
        result = global_agent._policy_monitor_context(
            workspace, "Check procurement policy compliance"
        )
        self.assertIn("1 comparison(s) require review", result)
        self.assertIn("not findings of misconduct", result)

    def test_policy_monitor_does_not_infer_missing_company_policy(self):
        workspace = {
            "demo_mode": False,
            "orders": pd.DataFrame([{"po_id": "PO-1", "amount": 5000000}]),
        }
        result = global_agent._policy_monitor_context(
            workspace, "Check procurement policy compliance"
        )
        self.assertIn("cannot infer approval limits", result)

    def test_policy_monitor_excludes_shared_demo_records(self):
        workspace = {
            "demo_mode": True,
            "supplemental_tables": {
                "policies": pd.DataFrame([{
                    "policy_id": "POL-1", "field": "amount",
                    "operator": "lte", "value": "1000",
                }]),
                "orders": pd.DataFrame([{"po_id": "PO-1", "amount": 5000}]),
            },
        }
        result = global_agent._policy_monitor_context(
            workspace, "Check procurement policy compliance"
        )
        self.assertIn("shared demo records are not used", result)

    def test_page_context_selects_only_relevant_workspace_tables(self):
        workspace = {
            "findings": pd.DataFrame([{"finding_type": "Defective goods"}]),
            "evidence": pd.DataFrame([{"po_id": "PO-1"}]),
            "supplier_month": pd.DataFrame([{"supplier": "A"}]),
        }
        frames = _page_frames(workspace, "Findings")
        self.assertEqual(set(frames), {"findings", "evidence"})

    def test_page_summary_reports_real_table_rows_and_fields(self):
        workspace = {
            "monthly": pd.DataFrame([{"po_month": "2026-01", "spend": 100}]),
            "findings": pd.DataFrame([
                {"finding_type": "Defective goods", "severity": "High"},
                {"finding_type": "Missing delivery date", "severity": "Medium"},
            ]),
        }
        result = _page_summary(workspace, "Overview")
        self.assertIn("Overview", result["answer"])
        table = result["table"]
        self.assertEqual(set(table["Data area"]), {"Monthly", "Findings"})
        self.assertEqual(int(table.loc[table["Data area"] == "Findings", "Records available"].iloc[0]), 2)

    def test_page_summary_intent_is_detected_without_matching_unrelated_questions(self):
        self.assertTrue(_is_page_summary("Can you explain this page?"))
        self.assertTrue(_is_page_summary("Summarize this"))
        self.assertFalse(_is_page_summary("Which supplier has the highest exposure?"))


    def test_page_evidence_context_contains_page_and_traceable_ids(self):
        workspace = {
            "findings": pd.DataFrame([{"finding_id": "F-1", "finding_type": "Short delivery"}]),
            "evidence": pd.DataFrame([{
                "finding_id": "F-1", "po_id": "PO-1001",
                "supplier": "Northstar Supplies", "ordered_qty": 10, "received_qty": 8,
            }]),
        }
        context = global_agent._page_evidence_context(workspace, "Findings")
        self.assertIn("Current Seepsight page: Findings", context)
        self.assertIn("F-1", context)
        self.assertIn("PO-1001", context)
        self.assertIn("Northstar Supplies", context)

    def test_page_evidence_context_is_bounded(self):
        workspace = {"findings": pd.DataFrame([
            {"finding_id": f"F-{i}", "po_id": f"PO-{i:05d}"} for i in range(100)
        ])}
        context = global_agent._page_evidence_context(workspace, "Findings", max_rows=5)
        self.assertIn("Showing 5 of 100 available rows", context)
        self.assertIn("PO-00000", context)
        self.assertNotIn("PO-00099", context)

    def test_single_finding_explanation_uses_only_its_linked_evidence(self):
        workspace = {
            "cur": "NGN",
            "findings": pd.DataFrame([{
                "finding_id": "F-10", "finding_type": "Short delivery",
                "entity": "Northstar Supplies", "affected_orders": 1,
                "identified_exposure": 500,
            }]),
            "evidence": pd.DataFrame([
                {"finding_id": "F-10", "po_id": "PO-10"},
                {"finding_id": "F-OTHER", "po_id": "PO-OTHER"},
            ]),
        }
        result = global_agent._finding_explanation_context(
            workspace, "Explain finding F-10"
        )
        self.assertIn("PO-10", result)
        self.assertNotIn("PO-OTHER", result)
        self.assertIn("not a confirmed loss", result)

    def test_ambiguous_findings_are_not_arbitrarily_explained(self):
        workspace = {
            "findings": pd.DataFrame([
                {"finding_id": "F-1", "finding_type": "Short delivery"},
                {"finding_id": "F-2", "finding_type": "Short delivery"},
            ]),
            "evidence": pd.DataFrame(),
        }
        result = global_agent._finding_explanation_context(
            workspace, "Explain the short delivery finding"
        )
        self.assertIn("More than one finding matches", result)
        self.assertIn("F-1", result)
        self.assertIn("F-2", result)

    def test_finding_explanation_requires_explanation_intent(self):
        workspace = {
            "findings": pd.DataFrame([{
                "finding_id": "F-1", "finding_type": "Short delivery",
            }]),
            "evidence": pd.DataFrame(),
        }
        self.assertEqual(
            global_agent._finding_explanation_context(workspace, "How many findings?"),
            "",
        )

    def test_company_mismatch_fails_closed_before_external_retrieval(self):
        workspace = {"company_id": "company-other", "demo_mode": False,
                     "findings": pd.DataFrame([{"finding_id": "F-1"}])}
        fake_streamlit = SimpleNamespace(session_state={
            "seepsight_auth": {"uid": "user-1", "company_id": "company-1"}
        })
        with patch.object(global_agent, "st", fake_streamlit), \
             patch.object(global_agent.ask_engine, "answer_question",
                          return_value={"answer": "verified", "table": None}), \
             patch.object(global_agent.hybrid_retrieval, "retrieve_workspace_context") as retrieve, \
             patch.object(global_agent.nvidia_authorization, "get_authorization") as authorize:
            result = global_agent._investigate(workspace, "Check this finding", "Findings")
        self.assertEqual(result["answer"], "verified")
        retrieve.assert_not_called()
        authorize.assert_not_called()

    def test_demo_workspace_never_uses_external_reasoning(self):
        workspace = {"company_id": "company-1", "demo_mode": True}
        fake_streamlit = SimpleNamespace(session_state={
            "seepsight_auth": {"uid": "user-1", "company_id": "company-1"}
        })
        with patch.object(global_agent, "st", fake_streamlit), \
             patch.object(global_agent.ask_engine, "answer_question",
                          return_value={"answer": "verified demo answer", "table": None}), \
             patch.object(global_agent.hybrid_retrieval, "retrieve_workspace_context") as retrieve:
            result = global_agent._investigate(workspace, "Check this finding", "Findings")
        self.assertEqual(result["answer"], "verified demo answer")
        retrieve.assert_not_called()

    def test_authorised_company_investigation_includes_page_context_and_ids(self):
        workspace = {
            "company_id": "company-1", "demo_mode": False,
            "findings": pd.DataFrame([{"finding_id": "F-1", "finding_type": "Short delivery"}]),
            "evidence": pd.DataFrame([{"finding_id": "F-1", "po_id": "PO-1001"}]),
        }
        fake_streamlit = SimpleNamespace(session_state={
            "seepsight_auth": {"uid": "user-1", "company_id": "company-1"}
        })
        with patch.object(global_agent, "st", fake_streamlit), \
             patch.object(global_agent.ask_engine, "answer_question",
                          return_value={"answer": "Verified: one affected PO.", "table": None}), \
             patch.object(global_agent.nvidia_authorization, "get_authorization", return_value=True), \
             patch.object(global_agent.nvidia_nim, "is_configured", return_value=True), \
             patch.object(global_agent.workspace_module, "cases", return_value={}), \
             patch.object(global_agent.hybrid_retrieval, "retrieve_workspace_context",
                          return_value="Company evidence context"), \
             patch.object(global_agent.semantic_retrieval, "semantic_rank_context",
                          side_effect=lambda question, context: context) as semantic_rank, \
             patch.object(global_agent.procurement_memory, "get_company_memory",
                          return_value=[{"category": "policy", "statement": "Two approvals required.",
                                         "source_ids": ["POL-1"], "confidence": 0.9,
                                         "evidence_summary": "Confirmed policy.", "status": "active"}]), \
             patch.object(global_agent.procurement_memory, "format_memory_context",
                          return_value="CONFIRMED MEMORY: Two approvals required [POL-1]."), \
             patch.object(global_agent.nvidia_nim, "answer_question",
                          return_value={"text": "Review PO-1001 [Evidence: F-1]."}) as answer:
            result = global_agent._investigate(
                workspace, "Why is this order flagged?", "Findings"
            )
        semantic_rank.assert_called_once()
        self.assertIn("AI agent investigation", result["answer"])
        self.assertIn("Verified: one affected PO.", result["answer"])
        self.assertIn("Evidence references", result["answer"])
        self.assertIn("PO-1001", result["answer"])
        prompt_context = answer.call_args.args[1]
        self.assertIn("PAGE-SPECIFIC EVIDENCE CONTEXT", prompt_context)
        self.assertIn("PO-1001", prompt_context)
        self.assertIn("F-1", prompt_context)
        self.assertIn("CONFIRMED MEMORY", prompt_context)


    def test_semantic_retrieval_failure_keeps_lexical_evidence_and_nemotron(self):
        workspace = {
            "company_id": "company-1", "demo_mode": False,
            "findings": pd.DataFrame([{"finding_id": "F-1"}]),
            "evidence": pd.DataFrame([{"finding_id": "F-1", "po_id": "PO-1"}]),
        }
        fake_streamlit = SimpleNamespace(session_state={
            "seepsight_auth": {"uid": "user-1", "company_id": "company-1"}
        })
        with patch.object(global_agent, "st", fake_streamlit), \
             patch.object(global_agent.ask_engine, "answer_question",
                          return_value={"answer": "Verified calculation.", "table": None}), \
             patch.object(global_agent.nvidia_authorization, "get_authorization", return_value=True), \
             patch.object(global_agent.nvidia_nim, "is_configured", return_value=True), \
             patch.object(global_agent.workspace_module, "cases", return_value={}), \
             patch.object(global_agent.hybrid_retrieval, "retrieve_workspace_context",
                          return_value="Lexically retrieved company evidence PO-1."), \
             patch.object(global_agent.semantic_retrieval, "semantic_rank_context",
                          side_effect=RuntimeError("embedding endpoint unavailable")), \
             patch.object(global_agent.procurement_memory, "get_company_memory", return_value=[]), \
             patch.object(global_agent.procurement_memory, "format_memory_context", return_value=""), \
             patch.object(global_agent.nvidia_nim, "answer_question",
                          return_value={"text": "Review PO-1."}) as answer:
            result = global_agent._investigate(
                workspace, "Explain finding F-1", "Findings"
            )
        self.assertIn("AI agent investigation", result["answer"])
        self.assertIn("Verified calculation.", result["answer"])
        self.assertIn("Semantic ranking was unavailable", answer.call_args.args[1])
        self.assertIn("Lexically retrieved company evidence PO-1.", answer.call_args.args[1])


    def test_memory_retrieval_failure_keeps_verified_result(self):
        workspace = {"company_id": "company-1", "demo_mode": False}
        fake_streamlit = SimpleNamespace(session_state={
            "seepsight_auth": {"uid": "user-1", "company_id": "company-1"}
        })
        with patch.object(global_agent, "st", fake_streamlit), \
             patch.object(global_agent.ask_engine, "answer_question",
                          return_value={"answer": "Verified calculation.", "table": None}), \
             patch.object(global_agent.nvidia_authorization, "get_authorization", return_value=True), \
             patch.object(global_agent.nvidia_nim, "is_configured", return_value=True), \
             patch.object(global_agent.workspace_module, "cases", return_value={}), \
             patch.object(global_agent.hybrid_retrieval, "retrieve_workspace_context",
                          return_value="Current evidence"), \
             patch.object(global_agent.semantic_retrieval, "semantic_rank_context",
                          side_effect=lambda question, context: context), \
             patch.object(global_agent.procurement_memory, "get_company_memory",
                          side_effect=RuntimeError("memory store unavailable")), \
             patch.object(global_agent.nvidia_nim, "answer_question",
                          return_value={"text": "AI explanation."}):
            result = global_agent._investigate(
                workspace, "Explain this result", "Findings"
            )
        self.assertIn("Verified calculation.", result["answer"])
        self.assertIn("AI agent investigation", result["answer"])


    def test_bounded_context_preserves_page_evidence_when_retrieval_is_large(self):
        context = global_agent._compose_agent_context(
            "R" * 50000,
            "PO-1001 is visible on the Findings page.",
            "Verified result for finding F-1.",
            max_chars=1000,
        )
        self.assertLessEqual(len(context), 1000)
        self.assertIn("PAGE-SPECIFIC EVIDENCE CONTEXT", context)
        self.assertIn("PO-1001", context)
        self.assertIn("Verified result for finding F-1", context)


    def test_page_context_includes_active_filters_but_excludes_sensitive_state(self):
        fake_streamlit = SimpleNamespace(session_state={
            "supplier_filter": "Northstar Supplies",
            "date_range_filter": "2026-01 to 2026-12",
            "auth_token": "must-not-appear",
            "password": "must-not-appear",
        })
        workspace = {"findings": pd.DataFrame([{"finding_id": "F-1"}])}
        with patch.object(global_agent, "st", fake_streamlit):
            context = global_agent._page_evidence_context(workspace, "Findings")
        self.assertIn("supplier_filter=Northstar Supplies", context)
        self.assertIn("date_range_filter=2026-01 to 2026-12", context)
        self.assertNotIn("must-not-appear", context)


    def test_management_action_tracker_context_uses_explicit_company_register(self):
        workspace = {
            "company_id": "co-1", "demo_mode": False,
            "supplemental_tables": {"management_actions": pd.DataFrame([{
                "action_id": "ACT-1", "action": "Review supplier invoice",
                "status": "open", "due_date": "2020-01-01",
            }])},
        }
        result = global_agent._management_action_tracker_context(
            workspace, "Show management action tracker"
        )
        self.assertIn("1 valid actions", result)
        self.assertIn("overdue", result)

    def test_investigation_history_context_uses_explicit_event_log(self):
        workspace = {
            "company_id": "co-1", "demo_mode": False,
            "supplemental_tables": {"investigation_history": pd.DataFrame([{
                "investigation_id": "INV-1", "finding_id": "F-1",
                "event": "Evidence reviewed", "event_at": "2026-12-01T10:00:00Z",
            }])},
        }
        result = global_agent._investigation_history_context(
            workspace, "Show investigation timeline"
        )
        self.assertIn("1 recorded events", result)
        self.assertIn("Evidence reviewed", result)

    def test_procurement_performance_report_context_uses_explicit_kpi_register(self):
        workspace = {
            "company_id": "co-1", "demo_mode": False,
            "supplemental_tables": {"procurement_performance_metrics": pd.DataFrame([{
                "metric_name": "on_time_delivery", "metric_value": 92,
                "unit": "percent", "period": "2026-Q4",
            }])},
        }
        result = global_agent._procurement_performance_report_context(
            workspace, "Generate procurement KPI report"
        )
        self.assertIn("1 valid metric observations", result)
        self.assertIn("not targets, industry benchmarks", result)

    def test_savings_opportunity_tracker_context_keeps_potential_and_realised_distinct(self):
        workspace = {
            "company_id": "co-1", "demo_mode": False,
            "supplemental_tables": {"savings_opportunities": pd.DataFrame([{
                "opportunity_id": "SAV-1", "title": "Consolidate stationery",
                "status": "under review", "currency": "NGN",
                "potential_value": 50000, "realised_value": None,
            }])},
        }
        result = global_agent._savings_opportunity_tracker_context(
            workspace, "Show savings opportunity tracker"
        )
        self.assertIn("1 valid opportunities", result)
        self.assertIn("not confirmed savings", result)
        self.assertIn("potential estimate", result)

    def test_procurement_alerts_context_uses_company_findings_and_action_register(self):
        workspace = {
            "company_id": "co-1", "demo_mode": False,
            "findings": pd.DataFrame([{
                "finding_id": "F-1", "severity": "high", "status": "open",
                "title": "Recorded discrepancy",
            }]),
            "supplemental_tables": {"management_actions": pd.DataFrame([{
                "action_id": "ACT-1", "action": "Resolve discrepancy",
                "status": "blocked", "due_date": "2020-01-01",
            }])},
        }
        result = global_agent._procurement_alerts_context(
            workspace, "Show procurement alerts"
        )
        self.assertIn("2 recorded review alerts", result)
        self.assertIn("not proof of loss", result)

    def test_financial_exposure_context_uses_potential_exposure_language(self):
        workspace = {
            "company_id": "co-1", "demo_mode": False,
            "findings": pd.DataFrame([{
                "finding_id": "F-1", "currency": "NGN",
                "potential_exposure": 25000,
            }]),
        }
        result = global_agent._financial_exposure_intelligence_context(
            workspace, "Aggregate potential exposure by currency"
        )
        self.assertIn("NGN", result)
        self.assertIn("not confirmed loss", result)

    def test_new_tracker_contexts_exclude_shared_demo_workspaces(self):
        workspace = {
            "company_id": "co-1", "demo_mode": True,
            "findings": pd.DataFrame([{
                "finding_id": "F-1", "severity": "high", "status": "open",
                "currency": "NGN", "potential_exposure": 500,
            }]),
            "management_actions": pd.DataFrame([{
                "action_id": "ACT-1", "action": "Review", "status": "open",
                "due_date": "2020-01-01",
            }]),
        }
        cases = [
            (global_agent._management_action_tracker_context, "Show management action tracker"),
            (global_agent._investigation_history_context, "Show investigation timeline"),
            (global_agent._procurement_performance_report_context, "Generate procurement KPI report"),
            (global_agent._savings_opportunity_tracker_context, "Show savings opportunity tracker"),
            (global_agent._procurement_alerts_context, "Show procurement alerts"),
            (global_agent._financial_exposure_intelligence_context, "Aggregate potential exposure by currency"),
        ]
        for helper, question in cases:
            with self.subTest(helper=helper.__name__):
                result = helper(workspace, question)
                self.assertIn("shared demo records are not used", result)


    def test_new_tracker_contexts_require_confirmed_company_workspace(self):
        workspace = {
            "company_id": "",
            "demo_mode": False,
            "findings": pd.DataFrame([{
                "finding_id": "F-1", "severity": "high", "status": "open",
                "currency": "NGN", "potential_exposure": 500,
            }]),
            "management_actions": pd.DataFrame([{
                "action_id": "ACT-1", "action": "Review", "status": "open",
                "due_date": "2020-01-01",
            }]),
        }
        cases = [
            (global_agent._management_action_tracker_context, "Show management action tracker"),
            (global_agent._investigation_history_context, "Show investigation timeline"),
            (global_agent._procurement_performance_report_context, "Generate procurement KPI report"),
            (global_agent._savings_opportunity_tracker_context, "Show savings opportunity tracker"),
            (global_agent._procurement_alerts_context, "Show procurement alerts"),
            (global_agent._financial_exposure_intelligence_context, "Aggregate potential exposure by currency"),
        ]
        for helper, question in cases:
            with self.subTest(helper=helper.__name__):
                result = helper(workspace, question)
                self.assertIn("company workspace could not be confirmed", result)


if __name__ == "__main__":
    unittest.main()
