"""
Routes CRUD /api/items — Canary Socle.

Pattern socle 2.22.5 (cf. docs/REFERENCE-APP-FINE.md) :
- require_role("user") sur chaque handler ;
- filtrage owner systématique (_get_owned_item couvre détail ET delete —
  pas de fuite inter-users par id) ;
- await db.commit() en DERNIÈRE instruction de chaque handler d'écriture :
  le teardown de get_db (FastAPI >= 0.106) s'exécute APRÈS l'envoi de la
  réponse — son commit est trop tard pour un client qui enchaîne
  écriture -> lecture (le teardown reste en filet).
"""
import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from hub_socle.auth import TokenPayload, require_role
from hub_socle.config import get_settings
from hub_socle.database import get_db
from models import Item
from schemas import ItemCreate, ItemResponse, MessageResponse

settings = get_settings()

router = APIRouter(prefix="/api/items", tags=["Items"])


async def _get_owned_item(db: AsyncSession, item_id: str, user: TokenPayload) -> Item:
    """Item du demandeur uniquement — 404 propre si absent, 403 si autrui."""
    item = await db.get(Item, item_id)
    if not item:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Item introuvable",
        )
    if item.owner != user.sub:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Action réservée au propriétaire",
        )
    return item


@router.post("", response_model=ItemResponse, status_code=status.HTTP_201_CREATED)
async def create_item(
    payload: ItemCreate,
    user: TokenPayload = Depends(require_role("user")),
    db: AsyncSession = Depends(get_db),
):
    """Crée un item (201). Garde métier ITEMS_MAX_NAME_LENGTH -> 422."""
    if len(payload.name) > settings.ITEMS_MAX_NAME_LENGTH:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=(
                f"Nom trop long : {len(payload.name)} caractères "
                f"(maximum {settings.ITEMS_MAX_NAME_LENGTH})"
            ),
        )
    item = Item(id=str(uuid.uuid4()), name=payload.name, owner=user.sub)
    db.add(item)
    await db.flush()
    await db.refresh(item)
    # Commit explicite : dernière instruction du handler d'écriture
    await db.commit()
    return ItemResponse.model_validate(item)


@router.get("", response_model=list[ItemResponse])
async def list_items(
    user: TokenPayload = Depends(require_role("user")),
    db: AsyncSession = Depends(get_db),
):
    """Liste les items de l'utilisateur courant (cloisonnement owner)."""
    result = await db.execute(
        select(Item).where(Item.owner == user.sub).order_by(Item.created_at.desc())
    )
    return [ItemResponse.model_validate(row) for row in result.scalars().all()]


@router.get("/{item_id}", response_model=ItemResponse)
async def get_item(
    item_id: str,
    user: TokenPayload = Depends(require_role("user")),
    db: AsyncSession = Depends(get_db),
):
    """Récupère un item du demandeur."""
    item = await _get_owned_item(db, item_id, user)
    return ItemResponse.model_validate(item)


@router.delete("/{item_id}", response_model=MessageResponse)
async def delete_item(
    item_id: str,
    user: TokenPayload = Depends(require_role("user")),
    db: AsyncSession = Depends(get_db),
):
    """Supprime un item du demandeur (200)."""
    item = await _get_owned_item(db, item_id, user)
    await db.delete(item)
    # Commit explicite : dernière instruction du handler d'écriture
    await db.commit()
    return MessageResponse(message="Item supprimé")
