"""
Modèles SQLAlchemy — Canary Socle.
"""
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, Index, String

# models_core.Base est le même declarative registry que hub_socle.database.Base
# (pattern canari, prescrit vs database.Base du pilote).
from hub_socle.models_core import Base

# Toutes les colonnes datetime utilisent TIMESTAMPTZ (timezone=True) pour
# rester cohérentes avec PostgreSQL (migrations) et datetime.now(timezone.utc).
_TZ_DT = DateTime(timezone=True)


class Item(Base):
    """Item métier minimal — CRUD cloisonné par owner.

    NB : table "app_items" (PAS "items") — le socle embarque déjà un modèle
    démo Item/table "items" dans son registry (hub_socle.models_core)."""
    __tablename__ = "app_items"
    __table_args__ = (
        Index("idx_app_items_owner", "owner"),
    )

    id = Column(String(36), primary_key=True, index=True)
    name = Column(String(255), nullable=False)
    owner = Column(String(100), nullable=False, index=True)
    created_at = Column(_TZ_DT, default=lambda: datetime.now(timezone.utc))

    def __repr__(self):
        return f"<Item(id='{self.id}', name='{self.name}', owner='{self.owner}')>"
