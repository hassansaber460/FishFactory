class ReceivingError(Exception):
    """Base exception for Receiving domain errors."""


class ReceivingValidationError(ReceivingError):
    """Raised when a Receiving business rule or constraint is violated."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class ReceivingProtectedError(ReceivingError):
    """Raised when attempting to delete a referenced Receiving record."""
