"""Temporary memory expiration, recency decay scoring, and retention cleanup."""

import math
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.constants import MemoryCategory
from app.models.memory import Memory
from app.utils.datetime_utils import utc_now

_DEFAULT_HALF_LIFE_DAYS = 14.0


def compute_expires_at(
    *,
    category: MemoryCategory,
    explicit_expires_at: datetime | None,
    ttl_seconds: int | None,
    default_temporary_ttl_seconds: int,
) -> datetime | None:
    """Resolve UTC expiration timestamp for temporary or explicit-TTL memories."""
    now = utc_now()
    if explicit_expires_at is not None:
        return explicit_expires_at
    if ttl_seconds is not None:
        return now + timedelta(seconds=int(ttl_seconds))
    if category == MemoryCategory.TEMPORARY_CONTEXT:
        return now + timedelta(seconds=max(60, int(default_temporary_ttl_seconds)))
    return None


def compute_recency_weight(
    updated_at: datetime,
    *,
    now: datetime | None = None,
    half_life_days: float = _DEFAULT_HALF_LIFE_DAYS,
) -> float:
    """Return smooth exponential decay weight in (0.0, 1.0] based on memory age."""
    ref = now or utc_now()
    age_seconds = max(0.0, (ref - updated_at).total_seconds())
    age_days = age_seconds / 86_400.0
    if half_life_days <= 0:
        return 1.0
    weight = math.exp(-math.log(2.0) * (age_days / half_life_days))
    return round(max(0.05, min(1.0, weight)), 4)


def purge_expired_memories(db: Session, *, now: datetime | None = None) -> int:
    """Delete expired memories cleanly so they can never be retrieved again."""
    cutoff = now or utc_now()
    expired_ids = list(
        db.scalars(
            select(Memory.id).where(
                Memory.expires_at.is_not(None),
                Memory.expires_at <= cutoff,
            )
        ).all()
    )
    if not expired_ids:
        return 0
    result = db.execute(delete(Memory).where(Memory.id.in_(expired_ids)))
    db.commit()
    return int(result.rowcount or len(expired_ids))


def purge_stale_unapproved_memories(
    db: Session,
    *,
    retention_days: int,
    now: datetime | None = None,
) -> int:
    """Remove unapproved extracted memories older than the retention window."""
    cutoff = (now or utc_now()) - timedelta(days=max(1, int(retention_days)))
    stale_ids = list(
        db.scalars(
            select(Memory.id).where(
                Memory.is_user_approved.is_(False),
                Memory.is_important.is_(False),
                Memory.updated_at < cutoff,
            )
        ).all()
    )
    if not stale_ids:
        return 0
    result = db.execute(delete(Memory).where(Memory.id.in_(stale_ids)))
    db.commit()
    return int(result.rowcount or len(stale_ids))
