class EPCISPayloadConflictError(ValueError):
    """Raised when the same partner event identity has different content."""