"""Weekly outcome feedback, time-split backtesting, and human-approved rule proposals."""

from .feedback import (
    ApprovalError,
    approve_proposal,
    backtest_rules,
    propose_rule_changes,
    write_proposal_artifacts,
)

__all__ = [
    "ApprovalError",
    "approve_proposal",
    "backtest_rules",
    "propose_rule_changes",
    "write_proposal_artifacts",
]
