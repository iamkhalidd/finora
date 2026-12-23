from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.models.goal import Goal, GoalEntry

RECENT = 10  # entries sent with each goal


async def goal_dicts(db: AsyncSession, goals: list[Goal]) -> list[dict]:
    entries: dict[int, list[GoalEntry]] = {g.id: [] for g in goals}
    if goals:
        rows = await db.execute(
            select(GoalEntry).where(GoalEntry.goal_id.in_(entries))
            .order_by(GoalEntry.date.desc(), GoalEntry.id.desc())
        )
        for entry in rows.scalars():
            entries[entry.goal_id].append(entry)
    return [{
        "id": g.id, "name": g.name, "target": g.target, "deadline": g.deadline,
        "saved": round(sum(e.amount for e in entries[g.id]), 2),
        "entries": entries[g.id][:RECENT],
    } for g in goals]


async def list_goals(db: AsyncSession, user_id: int) -> list[dict]:
    goals = (await db.execute(select(Goal).where(Goal.user_id == user_id).order_by(Goal.id))).scalars().all()
    return await goal_dicts(db, list(goals))
