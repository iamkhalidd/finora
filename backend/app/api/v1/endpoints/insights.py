from datetime import date, datetime
from typing import Optional
from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.v1.deps import get_current_user
from app.core.dates import month_range
from app.core.insights import month_insights
from app.db.session import get_db
from app.models.user import User

router = APIRouter()


@router.get("/")
async def get_insights(
    month: Optional[str] = Query(None, description="YYYY-MM; defaults to today's month"),
    today: Optional[date] = Query(
        None, ge=date(2000, 1, 1), le=date(2100, 1, 1), description="The user's local date"),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    today = today or datetime.utcnow().date()
    _, start, _ = month_range(month or today.strftime("%Y-%m"))
    return await month_insights(db, current_user.id, start.date(), today)
