"""Shared base classes and aliases for the schemas package."""

from datetime import date

from pydantic import BaseModel, ConfigDict

class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


Day = date  # alias: a field called `date` must not shadow its own type annotation
