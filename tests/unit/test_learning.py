"""Unit tests for weekly outcome learning, holdout backtest, and human approval."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from gtm_engineering.config import load_json, load_yaml
from gtm_engineering.connectors import CSVConnector
from gtm_engineering.learning import (
    ApprovalError,
    approve_proposal,
    propose_rule_changes,
    write_proposal_artifacts,
)

ROOT = Path(__file__).resolve().parents[2]
RULES = load_yaml(ROOT / "config" / "rules.yaml")
APPROVERS = load_json(ROOT / "config" / "approvers.example.json")
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)


def test_insufficient_deals_proposes_nothing():
    tiny = [
        {"deal_id": "1", "outcome": "won", "closed_at": "2026-11-01", "signals_present": "pricing_page_visit"},
        {"deal_id": "2", "outcome": "lost", "closed_at": "2026-11-02", "signals_present": "content_download"},
    ]
    prop = propose_rule_changes(tiny, RULES, NOW)
    assert prop["status"] == "INSUFFICIENT_DATA"
    assert prop["changes"] == []
    assert prop["backtest"]["passed"] is False


def test_seed_deals_produce_backtested_proposal_and_enforce_human_approval(tmp_path):
    deals = CSVConnector(ROOT / "seeds").list_closed_deals()
    prop = propose_rule_changes(deals, RULES, NOW)
    assert prop["status"] == "PROPOSAL_READY"
    assert prop["backtest"]["passed"] is True
    assert len(prop["changes"]) >= 2

    files = write_proposal_artifacts(prop, tmp_path)
    sha = files["changeset_sha256"]

    # Automated identity must be rejected
    with pytest.raises(ApprovalError, match="automated identity"):
        approve_proposal(tmp_path, sha, "claude-agent", APPROVERS, NOW)

    # Wrong hash must be rejected
    with pytest.raises(ApprovalError, match="SHA-256"):
        approve_proposal(tmp_path, "0" * 64, "revops-lead", APPROVERS, NOW)

    # Valid named human approval succeeds and logs to approvals.jsonl
    rec = approve_proposal(tmp_path, sha, "revops-lead", APPROVERS, NOW)
    assert rec["approver_name"] == "Priya Patel"
    assert (tmp_path / "approvals.jsonl").exists()

    # Tampering with candidate rules after generation is caught
    (tmp_path / "rules.candidate.yaml").write_text("version: tampered\n", encoding="utf-8")
    with pytest.raises(ApprovalError, match="modified"):
        approve_proposal(tmp_path, sha, "revops-lead", APPROVERS, NOW)
