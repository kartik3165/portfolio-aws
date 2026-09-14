from sqlalchemy import (
    CheckConstraint,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


class Blog(Base):
    __tablename__ = "blogs"

    id = Column(String(36), primary_key=True)
    slug = Column(String(255), unique=True, nullable=False, index=True)
    title = Column(String(500), nullable=False)
    excerpt = Column(Text, nullable=False)
    author = Column(String(255), nullable=False)
    date = Column(String(50), nullable=False)
    readtime = Column(String(50), nullable=False)
    image = Column(String(500))
    gallery = Column(Text, default="[]")
    tags = Column(Text, default="[]")
    content = Column(Text, nullable=False)
    is_draft = Column(Integer, default=0, index=True)
    created_at = Column(String(50), nullable=False)
    updated_at = Column(String(50), nullable=False)

    __table_args__ = (
        Index("idx_blogs_is_draft", "is_draft"),
        Index("idx_blogs_slug", "slug"),
    )


class Project(Base):
    __tablename__ = "projects"

    id = Column(String(36), primary_key=True)
    slug = Column(String(255), unique=True, nullable=False, index=True)
    title = Column(String(500), nullable=False)
    excerpt = Column(Text)
    content = Column(Text)
    image = Column(String(500))
    gallery = Column(Text, default="[]")
    tags = Column(Text, default="[]")
    is_draft = Column(Integer, default=0)
    created_at = Column(String(50), nullable=False)
    updated_at = Column(String(50), nullable=False)

    __table_args__ = (
        Index("idx_projects_slug", "slug"),
    )


class Comment(Base):
    __tablename__ = "comments"

    id = Column(String(36), primary_key=True)
    blog_id = Column(String(36), ForeignKey("blogs.id", ondelete="CASCADE"), nullable=False, index=True)
    name = Column(String(255), nullable=False)
    body = Column(Text, nullable=False)
    date = Column(String(50), nullable=False)
    created_at = Column(String(50), nullable=False)

    __table_args__ = (
        Index("idx_comments_blog_id", "blog_id"),
        Index("idx_comments_created_at", "created_at"),
    )


class Skill(Base):
    __tablename__ = "skills"

    id = Column(Integer, primary_key=True)
    data = Column(Text, default="[]")
    updated_by = Column(String(255))
    updated_at = Column(String(50))

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_skills_singleton"),
    )


class Experience(Base):
    __tablename__ = "experiences"

    id = Column(String(36), primary_key=True)
    data = Column(Text, nullable=False)
    updated_by = Column(String(255))
    updated_at = Column(String(50), nullable=False)
    created_at = Column(String(50), nullable=False)


class ResearchPaper(Base):
    __tablename__ = "research_papers"

    id = Column(String(36), primary_key=True)
    data = Column(Text, nullable=False)
    updated_by = Column(String(255))
    updated_at = Column(String(50), nullable=False)
    created_at = Column(String(50), nullable=False)


class Achievement(Base):
    __tablename__ = "achievements"

    id = Column(String(36), primary_key=True)
    data = Column(Text, nullable=False)
    updated_by = Column(String(255))
    updated_at = Column(String(50), nullable=False)
    created_at = Column(String(50), nullable=False)


class Bio(Base):
    __tablename__ = "bio"

    id = Column(Integer, primary_key=True)
    data = Column(Text, nullable=False)
    updated_by = Column(String(255))
    updated_at = Column(String(50), nullable=False)

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_bio_singleton"),
    )


class AdminCredentials(Base):
    __tablename__ = "admin_credentials"

    id = Column(Integer, primary_key=True)
    email = Column(String(255), nullable=False)
    password_hash = Column(String(255), nullable=False)
    totp_secret = Column(String(255), nullable=False)
    totp_secret_enc = Column(Integer, default=0)
    pending_totp_secret = Column(String(255), default="")
    pending_totp_secret_enc = Column(Integer, default=0)
    backup_codes = Column(Text, default="[]")
    token_version = Column(Integer, default=0)
    last_refresh_jti = Column(String(255))
    created_at = Column(String(50), nullable=False)
    updated_at = Column(String(50), nullable=False)

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_admin_credentials_singleton"),
    )


class LoginAttempts(Base):
    __tablename__ = "login_attempts"

    id = Column(Integer, primary_key=True)
    fail_count = Column(Integer, default=0)
    locked_until = Column(String(50))
    updated_at = Column(String(50))

    __table_args__ = (
        CheckConstraint("id = 1", name="ck_login_attempts_singleton"),
    )


class RateLimit(Base):
    __tablename__ = "rate_limits"

    pk = Column(String(255), primary_key=True)
    sk = Column(String(255), primary_key=True)
    requests = Column(Integer, nullable=False, default=0)
    expires_at = Column(Integer, nullable=False, index=True)

    __table_args__ = (
        Index("idx_rate_limits_expires", "expires_at"),
    )