"""Closed-loop learning from closed-won and closed-lost deals.

How learning works here:
  1. Sort closed deals chronologically and split into training (earlier) and holdout (later).
  2. Require minimum won and lost counts before proposing any change.
  3. Compare win rate when each signal was present vs absent on the training set.
  4. Propose bounded, conservative weight adjustments to scoring.signal_weights.
  5. Backtest old vs candidate weights on the holdout set (never seen during fitting).
  6. Write a SHA-256-pinned change set for a named human to review and approve.
  7. Never auto-apply changes to config/rules.yaml.

Ported from signal-to-action-router (sofl/reweight.py, backtest.py, approval.py)
and account-signal-scoring-agent (adaptive_scoring.py).
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from gtm_engineering.config import dump_yaml


class ApprovalError(ValueError):
    """Raised when an approval request fails identity, hash, or gate checks."""


def _parse_signals(raw: Any) -> set[str]:
    if isinstance(raw, (list, set, tuple)):
        return {str(x).strip().lower() for x in raw if str(x).strip()}
    return {s.strip().lower() for s in str(raw or "").split(";") if s.strip()}


def _score_deal(deal: dict[str, Any], weights: dict[str, Any]) -> float:
    sigs = _parse_signals(deal.get("signals_present"))
    return sum(float(weights.get(s, 0.0)) for s in sigs)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sha256_file(path: Path) -> str:
    return _sha256_bytes(path.read_bytes())


def backtest_rules(
    holdout_deals: list[dict[str, Any]],
    old_weights: dict[str, Any],
    new_weights: dict[str, Any],
    threshold: float,
) -> dict[str, Any]:
    """Compare old vs candidate signal weights on chronological holdout deals."""

    def evaluate(weights: dict[str, Any]) -> dict[str, Any]:
        won_scores: list[float] = []
        lost_scores: list[float] = []
        flagged_won = 0
        flagged_total = 0
        for d in holdout_deals:
            s = _score_deal(d, weights)
            is_won = str(d.get("outcome", "")).strip().lower() == "won"
            if is_won:
                won_scores.append(s)
            else:
                lost_scores.append(s)
            if s >= threshold:
                flagged_total += 1
                if is_won:
                    flagged_won += 1
        mean_won = sum(won_scores) / len(won_scores) if won_scores else 0.0
        mean_lost = sum(lost_scores) / len(lost_scores) if lost_scores else 0.0
        precision = (flagged_won / flagged_total) if flagged_total else 0.0
        return {
            "mean_won_score": round(mean_won, 2),
            "mean_lost_score": round(mean_lost, 2),
            "separation": round(mean_won - mean_lost, 2),
            "flagged_count": flagged_total,
            "flagged_win_rate": round(precision, 4),
        }

    old_m = evaluate(old_weights)
    new_m = evaluate(new_weights)
    separation_delta = round(new_m["separation"] - old_m["separation"], 2)
    win_rate_delta = round(new_m["flagged_win_rate"] - old_m["flagged_win_rate"], 4)
    passed = (separation_delta >= 0.0) and (win_rate_delta >= 0.0) and (
        separation_delta > 0.0 or win_rate_delta > 0.0
    )
    return {
        "holdout_count": len(holdout_deals),
        "threshold": threshold,
        "old": old_m,
        "candidate": new_m,
        "separation_delta": separation_delta,
        "flagged_win_rate_delta": win_rate_delta,
        "passed": passed,
    }


def _bump_minor(version: str) -> str:
    parts = [int(p) for p in re.findall(r"\d+", str(version or "0.1.0"))]
    while len(parts) < 3:
        parts.append(0)
    return f"{parts[0]}.{parts[1] + 1}.0"


def propose_rule_changes(
    closed_deals: list[dict[str, Any]],
    rules: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Compare recorded signals against closed deals and propose a backtested rule diff."""
    lcfg = rules.get("learning", {})
    min_won = int(lcfg.get("min_won_deals", 5))
    min_lost = int(lcfg.get("min_lost_deals", 5))
    min_signal_n = int(lcfg.get("min_signal_observations", 3))
    holdout_ratio = float(lcfg.get("holdout_ratio", 0.3))
    max_step = int(lcfg.get("max_weight_step", 3))
    min_w = int(lcfg.get("min_weight", 1))
    max_w = int(lcfg.get("max_weight", 25))
    bt_threshold = float(lcfg.get("backtest_signal_threshold", 15))

    ordered = sorted(closed_deals, key=lambda d: (str(d.get("closed_at", "")), str(d.get("deal_id", ""))))
    won_all = [d for d in ordered if str(d.get("outcome", "")).strip().lower() == "won"]
    lost_all = [d for d in ordered if str(d.get("outcome", "")).strip().lower() == "lost"]

    loss_reasons: dict[str, int] = {}
    for d in lost_all:
        reason = (d.get("loss_reason") or "unspecified").strip().lower()
        loss_reasons[reason] = loss_reasons.get(reason, 0) + 1

    if len(won_all) < min_won or len(lost_all) < min_lost:
        return {
            "status": "INSUFFICIENT_DATA",
            "generated_at": now.isoformat(),
            "current_version": rules.get("version", "0.1.0"),
            "candidate_version": rules.get("version", "0.1.0"),
            "deal_counts": {"total": len(ordered), "won": len(won_all), "lost": len(lost_all)},
            "min_required": {"won": min_won, "lost": min_lost},
            "loss_reasons": loss_reasons,
            "signal_stats": [],
            "changes": [],
            "backtest": {"passed": False, "reason": "Insufficient closed deals for proposal."},
            "candidate_rules": copy.deepcopy(rules),
        }

    split_idx = max(1, round(len(ordered) * (1.0 - holdout_ratio)))
    train = ordered[:split_idx]
    holdout = ordered[split_idx:]
    if len(holdout) < 2:
        train = ordered[:-2]
        holdout = ordered[-2:]

    current_weights = dict(rules.get("scoring", {}).get("signal_weights", {}))
    candidate_weights = dict(current_weights)
    signal_stats: list[dict[str, Any]] = []
    changes: list[dict[str, Any]] = []

    for sig, cur_val in sorted(current_weights.items()):
        cur_w = int(cur_val)
        with_sig = [d for d in train if sig in _parse_signals(d.get("signals_present"))]
        without_sig = [d for d in train if sig not in _parse_signals(d.get("signals_present"))]
        if len(with_sig) < min_signal_n or len(without_sig) < min_signal_n:
            signal_stats.append(
                {
                    "signal": sig,
                    "current_weight": cur_w,
                    "n_with": len(with_sig),
                    "n_without": len(without_sig),
                    "lift": None,
                    "action": "hold_low_n",
                }
            )
            continue

        win_with = sum(1 for d in with_sig if str(d.get("outcome", "")).lower() == "won") / len(with_sig)
        win_without = sum(1 for d in without_sig if str(d.get("outcome", "")).lower() == "won") / len(without_sig)
        lift = round(win_with - win_without, 4)

        delta = 0
        if lift >= 0.15:
            delta = min(max_step, max(1, round(lift * 10)))
        elif lift <= -0.15:
            delta = -min(max_step, max(1, round(abs(lift) * 10)))

        proposed = max(min_w, min(max_w, cur_w + delta))
        signal_stats.append(
            {
                "signal": sig,
                "current_weight": cur_w,
                "proposed_weight": proposed,
                "n_with": len(with_sig),
                "n_without": len(without_sig),
                "win_rate_with": round(win_with, 4),
                "win_rate_without": round(win_without, 4),
                "lift": lift,
                "action": "adjust" if proposed != cur_w else "keep",
            }
        )
        if proposed != cur_w:
            candidate_weights[sig] = proposed
            changes.append(
                {
                    "field": f"scoring.signal_weights.{sig}",
                    "old": cur_w,
                    "new": proposed,
                    "lift": lift,
                    "train_n_with": len(with_sig),
                }
            )

    candidate_rules = copy.deepcopy(rules)
    candidate_rules["version"] = _bump_minor(str(rules.get("version", "0.1.0")))
    candidate_rules.setdefault("scoring", {})["signal_weights"] = candidate_weights

    backtest = backtest_rules(holdout, current_weights, candidate_weights, bt_threshold)
    status = "PROPOSAL_READY" if (changes and backtest["passed"]) else ("NO_CHANGES" if not changes else "GATE_FAILED")

    return {
        "status": status,
        "generated_at": now.isoformat(),
        "current_version": rules.get("version", "0.1.0"),
        "candidate_version": candidate_rules["version"],
        "deal_counts": {
            "total": len(ordered),
            "won": len(won_all),
            "lost": len(lost_all),
            "train": len(train),
            "holdout": len(holdout),
        },
        "loss_reasons": loss_reasons,
        "signal_stats": signal_stats,
        "changes": changes,
        "backtest": backtest,
        "candidate_rules": candidate_rules,
    }


