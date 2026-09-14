
from pydantic import BaseModel


class Experience(BaseModel):
    id: str
    role: str
    company: str
    period: str
    location: str
    description: list[str]

class ExperienceCreate(BaseModel):
    role: str
    company: str
    period: str
    location: str
    description: list[str]

class ExperienceUpdate(BaseModel):
    role: str | None = None
    company: str | None = None
    period: str | None = None
    location: str | None = None
    description: list[str] | None = None

class ExperienceResponse(BaseModel):
    experience: list[Experience]

class ResearchPaper(BaseModel):
    id: str
    title: str
    publication: str
    description: str
    tags: list[str]
    link: str

class ResearchPaperCreate(BaseModel):
    title: str
    publication: str
    description: str
    tags: list[str]
    link: str

class ResearchPaperUpdate(BaseModel):
    title: str | None = None
    publication: str | None = None
    description: str | None = None
    tags: list[str] | None = None
    link: str | None = None

class ResearchPaperResponse(BaseModel):
    research_papers: list[ResearchPaper]

class Achievement(BaseModel):
    id: str
    title: str
    description: str

class AchievementCreate(BaseModel):
    title: str
    description: str

class AchievementUpdate(BaseModel):
    title: str | None = None
    description: str | None = None


class AchievementResponse(BaseModel):
    achievements: list[Achievement]


class Bio(BaseModel):
    summary: str
    highlights: list[str]
    about_intro: str
    story: str
    hero_image: str | None = None  # Hero/landing page image URL
    about_image: str | None = None  # About page image URL


class BioUpdate(BaseModel):
    summary: str
    highlights: list[str]
    about_intro: str
    story: str
    hero_image: str | None = None  # Hero/landing page image URL
    about_image: str | None = None  # About page image URL
