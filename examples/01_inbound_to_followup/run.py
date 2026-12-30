"""Scenario 1: run inbound leads through intake, identity, scoring, routing, and follow-up."""

from datetime import UTC, datetime
from pathlib import Path

from gtm_engineering.cli import run_pipeline

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "out" / "example_01"

summary = run_pipeline(
    data_dir=ROOT / "seeds",
    rules_path=ROOT / "config" / "rules.yaml",
    out_dir=OUT,
    now=datetime(2026, 12, 30, 12, 0, tzinfo=UTC),
)
print("Scenario 01 complete.")
print(f"Kept leads: {summary['intake']['kept']}, Quarantined: {summary['intake']['quarantined']}")
print(f"HOT routed: {summary['routing']['hot']}, Follow-up drafts ready: {summary['followup']['drafts_ready']}")
print(f"Artifacts written to: {OUT}")
