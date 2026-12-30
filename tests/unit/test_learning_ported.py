"""Learning tests ported from signal-to-action-router feedback loop and joint-lift estimator:
minimum samples, bounded steps, holdout backtest, agent identity detection, hash-pinned approval."""

import copy
import csv
import json
from datetime import timedelta
from pathlib import Path

import pytest

from gtm_engineering.learning import (
    ApprovalError,
    approve_proposal,
    backtest_rules,
    propose_rule_changes,
)
from gtm_engineering.learning.feedback import _bump_minor, _parse_signals, write_proposal_artifacts

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def deals():
    with (ROOT / "seeds" / "closed_deals.csv").open(encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


@pytest.fixture
def proposal_dir(deals, rules, now, tmp_path):
    prop = propose_rule_changes(deals, rules, now)
    files = write_proposal_artifacts(prop, tmp_path)
    return tmp_path, prop, files


def test_parse_signals_accepts_strings_and_lists():
    assert _parse_signals("Demo_Requested; pricing_page_visit ;;") == {"demo_requested", "pricing_page_visit"}
    assert _parse_signals(["A", " b "]) == {"a", "b"}
    assert _parse_signals(None) == set()


def test_bump_minor_version():
    assert _bump_minor("0.1.0") == "0.2.0"
    assert _bump_minor("1.9") == "1.10.0"


def test_insufficient_data_proposes_nothing(deals, rules, now):
    few = [d for d in deals if d["outcome"] == "won"][:3] + [d for d in deals if d["outcome"] == "lost"]
    p = propose_rule_changes(few, rules, now)
    assert p["status"] == "INSUFFICIENT_DATA"
    assert p["changes"] == []
    assert p["candidate_rules"] == rules
    assert p["backtest"]["passed"] is False


def test_sample_proposal_is_ready_and_bounded(deals, rules, now):
    before = copy.deepcopy(rules)
    p = propose_rule_changes(deals, rules, now)
    assert p["status"] == "PROPOSAL_READY"
    assert p["candidate_version"] == "0.2.0"
    assert rules == before  # input rules are never mutated
    max_step = rules["learning"]["max_weight_step"]
    for c in p["changes"]:
        assert 0 < abs(c["new"] - c["old"]) <= max_step
        assert rules["learning"]["min_weight"] <= c["new"] <= rules["learning"]["max_weight"]
    assert p["backtest"]["passed"] is True
    dc = p["deal_counts"]
    assert dc["train"] + dc["holdout"] == dc["total"] == len(deals)
    assert dc["holdout"] >= 2


def test_low_observation_signals_are_held(deals, rules, now):
    r = copy.deepcopy(rules)
    r["scoring"]["signal_weights"]["never_seen_signal"] = 5
    p = propose_rule_changes(deals, r, now)
    stat = next(s for s in p["signal_stats"] if s["signal"] == "never_seen_signal")
    assert stat["action"] == "hold_low_n" and stat["lift"] is None
    assert p["candidate_rules"]["scoring"]["signal_weights"]["never_seen_signal"] == 5


def test_weight_step_is_capped_by_config(deals, rules, now):
    r = copy.deepcopy(rules)
    r["learning"]["max_weight_step"] = 1
    p = propose_rule_changes(deals, r, now)
    assert p["changes"]
    assert all(abs(c["new"] - c["old"]) <= 1 for c in p["changes"])


def test_weights_respect_min_and_max(deals, rules, now):
    r = copy.deepcopy(rules)
    r["learning"]["max_weight"] = 8
    r["learning"]["min_weight"] = 6
    p = propose_rule_changes(deals, r, now)
    for w in p["candidate_rules"]["scoring"]["signal_weights"].values():
        assert 6 <= int(w) <= 8 or int(w) in r["scoring"]["signal_weights"].values()


def test_chronological_split_ignores_input_order(deals, rules, now):
    a = propose_rule_changes(deals, rules, now)
    b = propose_rule_changes(list(reversed(deals)), rules, now)
    assert a["changes"] == b["changes"] and a["backtest"] == b["backtest"]


def test_loss_reasons_counted(deals, rules, now):
    p = propose_rule_changes(deals, rules, now)
    lost = sum(1 for d in deals if d["outcome"] == "lost")
    assert sum(p["loss_reasons"].values()) == lost


def test_backtest_identical_weights_do_not_pass(deals, rules):
    w = rules["scoring"]["signal_weights"]
    bt = backtest_rules(deals, w, w, 16)
    assert bt["passed"] is False
    assert bt["separation_delta"] == 0 and bt["flagged_win_rate_delta"] == 0


def test_backtest_rewards_better_separation():
    holdout = [
        {"outcome": "won", "signals_present": "good"},
        {"outcome": "won", "signals_present": "good;bad"},
        {"outcome": "lost", "signals_present": "bad"},
        {"outcome": "lost", "signals_present": "bad"},
    ]
    bt = backtest_rules(holdout, {"good": 5, "bad": 5}, {"good": 8, "bad": 2}, 8)
    assert bt["candidate"]["separation"] > bt["old"]["separation"]
    assert bt["passed"] is True
    worse = backtest_rules(holdout, {"good": 5, "bad": 5}, {"good": 2, "bad": 8}, 8)
    assert worse["passed"] is False


def test_artifacts_are_hash_pinned_and_deterministic(deals, rules, now, tmp_path):
    p = propose_rule_changes(deals, rules, now)
    a = write_proposal_artifacts(p, tmp_path / "a")
    b = write_proposal_artifacts(p, tmp_path / "b")
    assert a["changeset_sha256"] == b["changeset_sha256"]
    cs = json.loads((tmp_path / "a" / "ruleset_change.json").read_text())
    assert cs["candidate_rules_sha256"] == a["candidate_rules_sha256"]
    assert "candidate_rules" not in cs


def test_named_human_approval_records_expiry(proposal_dir, approvers, now):
    out, prop, files = proposal_dir
    assert prop["status"] == "PROPOSAL_READY"
    rec = approve_proposal(out, files["changeset_sha256"], "revops-lead", approvers, now)
    assert rec["approver_name"] == approvers["approvers"]["revops-lead"]["name"]
    ttl = int(approvers.get("approval_ttl_hours", 48))
    assert rec["expires_at"] == (now + timedelta(hours=ttl)).isoformat()
    lines = (out / "approvals.jsonl").read_text().splitlines()
    assert len(lines) == 1 and json.loads(lines[0])["event"] == "approved"


@pytest.mark.parametrize("who", ["claude", "grok-bot", "ci-agent", "gpt-service", ""])
def test_automated_identities_cannot_approve(proposal_dir, approvers, now, who):
    out, _, files = proposal_dir
    with pytest.raises(ApprovalError):
        approve_proposal(out, files["changeset_sha256"], who, approvers, now)
    assert not (out / "approvals.jsonl").exists()


def test_blocked_identity_list_is_enforced(proposal_dir, approvers, now):
    out, _, files = proposal_dir
    cfg = {**approvers, "blocked_identities": ["revops-lead"]}
    with pytest.raises(ApprovalError, match="automated identity"):
        approve_proposal(out, files["changeset_sha256"], "revops-lead", cfg, now)


def test_unknown_approver_rejected(proposal_dir, approvers, now):
    out, _, files = proposal_dir
    with pytest.raises(ApprovalError, match="Unknown approver"):
        approve_proposal(out, files["changeset_sha256"], "someone-else", approvers, now)


def test_short_or_wrong_hash_rejected(proposal_dir, approvers, now):
    out, _, files = proposal_dir
    with pytest.raises(ApprovalError, match="64-character"):
        approve_proposal(out, files["changeset_sha256"][:12], "revops-lead", approvers, now)
    with pytest.raises(ApprovalError, match="does not match"):
        approve_proposal(out, "0" * 64, "revops-lead", approvers, now)


def test_tampered_candidate_rejected(proposal_dir, approvers, now):
    out, _, files = proposal_dir
    cand = out / "rules.candidate.yaml"
    cand.write_text(cand.read_text() + "# edited\n")
    with pytest.raises(ApprovalError, match="modified"):
        approve_proposal(out, files["changeset_sha256"], "revops-lead", approvers, now)


def test_missing_artifacts_rejected(approvers, now, tmp_path):
    with pytest.raises(ApprovalError, match="No proposal artifacts"):
        approve_proposal(tmp_path, "0" * 64, "revops-lead", approvers, now)


def test_failed_gate_blocks_approval(deals, rules, now, approvers, tmp_path):
    p = propose_rule_changes(deals, rules, now)
    p["backtest"] = {**p["backtest"], "passed": False}
    files = write_proposal_artifacts(p, tmp_path)
    with pytest.raises(ApprovalError, match="gate"):
        approve_proposal(tmp_path, files["changeset_sha256"], "revops-lead", approvers, now)


def test_approval_never_writes_config(proposal_dir, approvers, now):
    cfg = ROOT / "config" / "rules.yaml"
    before = cfg.read_bytes()
    out, _, files = proposal_dir
    approve_proposal(out, files["changeset_sha256"], "revops-lead", approvers, now)
    assert cfg.read_bytes() == before
