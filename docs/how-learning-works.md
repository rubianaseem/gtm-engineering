# How weekly learning works

"Learning" in this repository means comparing recorded lead and account signals against closed-won and closed-lost deals and proposing a reviewed weight change. Rules never change automatically.

## Steps

1. **Minimum sample gate.** Closed deals are sorted chronologically by `closed_at`. If won or lost counts are below `learning.min_won_deals` or `learning.min_lost_deals`, the job returns `INSUFFICIENT_DATA` and proposes nothing.
2. **Chronological holdout split.** Earlier deals form the training set (default 70%). Later deals form the holdout set (default 30%) and are never used to fit weights.
3. **Per-signal lift.** For each signal in `scoring.signal_weights` with at least `min_signal_observations` deals with and without the signal, the job compares win rate with the signal minus win rate without it.
4. **Bounded proposal.** Signals with lift >= +0.15 or <= -0.15 receive a step capped at `max_weight_step` and clamped to `[min_weight, max_weight]`.
5. **Holdout backtest.** Current and candidate weights are evaluated on the holdout deals for mean won-vs-lost score separation and win rate among deals above `backtest_signal_threshold`. The gate passes only if candidate weights do not regress on either metric and improve at least one.
6. **Human approval.** `write_proposal_artifacts` writes `rules.candidate.yaml` and `ruleset_change.json` with SHA-256 hashes. Running `gtm-eng approve` verifies the exact 64-character SHA-256, rejects automated identities (bots, agents, service accounts), checks that the gate passed, and appends a signed record to `approvals.jsonl`. Applying the diff to `config/rules.yaml` remains an explicit PR or manual copy in your own private deployment.
