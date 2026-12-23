from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import and_, delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from app.api.v1.deps import get_current_user
from app.core.goals import goal_dicts, list_goals
from app.db.session import get_db
from app.models.goal import Goal, GoalEntry
from app.models.user import User
from app.schemas.goal import Goal as GoalSchema, GoalEntryIn, GoalIn

router = APIRouter()


async def _get_owned(db: AsyncSession, id: int, user: User) -> Goal:
    # Locked so two withdrawals at once can't both pass the balance check
    result = await db.execute(select(Goal).where(and_(Goal.id == id, Goal.user_id == user.id)).with_for_update())
    goal = result.scalar_one_or_none()
    if not goal:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Goal not found")
    return goal


@router.get("/", response_model=List[GoalSchema])
async def get_goals(current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    return await list_goals(db, current_user.id)


@router.post("/", response_model=GoalSchema)
async def create_goal(
    goal_in: GoalIn, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    goal = Goal(user_id=current_user.id, **goal_in.model_dump())
    db.add(goal)
    await db.flush()
    return (await goal_dicts(db, [goal]))[0]


@router.put("/{id}", response_model=GoalSchema)
async def update_goal(
    id: int, goal_in: GoalIn, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    goal = await _get_owned(db, id, current_user)
    for field, value in goal_in.model_dump().items():
        setattr(goal, field, value)
    await db.flush()
    return (await goal_dicts(db, [goal]))[0]


@router.post("/{id}/entries", response_model=GoalSchema)
async def add_entry(
    id: int, entry_in: GoalEntryIn, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    goal = await _get_owned(db, id, current_user)
    saved = (await goal_dicts(db, [goal]))[0]["saved"]
    if round(saved + entry_in.amount, 2) < 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="That's more than you've saved for this goal")
    db.add(GoalEntry(goal_id=goal.id, **entry_in.model_dump()))
    await db.flush()
    return (await goal_dicts(db, [goal]))[0]


@router.delete("/{id}/entries/{entry_id}", response_model=GoalSchema)
async def delete_entry(
    id: int, entry_id: int, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db),
):
    """Undo an entry made by mistake."""
    goal = await _get_owned(db, id, current_user)
    entry = await db.get(GoalEntry, entry_id)
    if entry is None or entry.goal_id != goal.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Entry not found")
    saved = (await goal_dicts(db, [goal]))[0]["saved"]
    if round(saved - entry.amount, 2) < 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="Some of this money was taken out later. Remove that entry first")
    await db.delete(entry)
    await db.flush()
    return (await goal_dicts(db, [goal]))[0]


@router.delete("/{id}")
async def delete_goal(id: int, current_user: User = Depends(get_current_user), db: AsyncSession = Depends(get_db)):
    goal = await _get_owned(db, id, current_user)
    await db.execute(delete(GoalEntry).where(GoalEntry.goal_id == goal.id))
    await db.delete(goal)
    return {"detail": "Goal deleted successfully"}
