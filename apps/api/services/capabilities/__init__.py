"""Model/hardware-agnostic capability discovery and policy (L1b)."""

from __future__ import annotations

from apps.api.services.capabilities.adapters import resolve_adapter
from apps.api.services.capabilities.discover import discover_fastagg, fingerprint_resources
from apps.api.services.capabilities.policy import PolicyDecision, choose_policy
from apps.api.services.capabilities.probe import probe_embedding, probe_llm, run_probes
from apps.api.services.capabilities.runtime import (
    get_capabilities_snapshot,
    refresh_capabilities,
    start_capabilities_watcher,
)

__all__ = [
    "PolicyDecision",
    "choose_policy",
    "discover_fastagg",
    "fingerprint_resources",
    "get_capabilities_snapshot",
    "probe_embedding",
    "probe_llm",
    "refresh_capabilities",
    "resolve_adapter",
    "run_probes",
    "start_capabilities_watcher",
]
