class SalesError(Exception):
    """Base exception for Sales domain errors."""


class SalesValidationError(SalesError):
    """Raised when a Sales business rule or constraint is violated."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class SalesProtectedError(SalesError):
    """Raised when attempting to delete a referenced or locked Sales record."""
