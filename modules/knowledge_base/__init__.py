"""Evidence and provision registry for later compliance retrieval.

The registry copies traceable fields from the manifest, parsed provisions,
compendium comparisons, and amendment reconciliation. It does not verify that
any provision is legally in force.
"""

__all__ = ["RegistryIndex", "build_registry", "load_index"]


def __getattr__(name):
    if name == "build_registry":
        from .provision_registry import build_registry

        globals()[name] = build_registry
        return build_registry
    if name in {"RegistryIndex", "load_index"}:
        from .retrieval import RegistryIndex, load_index

        globals()["RegistryIndex"] = RegistryIndex
        globals()["load_index"] = load_index
        return globals()[name]
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