def write_proposal_artifacts(proposal: dict[str, Any], out_dir: Path | str) -> dict[str, Any]:
    """Write rules.candidate.yaml and SHA-256-pinned ruleset_change.json to out_dir."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    cand_path = out / "rules.candidate.yaml"
    cand_yaml = dump_yaml(proposal["candidate_rules"]) + "\n"
    cand_path.write_text(cand_yaml, encoding="utf-8")
    cand_sha = _sha256_file(cand_path)

    change_doc = {k: v for k, v in proposal.items() if k != "candidate_rules"}
    change_doc["candidate_rules_file"] = cand_path.name
    change_doc["candidate_rules_sha256"] = cand_sha

    cs_path = out / "ruleset_change.json"
    cs_path.write_text(json.dumps(change_doc, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    cs_sha = _sha256_file(cs_path)
    return {
        "changeset_path": str(cs_path),
        "candidate_rules_path": str(cand_path),
        "changeset_sha256": cs_sha,
        "candidate_rules_sha256": cand_sha,
    }


def approve_proposal(
    out_dir: Path | str,
    changeset_sha256: str,
    approver_id: str,
    approvers_config: dict[str, Any],
    now: datetime,
) -> dict[str, Any]:
    """Record a named-human approval for a backtested change set. Never modifies config/rules.yaml."""
    out = Path(out_dir)
    cs_path = out / "ruleset_change.json"
    cand_path = out / "rules.candidate.yaml"
    if not cs_path.exists() or not cand_path.exists():
        raise ApprovalError(f"No proposal artifacts found in {out}. Run gtm-eng learn first.")

    blocked = {b.lower() for b in approvers_config.get("blocked_identities", [])}
    if (approver_id or "").strip().lower() in blocked or any(
        tok in (approver_id or "").lower() for tok in ("bot", "agent", "claude", "gpt", "service")
    ):
        raise ApprovalError(f"'{approver_id}' is an automated identity and cannot approve rule changes.")

    who = approvers_config.get("approvers", {}).get(approver_id)
    if not who:
        raise ApprovalError(f"Unknown approver '{approver_id}'. Add named humans to approvers config.")

    if not re.fullmatch(r"[0-9a-f]{64}", (changeset_sha256 or "").strip()):
        raise ApprovalError("Approval requires the full 64-character SHA-256 of ruleset_change.json.")

    actual_cs_sha = _sha256_file(cs_path)
    if changeset_sha256 != actual_cs_sha:
        raise ApprovalError("SHA-256 does not match ruleset_change.json on disk.")

    cs = json.loads(cs_path.read_text(encoding="utf-8"))
    if _sha256_file(cand_path) != cs.get("candidate_rules_sha256"):
        raise ApprovalError("rules.candidate.yaml was modified after proposal generation; re-run learn.")

    if not (cs.get("backtest") or {}).get("passed"):
        raise ApprovalError("Backtest gate did not pass; this change set cannot be approved.")

    ttl_hours = int(approvers_config.get("approval_ttl_hours", 48))
    record = {
        "event": "approved",
        "approved_at": now.isoformat(),
        "expires_at": (now + timedelta(hours=ttl_hours)).isoformat(),
        "approver_id": approver_id,
        "approver_name": who["name"],
        "changeset_sha256": actual_cs_sha,
        "candidate_version": cs.get("candidate_version", ""),
    }
    log_path = out / "approvals.jsonl"
    with log_path.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")
    return record
