class LedgerError(Exception):
    """A business rejection. Its response is stored against the idempotency key."""

    def __init__(self, status: int, code: str):
        super().__init__(code)
        self.status = status
        self.code = code
