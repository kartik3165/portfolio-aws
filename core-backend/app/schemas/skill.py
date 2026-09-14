
from pydantic import BaseModel


class SkillsResponse(BaseModel):
    skills: list[str]

class SkillAdd(BaseModel):
    skill: str

class SkillRemove(BaseModel):
    skill: str