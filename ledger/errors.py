class LedgerError(Exception):
    """Raised when an accounting rule is violated (unbalanced, closed period, immutable...)."""
