from typing import Any


class NotFoundError(Exception):
    """Raised by the data layer; the API maps it to 404."""

    def __init__(self, entity: str, entity_id: Any):
        self.entity, self.entity_id = entity, entity_id
        super().__init__(f"{entity} {entity_id} not found")


class AppError(Exception):
    """An error with an explicit HTTP status and machine-readable code, e.g. 401 'unauthenticated'."""

    def __init__(self, status: int, code: str, message: str, details: Any = None):
        super().__init__(message)
        self.status, self.code, self.message, self.details = status, code, message, details
