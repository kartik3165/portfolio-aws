
from pydantic import BaseModel


class TechItem(BaseModel):
    name: str
    purpose: str | None = None

class StatItem(BaseModel):
    label: str
    value: str

class ProjectSummary(BaseModel):
    id: str = "unknown"
    slug: str = ""
    name: str = "Untitled"
    shortDesc: str = ""
    coverImage: str = ""
    color: str = ""
    tech: list[TechItem] = []

class ProjectSummaryAdmin(ProjectSummary):
    is_draft: bool = False

class ProjectDetail(BaseModel):
    id: str = "unknown"
    slug: str = ""
    name: str = "Untitled"
    subtitle: str = ""
    shortDesc: str = ""
    fullDesc: str = ""
    stats: list[StatItem] = []
    problem: str = ""
    solution: str = ""
    outcome: str = ""
    architectureMermaid: str | None = None
    challenges: list[str] = []
    learnings: list[str] = []
    future: list[str] = []
    tech: list[TechItem] = []
    coverImage: str = ""
    color: str = ""
    github: str = ""
    live: str = ""
    document: str = ""
    features: list[str] = []
    screenshots: list[str] = []
    created_at: str | None = None
    updated_at: str | None = None

class ProjectDetailAdmin(ProjectDetail):
    is_draft: bool = False

class ProjectCreate(BaseModel):
    slug: str
    name: str
    subtitle: str
    shortDesc: str
    fullDesc: str
    stats: list[StatItem]
    problem: str
    solution: str
    outcome: str
    architectureMermaid: str | None = None
    challenges: list[str]
    learnings: list[str]
    future: list[str]
    tech: list[TechItem]
    coverImage: str
    color: str
    github: str
    live: str
    document: str
    features: list[str]
    screenshots: list[str]
    is_draft: bool = False

class ProjectUpdate(BaseModel):
    slug: str | None = None
    name: str | None = None
    subtitle: str | None = None
    shortDesc: str | None = None
    fullDesc: str | None = None
    stats: list[StatItem] | None = None
    problem: str | None = None
    solution: str | None = None
    outcome: str | None = None
    architectureMermaid: str | None = None
    challenges: list[str] | None = None
    learnings: list[str] | None = None
    future: list[str] | None = None
    tech: list[TechItem] | None = None
    coverImage: str | None = None
    color: str | None = None
    github: str | None = None
    live: str | None = None
    document: str | None = None
    features: list[str] | None = None
    screenshots: list[str] | None = None
    is_draft: bool | None = None

class ProjectDelete(BaseModel):
    id: str
