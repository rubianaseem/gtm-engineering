# Source repositories

Selected logic and test patterns were ported and refactored into a clean git history from these eight public repositories on 30 Dec 2026:

| Source repository | Commit | Reused into |
|---|---|---|
| `signal-to-action-router` | `0f20af6` | `identity/`, `scoring/`, `routing/`, `learning/` |
| `inbound-lead-router-n8n-to-python` | `5f4e5de` | `intake/`, `routing/` |
| `gtm-lead-scoring-engine` | `afa8cf6` | `scoring/` |
| `lead-qualification-agent` | `a6f86c5` | `connectors/hubspot.py`, `connectors/salesforce.py` |
| `account-signal-scoring-agent` | `048a6cb` | `scoring/` (recency decay), `learning/` (lift idea) |
| `sdr-ae-handoff-brief-agent` | `c111b6e` | `handoff/` |
| `sales-engagement-enrolment-gong-agent` | `0ba32b0` | `followup/gates.py` |
| `abm-personalisation-agent` | `4e113b0` | `followup/evidence.py`, `followup/drafting.py` |
