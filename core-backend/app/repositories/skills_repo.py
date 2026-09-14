import json
from datetime import datetime

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Skill


class SkillsRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get_skills(self):
        stmt = select(Skill).where(Skill.id == 1)
        result = await self.session.execute(stmt)
        skill = result.scalar_one_or_none()
        
        if skill and skill.data:
            return {"skills": json.loads(skill.data)}
        return {"skills": []}

    async def add_skill(self, skill: str, email: str):
        current = await self.get_skills()
        skills = current.get("skills", [])
        if skill not in skills:
            skills.append(skill)
        
        now = datetime.now().isoformat()
        # Try to update first
        stmt = update(Skill).where(Skill.id == 1).values(
            data=json.dumps(skills),
            updated_by=email,
            updated_at=now,
        )
        result = await self.session.execute(stmt)
        
        if result.rowcount == 0:
            # Insert if not exists
            stmt = insert(Skill).values(
                id=1,
                data=json.dumps(skills),
                updated_by=email,
                updated_at=now,
            )
            await self.session.execute(stmt)
        
        await self.session.flush()
        
        return {"skills": skills}

    async def remove_skill(self, skill: str, email: str):
        current = await self.get_skills()
        skills = current.get("skills", [])
        updated = [s for s in skills if s != skill]
        
        now = datetime.now().isoformat()
        stmt = update(Skill).where(Skill.id == 1).values(
            data=json.dumps(updated),
            updated_by=email,
            updated_at=now,
        )
        result = await self.session.execute(stmt)
        
        if result.rowcount == 0:
            # Insert if not exists (shouldn't happen, but safe)
            stmt = insert(Skill).values(
                id=1,
                data=json.dumps(updated),
                updated_by=email,
                updated_at=now,
            )
            await self.session.execute(stmt)
        
        await self.session.flush()
        
        return {"skills": updated}