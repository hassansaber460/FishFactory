class PartiesError(Exception):
    """Base exception for Parties domain errors."""


class PartiesValidationError(PartiesError):
    """Raised when a Parties business rule or constraint is violated."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class PartiesProtectedError(PartiesError):
    """Raised when attempting to delete a referenced Parties record."""
