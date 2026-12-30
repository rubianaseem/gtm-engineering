"""Deterministic lead/signal to CRM account resolution and parent-account lookup."""

from .resolver import AccountResolver, norm_host, registrable_domain

__all__ = ["AccountResolver", "norm_host", "registrable_domain"]
