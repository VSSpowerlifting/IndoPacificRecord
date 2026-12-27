"""The Vietnam Daily bridge's run-stopping error, in a module that imports nothing.

``core.vietnam_corpus_bridge`` re-exports this class, so ``bridge.BridgeError``
is the same object. ``processing.vpcp_policy`` imports it from here: the
private collector imports that module, and importing the bridge for one class
pulled the shared Analyzer, screening and every desk's processing into the
collector's import closure (see ``scripts/vietnam_collector_closure.py``).
Keep this module free of imports.
"""


class BridgeError(RuntimeError):
    """The run cannot continue (bad ledger path, unauthenticated source)."""
