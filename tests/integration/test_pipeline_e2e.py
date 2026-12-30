"""End-to-end integration tests for the CLI and full pipeline on bundled seeds."""

import json
from pathlib import Path

from gtm_engineering.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_cli_full_run_and_approval_flow(tmp_path, capsys):
    out_dir = tmp_path / "run_out"
    rc = main(["run", "--data-dir", str(ROOT / "seeds"), "--rules", str(ROOT / "config" / "rules.yaml"), "--out", str(out_dir)])
    assert rc == 0
    captured = capsys.readouterr().out
    assert "PROPOSAL_READY" in captured

    summary = json.loads((out_dir / "summary.json").read_text(encoding="utf-8"))
    assert summary["intake"]["kept"] == 8
    assert summary["intake"]["duplicates"] == 1
    assert summary["intake"]["quarantined"] == 1
    assert summary["followup"]["drafts_ready"] == 3
    assert summary["learning"]["backtest_passed"] is True

    # Approve the generated proposal via CLI
    sha = summary["learning"]["changeset_sha256"]
    rc_app = main(
        [
            "approve",
            "--proposal-dir",
            str(out_dir / "learning"),
            "--sha256",
            sha,
            "--approver",
            "gtm-eng",
            "--approvers-config",
            str(ROOT / "config" / "approvers.example.json"),
        ]
    )
    assert rc_app == 0
    assert (out_dir / "learning" / "approvals.jsonl").exists()
