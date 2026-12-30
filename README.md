# gtm-engineering

Inbound lead intake, deterministic account matching, recency-weighted scoring, territory and parent-account routing, SDR-to-AE handoff briefs, gated follow-up drafting, and weekly closed-deal rule proposals in one Python package. Runs locally on Python 3.11+ using the standard library and bundled synthetic data; no API key or CRM account is required.

Built for GTM engineers and RevOps teams at Series A to C B2B companies running HubSpot or Salesforce.

## What this repository is and is not

What it is:
- A local, deterministic GTM pipeline that reads leads, accounts, signals, meetings, and closed deals and writes reviewable CSV and JSON artifacts.
- A read-only HubSpot and Salesforce connector layer with contract tests on recorded fixtures.
- A weekly feedback loop that backtests proposed scoring weight changes on chronological holdout deals and requires named-human SHA-256 approval.

What it is not:
- It does not write to your CRM or send emails. Every output is a review file.
- It does not auto-apply rule changes.
- It does not use fuzzy company-name matching; ambiguous domains go to review.

## Why these jobs are combined

Teams repeatedly hit the same failures across intake, scoring, handoffs, and automation:

- Lead scores lose trust: "Sales and marketing end up not trusting the system and just ignoring it." ([r/hubspot](https://www.reddit.com/r/hubspot/comments/1niip53/lead_scoring_is_broken_in_most_companies_heres))
- SDR-to-AE context drops: "so i spend the first chunk of the meeting rebuilding context instead of pushing discovery." ([r/b2b_sales](https://www.reddit.com/r/b2b_sales/comments/1smuqgg/ae_rant_i_do_not_need_more_meetings_i_need_better/))
- Undocumented flows break quietly: "No documentation, no naming conventions, half of them failing silently." ([r/n8n](https://www.reddit.com/r/n8n/comments/1tgrlhg/we_have_50_n8n_flows_undocumented_constantly/))

## Pipeline

```mermaid
flowchart LR
  A[Intake: clean, spam, dedupe] --> B[Identity: CRM ID, domain, parent]
  B --> C[Scoring: fit + decayed intent]
  C --> D[Routing: owner, territory, RR]
  C --> E[Follow-up: gates + cited draft]
  M[Booked meetings] --> F[Handoff: 7-item checklist + AE brief]
  W[Closed deals] --> G[Learning: holdout backtest + human approval]
```

## Quick start

1. Clone the repository and create a virtual environment:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

2. Run the full pipeline on the bundled synthetic data (no API key needed):

```bash
gtm-eng run --out out/demo
```

3. Inspect the outputs in `out/demo/` (`assignments.csv`, `score_snapshots.csv`, `handoffs.json`, `followup_drafts.json`, `learning/ruleset_change.json`).

4. Run the test suites:

```bash
pytest tests/unit -q
pytest tests/integration -q
```

Optional: set `ANTHROPIC_API_KEY` and install `pip install -e ".[llm]"` to rewrite AE handoff openers and follow-up claim sentences with Claude while keeping all validation gates active.

## Example output

Actual output from `gtm-eng run --out /tmp/gtm_demo_out` on `seeds/`:

```text
gtm-engineering v0.1.0 | outputs: /tmp/gtm_demo_out
Intake:   10 raw -> 8 kept, 1 dupes, 1 quarantined
Identity: 7 matched to CRM account, 1 unresolved
Routing:  5 HOT, 2 WARM, 1 NURTURE
Handoff:  1 READY_FOR_AE, 1 SEND_BACK_TO_SDR, 1 REQUALIFY
Followup: 3 eligible, 5 gated/blocked, 3 drafts ready
Learning: PROPOSAL_READY (6 proposed weight changes, backtest_passed=True, sha256=1a82484a5bb8...)
```

## Repository layout

- `src/gtm_engineering/`: `connectors/`, `intake/`, `identity/`, `scoring/`, `routing/`, `handoff/`, `followup/`, `learning/`, and `cli.py`.
- `config/`: versioned `rules.yaml`, CRM field mapping example, and named-human approvers example.
- `seeds/`: synthetic leads, accounts, reps, signals, meetings, and closed deals.
- `examples/`: two runnable end-to-end scenarios.
- `tests/unit/` and `tests/integration/`: separated unit tests, e2e tests, and recorded connector contract fixtures.
- `docs/`: module reference (`docs/modules.md`), connector setup (`docs/connectors.md`), learning rules (`docs/how-learning-works.md`), and source provenance (`docs/SOURCES.md`).

## Limitations

- Bundled data in `seeds/` is synthetic.
- HubSpot and Salesforce connectors are read-only stubs verified against recorded fixtures; live pagination requires your own read-only credentials.
- Weekly learning requires enough closed-won and closed-lost deals to clear the minimum sample and holdout backtest gates.

## License

MIT. See `LICENSE`.
