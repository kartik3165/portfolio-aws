from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from app.api.admin.auth import router as admin_auth
from app.api.admin.blog import router as admin_blog
from app.api.admin.comment import router as admin_comment
from app.api.admin.profile import router as admin_profile
from app.api.admin.projects import router as admin_projects
from app.api.admin.skills import router as admin_skills
from app.api.admin.upload import router as admin_upload
from app.api.public.blog import router as public_blog
from app.api.public.comment import router as public_comment
from app.api.public.home import router as public_home
from app.api.public.profile import router as public_profile
from app.api.public.projects import router as public_projects
from app.api.public.skills import router as public_skills
from app.core.config import settings
from app.db.database import close_db, get_session_factory, init_db
from app.middleware.rate_limit import RateLimitMiddleware
from app.repositories.rate_limit_repo import RateLimitStore


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield
    await close_db()


app = FastAPI(lifespan=lifespan)


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "SAMEORIGIN",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}


class SecurityHeadersMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_wrapper(message: dict) -> None:
            if message["type"] == "http.response.start":
                message.setdefault("headers", [])
                existing = {k.lower() for k, v in message["headers"]}
                message["headers"] += [
                    (k.encode("latin-1"), v.encode("latin-1"))
                    for k, v in SECURITY_HEADERS.items()
                    if k.lower() not in existing
                ]
            await send(message)

        await self.app(scope, receive, send_wrapper)


app.add_middleware(SecurityHeadersMiddleware)


def _allowed_origins() -> list[str]:
    site = (settings.SITE_URL or "https://example.com").rstrip("/")
    host = site.replace("https://", "").replace("http://", "")
    # Credentialed origins: only hosts we control. Local dev origins
    # (http://localhost:5173 etc.) come from ALLOWED_ORIGINS in .env.
    origins = {
        site,
        f"https://www.{host}",
        f"https://admin.{host}",
        f"https://www.admin.{host}",
        "https://portfolio-frontend-admin.pages.dev",
    }
    for o in (settings.ALLOWED_ORIGINS or "").split(","):
        o = o.strip().rstrip("/")
        if o:
            origins.add(o)
    return sorted(origins)


ALLOWED_ORIGINS = _allowed_origins()

_UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


class OriginCheckMiddleware:
    """CSRF guard for cookie-authenticated admin routes.

    Auth cookies are SameSite=None in production, so a foreign site can make the
    browser send them on "simple" requests (bodyless or multipart POSTs) that
    skip the CORS preflight. Browsers always send Origin on such cross-origin
    requests, so reject any unsafe /admin request from an origin not allowed.
    Requests without Origin (curl, server-side tools) carry no ambient browser
    cookies and are let through.
    """

    def __init__(self, app: ASGIApp, allowed: list[str]) -> None:
        self.app = app
        self.allowed = set(allowed)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope["method"] in _UNSAFE_METHODS
            and scope["path"].startswith("/admin")
        ):
            origin = dict(scope["headers"]).get(b"origin")
            if origin is not None and origin.decode("latin-1") not in self.allowed:
                response = JSONResponse(status_code=403, content={"detail": "Origin not allowed"})
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


app.add_middleware(OriginCheckMiddleware, allowed=ALLOWED_ORIGINS)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "x-bootstrap-secret"],
)

session_factory = get_session_factory()

app.add_middleware(RateLimitMiddleware, store=RateLimitStore())


app.include_router(admin_blog, prefix="/admin")
app.include_router(admin_skills, prefix="/admin")
app.include_router(admin_projects, prefix="/admin")
app.include_router(admin_upload, prefix="/admin")
app.include_router(admin_profile, prefix="/admin")
app.include_router(admin_comment, prefix="/admin")
app.include_router(admin_auth, prefix="/admin")

app.include_router(public_blog, prefix="/public")
app.include_router(public_skills, prefix="/public")
app.include_router(public_comment, prefix="/public")
app.include_router(public_projects, prefix="/public")
app.include_router(public_profile, prefix="/public")
app.include_router(public_home, prefix="/public")


from mangum import Mangum

handler = Mangum(app)