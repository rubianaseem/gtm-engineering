"""Command-line interface for gtm-engineering.

Subcommands:
  run      Run the full pipeline (intake -> identity -> scoring -> routing -> handoff -> followup -> learn)
  check    Check read-only connector configuration (csv, hubspot, salesforce)
  learn    Run only the weekly closed-deal learning proposal and backtest
  approve  Record named-human approval for a SHA-256-pinned rule proposal
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gtm_engineering.config import default_repo_root, load_json, load_yaml
from gtm_engineering.connectors import (
    CSVConnector,
    HubSpotReadOnlyConnector,
    SalesforceReadOnlyConnector,
)
from gtm_engineering.followup import build_evidence_pack, draft_followup, evaluate_enrolment
from gtm_engineering.handoff import run_handoffs
from gtm_engineering.identity import AccountResolver
from gtm_engineering.intake import run_intake
from gtm_engineering.learning import (
    ApprovalError,
    approve_proposal,
    propose_rule_changes,
    write_proposal_artifacts,
)
from gtm_engineering.routing import route_leads
from gtm_engineering.scoring import score_lead


def _parse_now(raw: str | None) -> datetime:
    if not raw:
        return datetime(2026, 12, 30, 12, 0, tzinfo=UTC)
    dt = datetime.fromisoformat(raw)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _write_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    if not rows:
        path.write_text("", encoding="utf-8")
        return
    fieldnames = list(rows[0].keys())
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=fieldnames)
        w.writeheader()
        w.writerows(rows)


def _get_connector(provider: str, data_dir: Path):
    if provider == "csv":
        return CSVConnector(data_dir)
    if provider == "hubspot":
        return HubSpotReadOnlyConnector()
    if provider == "salesforce":
        return SalesforceReadOnlyConnector()
    raise ValueError(f"Unknown connector: {provider}")


def run_pipeline(
    data_dir: Path,
    rules_path: Path,
    out_dir: Path,
    now: datetime,
    provider: str = "csv",
) -> dict[str, Any]:
    """Execute the full GTM engineering pipeline and write review artifacts to out_dir."""
    rules = load_yaml(rules_path)
    connector = _get_connector(provider, data_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    raw_leads = connector.list_leads()
    accounts = connector.list_accounts()
    reps = connector.list_reps()
    signals = connector.list_signals()
    meetings = connector.list_meetings()
    closed_deals = connector.list_closed_deals()

    # 1. Intake
    intake_res = run_intake(raw_leads, rules)

    # 2. Identity resolution
    resolver = AccountResolver(accounts)
    signals_by_acct: dict[str, list[dict[str, Any]]] = {}
    for s in signals:
        aid = (s.get("account_id") or "").strip()
        if aid:
            signals_by_acct.setdefault(aid, []).append(s)

    # 3. Scoring
    scored_leads: list[dict[str, Any]] = []
    score_snapshots: list[dict[str, Any]] = []
    for lead in intake_res["leads"]:
        ident = resolver.resolve(lead)
        acct = ident.get("account")
        acct_signals = signals_by_acct.get(ident["account_id"], []) if ident["matched"] else []
        score = score_lead(lead, acct, acct_signals, rules, now)
        scored_leads.append({"lead": lead, "identity": ident, "score": score})
        score_snapshots.append(
            {
                "lead_id": lead["lead_id"],
                "email": lead["email"],
                "account_id": ident["account_id"],
                "match_method": ident["match_method"],
                "total_score": score["total_score"],
                "tier": score["tier"],
                "signals_present": ";".join(score["signals_present"]),
                "scored_at": score["scored_at"],
            }
        )

    # 4. Routing
    assignments = route_leads(scored_leads, reps, rules)

    # 5. SDR-to-AE handoffs
    handoffs = run_handoffs(meetings, rules, now)

    # 6. Follow-up gates + grounded drafts
    all_company_names = [a.get("company_name", "") for a in accounts if a.get("company_name")]
    enrolment_decisions: list[dict[str, Any]] = []
    followup_drafts: list[dict[str, Any]] = []
    for item in scored_leads:
        lead = item["lead"]
        ident = item["identity"]
        score = item["score"]
        acct = ident.get("account")
        gate = evaluate_enrolment(lead, acct, score)
        enrolment_decisions.append(gate)
        if gate["eligible"]:
            cname = (acct.get("company_name") if acct else "") or lead.get("company") or "your team"
            pack = build_evidence_pack(
                ident["account_id"],
                signals_by_acct.get(ident["account_id"], []),
                rules,
                now,
            )
            draft = draft_followup(lead, cname, pack, all_company_names, rules)
            followup_drafts.append(draft)

    # 7. Weekly learning proposal from closed deals
    proposal = propose_rule_changes(closed_deals, rules, now)
    proposal_files = write_proposal_artifacts(proposal, out_dir / "learning")

    # Write review artifacts
    _write_csv(out_dir / "assignments.csv", assignments)
    _write_csv(out_dir / "score_snapshots.csv", score_snapshots)
    (out_dir / "quarantined.json").write_text(json.dumps(intake_res["quarantined"], indent=2) + "\n", encoding="utf-8")
    (out_dir / "handoffs.json").write_text(json.dumps(handoffs, indent=2) + "\n", encoding="utf-8")
    (out_dir / "followup_drafts.json").write_text(json.dumps(followup_drafts, indent=2) + "\n", encoding="utf-8")
    (out_dir / "enrolment_decisions.json").write_text(
        json.dumps(enrolment_decisions, indent=2) + "\n", encoding="utf-8"
    )

    summary = {
        "rules_version": rules.get("version", "0.1.0"),
        "intake": {
            "raw": len(raw_leads),
            "kept": len(intake_res["leads"]),
            "duplicates": len(intake_res["duplicates"]),
            "quarantined": len(intake_res["quarantined"]),
        },
        "identity": {
            "matched": sum(1 for x in scored_leads if x["identity"]["matched"]),
            "unresolved": sum(1 for x in scored_leads if not x["identity"]["matched"]),
        },
        "routing": {
            "hot": sum(1 for a in assignments if a["tier"] == "HOT"),
            "warm": sum(1 for a in assignments if a["tier"] == "WARM"),
            "nurture": sum(1 for a in assignments if a["tier"] == "NURTURE"),
        },
        "handoffs": {
            "ready": sum(1 for h in handoffs if h["status"] == "READY_FOR_AE"),
            "send_back": sum(1 for h in handoffs if h["status"] == "SEND_BACK_TO_SDR"),
            "requalify": sum(1 for h in handoffs if h["status"] == "REQUALIFY"),
        },
        "followup": {
            "eligible": sum(1 for e in enrolment_decisions if e["eligible"]),
            "blocked": sum(1 for e in enrolment_decisions if not e["eligible"]),
            "drafts_ready": sum(1 for d in followup_drafts if d["status"] == "READY_FOR_REVIEW"),
        },
        "learning": {
            "status": proposal["status"],
            "proposed_changes": len(proposal["changes"]),
            "backtest_passed": bool((proposal.get("backtest") or {}).get("passed")),
            "changeset_sha256": proposal_files["changeset_sha256"],
        },
        "output_dir": str(out_dir),
    }
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def _print_summary(summary: dict[str, Any], assignments: list[dict[str, Any]] | None = None) -> None:
    i = summary["intake"]
    idn = summary["identity"]
    rt = summary["routing"]
    ho = summary["handoffs"]
    fu = summary["followup"]
    lr = summary["learning"]
    print(f"gtm-engineering v{summary['rules_version']} | outputs: {summary['output_dir']}")
    print(f"Intake:   {i['raw']} raw -> {i['kept']} kept, {i['duplicates']} dupes, {i['quarantined']} quarantined")
    print(f"Identity: {idn['matched']} matched to CRM account, {idn['unresolved']} unresolved")
    print(f"Routing:  {rt['hot']} HOT, {rt['warm']} WARM, {rt['nurture']} NURTURE")
    print(f"Handoff:  {ho['ready']} READY_FOR_AE, {ho['send_back']} SEND_BACK_TO_SDR, {ho['requalify']} REQUALIFY")
    print(f"Followup: {fu['eligible']} eligible, {fu['blocked']} gated/blocked, {fu['drafts_ready']} drafts ready")
    print(
        f"Learning: {lr['status']} ({lr['proposed_changes']} proposed weight changes, "
        f"backtest_passed={lr['backtest_passed']}, sha256={lr['changeset_sha256'][:12]}...)"
    )


def main(argv: list[str] | None = None) -> int:
    root = default_repo_root()
    parser = argparse.ArgumentParser(prog="gtm-eng", description="GTM Engineering CLI")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="Run the full pipeline on sample or CRM data")
    p_run.add_argument("--data-dir", type=Path, default=root / "seeds")
    p_run.add_argument("--rules", type=Path, default=root / "config" / "rules.yaml")
    p_run.add_argument("--out", type=Path, default=Path("out"))
    p_run.add_argument("--provider", choices=["csv", "hubspot", "salesforce"], default="csv")
    p_run.add_argument("--now", default=None, help="ISO timestamp for deterministic runs")

    p_chk = sub.add_parser("check", help="Verify read-only connector configuration")
    p_chk.add_argument("--provider", choices=["csv", "hubspot", "salesforce"], default="csv")
    p_chk.add_argument("--data-dir", type=Path, default=root / "seeds")

    p_lrn = sub.add_parser("learn", help="Run weekly closed-deal learning proposal only")
    p_lrn.add_argument("--data-dir", type=Path, default=root / "seeds")
    p_lrn.add_argument("--rules", type=Path, default=root / "config" / "rules.yaml")
    p_lrn.add_argument("--out", type=Path, default=Path("out/learning"))
    p_lrn.add_argument("--now", default=None)

    p_app = sub.add_parser("approve", help="Approve a SHA-256-pinned rule proposal as a named human")
    p_app.add_argument("--proposal-dir", type=Path, default=Path("out/learning"))
    p_app.add_argument("--sha256", required=True)
    p_app.add_argument("--approver", required=True)
    p_app.add_argument("--approvers-config", type=Path, default=root / "config" / "approvers.example.json")
    p_app.add_argument("--now", default=None)

    args = parser.parse_args(argv)

    if args.cmd == "check":
        h = _get_connector(args.provider, args.data_dir).check()
        print(f"{h.provider} [{h.mode}] ok={h.ok}: {h.detail}")
        return 0 if h.ok else 1

    if args.cmd == "run":
        summary = run_pipeline(args.data_dir, args.rules, args.out, _parse_now(args.now), args.provider)
        _print_summary(summary)
        return 0

    if args.cmd == "learn":
        rules = load_yaml(args.rules)
        deals = CSVConnector(args.data_dir).list_closed_deals()
        prop = propose_rule_changes(deals, rules, _parse_now(args.now))
        files = write_proposal_artifacts(prop, args.out)
        print(f"Learning status: {prop['status']} | changes: {len(prop['changes'])} | backtest_passed: {prop['backtest'].get('passed')}")
        print(f"Changeset SHA-256: {files['changeset_sha256']}")
        print(f"Candidate rules:   {files['candidate_rules_path']}")
        return 0

    if args.cmd == "approve":
        cfg = load_json(args.approvers_config)
        try:
            rec = approve_proposal(args.proposal_dir, args.sha256, args.approver, cfg, _parse_now(args.now))
        except ApprovalError as exc:
            print(f"Approval rejected: {exc}")
            return 1
        print(f"Approved {rec['candidate_version']} by {rec['approver_name']} (sha256={rec['changeset_sha256'][:12]}...)")
        return 0

    return 1
