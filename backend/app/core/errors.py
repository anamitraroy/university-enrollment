from typing import Any


class NotFoundError(Exception):
    """Raised by the data layer; the API maps it to 404."""

    def __init__(self, entity: str, entity_id: Any):
        self.entity, self.entity_id = entity, entity_id
        super().__init__(f"{entity} {entity_id} not found")
