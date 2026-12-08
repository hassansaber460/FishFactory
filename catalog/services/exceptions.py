from django.core.exceptions import ValidationError


class CatalogError(Exception):
    """Base exception for Catalog domain errors."""


class CatalogValidationError(CatalogError):
    """Raised when a Catalog business rule or constraint is violated."""

    def __init__(self, message, field=None):
        super().__init__(message)
        self.message = message
        self.field = field

    def to_validation_error(self):
        if self.field:
            return ValidationError({self.field: self.message})
        return ValidationError(self.message)


class CatalogProtectedError(CatalogError):
    """Raised when attempting to delete a referenced Catalog record."""
