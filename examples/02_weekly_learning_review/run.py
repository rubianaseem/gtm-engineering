"""Scenario 2: weekly closed-deal learning proposal, holdout backtest, and human approval."""

from datetime import UTC, datetime
from pathlib import Path

from gtm_engineering.config import load_json, load_yaml
from gtm_engineering.connectors import CSVConnector
from gtm_engineering.learning import (
    approve_proposal,
    propose_rule_changes,
    write_proposal_artifacts,
)

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out" / "example_02"
NOW = datetime(2026, 12, 30, 12, 0, tzinfo=UTC)

rules = load_yaml(ROOT / "config" / "rules.yaml")
deals = CSVConnector(ROOT / "seeds").list_closed_deals()
proposal = propose_rule_changes(deals, rules, NOW)
files = write_proposal_artifacts(proposal, OUT)

print(f"Status: {proposal['status']} | Backtest passed: {proposal['backtest']['passed']}")
for ch in proposal["changes"]:
    print(f"  {ch['field']}: {ch['old']} -> {ch['new']} (train lift={ch['lift']:+.2f})")

approvers = load_json(ROOT / "config" / "approvers.example.json")
rec = approve_proposal(OUT, files["changeset_sha256"], "revops-lead", approvers, NOW)
print(f"Approved by {rec['approver_name']} for candidate v{rec['candidate_version']} (config/rules.yaml unchanged).")
