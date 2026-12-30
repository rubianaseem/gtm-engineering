# Modules

Each module under `src/gtm_engineering/` handles one recurring GTM engineering responsibility.

| Module | Job | Inputs | Outputs | Limits |
|---|---|---|---|---|
| `intake/` | Normalise form fields, resolve country aliases, quarantine junk submissions, dedupe in batch while keeping restrictive consent flags | Raw lead rows, `rules.yaml` | Clean leads, duplicate log, `quarantined.json` | Does not query third-party email verification APIs |
| `identity/` | Match leads and signals to CRM accounts by CRM ID, exact domain, alias, or registrable subdomain; attach parent account | Clean leads, CRM accounts | Match result and method (`crm_id`, `domain`, `alias`, `subdomain`, or `unresolved`) | Never fuzzy-matches on company name; ambiguous rows stay unresolved |
| `scoring/` | Separate source, ICP fit, engagement, and recency-weighted intent signals with half-life decay | Lead, matched account, account signals, `rules.yaml` | Component scores, tier (`HOT`, `WARM`, `NURTURE`), `score_snapshots.csv` | Personal email domains always score 0 on ICP fit |
| `routing/` | Assign leads while preserving contact, account, and parent-account owners; fall back through region/segment round robin | Scored leads, reps, `rules.yaml` | `assignments.csv` with plain-English `route_reason` | Does not update CRM owner fields directly |
| `handoff/` | Extract facts from messy SDR notes, score a 7-item checklist (100 pts), write AE briefs or SDR send-back questions | Booked meetings, `rules.yaml` | `handoffs.json` (`READY_FOR_AE`, `SEND_BACK_TO_SDR`, `REQUALIFY`) | Optional Anthropic rewrite of the opener when `ANTHROPIC_API_KEY` is set |
| `followup/` | Gate enrolment (opt-out, bounce, customer, defer, open deal), build screened evidence packs, draft and validate outreach | Leads, accounts, signals, `rules.yaml` | `enrolment_decisions.json`, `followup_drafts.json` | Never sends email; drafts require human review |
| `learning/` | Compare signals on closed-won vs closed-lost deals, backtest candidate weights on later holdout deals, pin diff by SHA-256 | Closed deals, `rules.yaml` | `ruleset_change.json`, `rules.candidate.yaml`, `approvals.jsonl` | Never auto-applies changes to `config/rules.yaml` |
