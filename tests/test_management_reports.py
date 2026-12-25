import pandas as pd

from seepsight.management_reports import generate_management_report, format_management_report


def test_report_uses_distinct_findings_and_separates_potential_exposure():
    workspace = {
        "cur": "NGN",
        "findings": pd.DataFrame([
            {"finding_id": "F-1", "finding_type": "Price variance", "severity": "High", "identified_exposure": 1200},
            {"finding_id": "F-1", "finding_type": "Price variance", "severity": "High", "identified_exposure": 1200},
            {"finding_id": "F-2", "finding_type": "Short delivery", "severity": "Medium", "identified_exposure": None},
        ]),
        "evidence": pd.DataFrame([
            {"finding_id": "F-1", "po_id": "PO-1", "invoice_id": "INV-1"},
            {"finding_id": "F-2", "po_id": "PO-2"},
        ]),
    }
    report = generate_management_report(workspace)
    assert report["metrics"]["finding_count"] == 2
    assert report["metrics"]["potential_exposure"] == 1200
    rendered = format_management_report(report)
    assert "not confirmed loss" in rendered
    assert "PO-1" in rendered and "INV-1" in rendered
    assert "PO-2" in rendered


def test_missing_tables_are_unavailable_not_zero_or_clean():
    report = generate_management_report({})
    assert report["metrics"]["finding_count"] is None
    assert report["metrics"]["potential_exposure"] is None
    sections = {item["name"]: item for item in report["sections"]}
    assert sections["Findings overview"]["status"] == "unavailable"
    assert sections["Supporting evidence"]["status"] == "unavailable"
    assert sections["Supplier performance"]["status"] == "unavailable"
    rendered = format_management_report(report)
    assert "not quantified" in rendered
    assert "unavailable" in rendered


def test_non_finite_and_non_positive_exposure_is_excluded():
    workspace = {
        "findings": pd.DataFrame([
            {"finding_id": "F-1", "identified_exposure": float("inf")},
            {"finding_id": "F-2", "identified_exposure": -50},
            {"finding_id": "F-3", "identified_exposure": 200},
        ])
    }
    report = generate_management_report(workspace)
    assert report["metrics"]["potential_exposure"] == 200


def test_spend_trend_requires_recognised_date_and_amount_fields():
    report = generate_management_report({
        "monthly": pd.DataFrame([{"period": "2026-01", "spend": 100}, {"period": "2026-02", "spend": 125}])
    })
    section = next(item for item in report["sections"] if item["name"] == "Spend trend")
    assert section["status"] == "available"
    assert section["items"] == [
        {"period": "2026-01", "spend": 100.0},
        {"period": "2026-02", "spend": 125.0},
    ]


def test_evidence_references_are_exact_and_capped():
    evidence = pd.DataFrame([{"finding_id": "F-1", "po_id": f"PO-{i}"} for i in range(150)])
    report = generate_management_report({"evidence": evidence})
    assert len(report["evidence_references"]) == 100
    assert "PO-0" in report["evidence_references"]
    assert "PO-149" not in report["evidence_references"]
