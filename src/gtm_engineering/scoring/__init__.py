"""Config-driven fit, engagement, and recency-weighted intent scoring with snapshots."""

from .engine import decay_multiplier, score_lead

__all__ = ["decay_multiplier", "score_lead"]
