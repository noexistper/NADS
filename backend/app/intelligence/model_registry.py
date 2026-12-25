
from typing import Optional

from app.schemas.model import ModelRecord


class ModelRegistry:
    """
    Central registry for all models discovered or connected by NADS.
    """

    def __init__(self):
        self._models: dict[str, ModelRecord] = {}

    def register(self, model: ModelRecord) -> ModelRecord:
        previous = self.get(model.model_id)
        if previous and previous.provider.casefold() != model.provider.casefold():
            raise ValueError("That deployment ID belongs to a different provider.")
        self._models[model.model_id] = model
        return model

    def register_many(
        self,
        models: list[ModelRecord]
    ) -> list[ModelRecord]:
        seen = set()
        for model in models:
            previous = self.get(model.model_id)
            if model.model_id in seen or (previous and previous.provider.casefold() != model.provider.casefold()):
                raise ValueError("Conflicting deployment identities.")
            seen.add(model.model_id)
        return [self.register(model) for model in models]

    def get(self, model_id: str) -> Optional[ModelRecord]:
        return self._models.get(model_id)

    def list_all(self) -> list[ModelRecord]:
        return list(self._models.values())

    def list_by_provider(
        self,
        provider: str
    ) -> list[ModelRecord]:
        return [
            model
            for model in self._models.values()
            if model.provider.lower() == provider.lower()
        ]

    def remove(self, model_id: str) -> bool:
        return self._models.pop(model_id, None) is not None

    def count(self) -> int:
        return len(self._models)


# Initial in-memory registry instance
model_registry = ModelRegistry()
