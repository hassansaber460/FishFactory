class AccountsError(Exception):
    """Base exception for Accounts domain errors."""


class AccountsValidationError(AccountsError):
    """Raised when an Accounts business rule or constraint is violated."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field
