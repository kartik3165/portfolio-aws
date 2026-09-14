import json
from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from uuid6 import uuid7

from app.db.models import Achievement, Bio, Experience, ResearchPaper


class ProfileRepo:
    def __init__(self, session: AsyncSession):
        self.session = session

    @staticmethod
    def _flatten(record: dict) -> dict:
        """Unwrap the JSON blob in 'data' into top-level keys."""
        result = {"id": record["id"]}
        data = record.get("data", {})
        if isinstance(data, str):
            data = json.loads(data)
        result.update(data)
        return result

    # Experience
    async def list_experience(self):
        stmt = select(Experience).order_by(Experience.created_at.desc())
        result = await self.session.execute(stmt)
        experiences = result.scalars().all()
        
        return [self._flatten({
            "id": e.id,
            "data": json.loads(e.data) if e.data else {},
        }) for e in experiences]

    async def create_experience(self, data: dict, email: str):
        exp_id = str(uuid7())
        now = datetime.now().isoformat()
        
        new_exp = Experience(
            id=exp_id,
            data=json.dumps(data),
            updated_by=email,
            updated_at=now,
            created_at=now,
        )
        
        self.session.add(new_exp)
        await self.session.flush()
        
        return self._flatten({
            "id": new_exp.id,
            "data": json.loads(new_exp.data),
        })

    async def update_experience(self, exp_id: str, updates: dict, email: str):
        now = datetime.now().isoformat()
        
        current = await self.get_experience(exp_id)
        if not current:
            return None
        
        merged = json.loads(json.dumps(current))
        for key, value in updates.items():
            if value is not None and key not in ("updated_by", "updated_at"):
                merged[key] = value
        
        stmt = update(Experience).where(Experience.id == exp_id).values(
            data=json.dumps(merged),
            updated_by=email,
            updated_at=now,
        )
        await self.session.execute(stmt)
        await self.session.flush()
        
        return self._flatten({"id": exp_id, "data": merged})

    async def get_experience(self, exp_id: str):
        stmt = select(Experience).where(Experience.id == exp_id)
        result = await self.session.execute(stmt)
        exp = result.scalar_one_or_none()
        
        if exp:
            return self._flatten({
                "id": exp.id,
                "data": json.loads(exp.data) if exp.data else {},
            })
        return None

    async def delete_experience(self, exp_id: str, email: str):
        stmt = delete(Experience).where(Experience.id == exp_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0

    # Research Papers
    async def list_papers(self):
        stmt = select(ResearchPaper).order_by(ResearchPaper.created_at.desc())
        result = await self.session.execute(stmt)
        papers = result.scalars().all()
        
        return [self._flatten({
            "id": p.id,
            "data": json.loads(p.data) if p.data else {},
        }) for p in papers]

    async def create_paper(self, data: dict, email: str):
        paper_id = str(uuid7())
        now = datetime.now().isoformat()
        
        new_paper = ResearchPaper(
            id=paper_id,
            data=json.dumps(data),
            updated_by=email,
            updated_at=now,
            created_at=now,
        )
        
        self.session.add(new_paper)
        await self.session.flush()
        
        return self._flatten({
            "id": new_paper.id,
            "data": json.loads(new_paper.data),
        })

    async def update_paper(self, paper_id: str, updates: dict, email: str):
        now = datetime.now().isoformat()
        
        current = await self.get_paper(paper_id)
        if not current:
            return None
        
        merged = json.loads(json.dumps(current))
        for key, value in updates.items():
            if value is not None and key not in ("updated_by", "updated_at"):
                merged[key] = value
        
        stmt = update(ResearchPaper).where(ResearchPaper.id == paper_id).values(
            data=json.dumps(merged),
            updated_by=email,
            updated_at=now,
        )
        await self.session.execute(stmt)
        await self.session.flush()
        
        return self._flatten({"id": paper_id, "data": merged})

    async def get_paper(self, paper_id: str):
        stmt = select(ResearchPaper).where(ResearchPaper.id == paper_id)
        result = await self.session.execute(stmt)
        paper = result.scalar_one_or_none()
        
        if paper:
            return self._flatten({
                "id": paper.id,
                "data": json.loads(paper.data) if paper.data else {},
            })
        return None

    async def delete_paper(self, paper_id: str, email: str):
        stmt = delete(ResearchPaper).where(ResearchPaper.id == paper_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0

    # Achievements
    async def list_achievements(self):
        stmt = select(Achievement).order_by(Achievement.created_at.desc())
        result = await self.session.execute(stmt)
        achievements = result.scalars().all()
        
        return [self._flatten({
            "id": a.id,
            "data": json.loads(a.data) if a.data else {},
        }) for a in achievements]

    async def create_achievement(self, data: dict, email: str):
        ach_id = str(uuid7())
        now = datetime.now().isoformat()
        
        new_ach = Achievement(
            id=ach_id,
            data=json.dumps(data),
            updated_by=email,
            updated_at=now,
            created_at=now,
        )
        
        self.session.add(new_ach)
        await self.session.flush()
        
        return self._flatten({
            "id": new_ach.id,
            "data": json.loads(new_ach.data),
        })

    async def update_achievement(self, ach_id: str, updates: dict, email: str):
        now = datetime.now().isoformat()
        
        current = await self.get_achievement(ach_id)
        if not current:
            return None
        
        merged = json.loads(json.dumps(current))
        for key, value in updates.items():
            if value is not None and key not in ("updated_by", "updated_at"):
                merged[key] = value
        
        stmt = update(Achievement).where(Achievement.id == ach_id).values(
            data=json.dumps(merged),
            updated_by=email,
            updated_at=now,
        )
        await self.session.execute(stmt)
        await self.session.flush()
        
        return self._flatten({"id": ach_id, "data": merged})

    async def get_achievement(self, ach_id: str):
        stmt = select(Achievement).where(Achievement.id == ach_id)
        result = await self.session.execute(stmt)
        ach = result.scalar_one_or_none()
        
        if ach:
            return self._flatten({
                "id": ach.id,
                "data": json.loads(ach.data) if ach.data else {},
            })
        return None

    async def delete_achievement(self, ach_id: str, email: str):
        stmt = delete(Achievement).where(Achievement.id == ach_id)
        result = await self.session.execute(stmt)
        return result.rowcount > 0

    # Bio
    async def get_bio(self):
        stmt = select(Bio).where(Bio.id == 1)
        result = await self.session.execute(stmt)
        bio = result.scalar_one_or_none()
        
        if bio and bio.data:
            data = json.loads(bio.data)
            return data
        return {}

    async def update_bio(self, data: dict, email: str):
        now = datetime.now().isoformat()
        
        stmt = update(Bio).where(Bio.id == 1).values(
            data=json.dumps(data),
            updated_by=email,
            updated_at=now,
        )
        result = await self.session.execute(stmt)
        
        if result.rowcount == 0:
            # Insert if not exists
            new_bio = Bio(
                id=1,
                data=json.dumps(data),
                updated_by=email,
                updated_at=now,
            )
            self.session.add(new_bio)
            await self.session.flush()
        
        return True