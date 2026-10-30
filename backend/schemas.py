"""
Schémas Pydantic — Canary Socle.
"""
from datetime import datetime

from pydantic import BaseModel, Field


class ItemCreate(BaseModel):
    """Création d'un item."""
    name: str = Field(..., min_length=1, description="Nom de l'item")


class ItemResponse(BaseModel):
    """Réponse avec un item."""
    id: str
    name: str
    owner: str
    created_at: datetime

    class Config:
        from_attributes = True


class MessageResponse(BaseModel):
    """Réponse simple avec message."""
    message: str
