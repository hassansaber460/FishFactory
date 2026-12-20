class InventoryError(Exception):
    """Base exception for Inventory domain errors."""


class InventoryValidationError(InventoryError):
    """Raised when an Inventory business rule or constraint is violated."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field


class InventoryConflictError(InventoryError):
    """Raised on concurrent modification or state conflict."""
