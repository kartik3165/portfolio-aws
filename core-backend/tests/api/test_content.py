"""Blogs, comments, projects, skills and home: admin + public API over SQLite."""
import pytest

from app.api.deps import get_blog_repo, get_project_repo

BLOG = {
    "slug": "hello-world",
    "title": "Hello",
    "excerpt": "ex",
    "author": "me",
    "date": "1 Jan 2026",
    "readtime": "3 min",
    "image": "https://img.example.com/a.png",
    "tags": ["py"],
    "gallery": ["https://img.example.com/g.png"],
    "content": "# body",
}

PROJECT = {
    "slug": "proj",
    "name": "Proj",
    "subtitle": "sub",
    "shortDesc": "short",
    "fullDesc": "full",
    "stats": [{"label": "users", "value": "10"}],
    "problem": "p",
    "solution": "s",
    "outcome": "o",
    "architectureMermaid": "graph TD; A-->B",
    "challenges": ["c"],
    "learnings": ["l"],
    "future": ["f"],
    "tech": [{"name": "Python", "purpose": "backend"}],
    "coverImage": "https://img.example.com/p.png",
    "color": "#fff",
    "github": "https://github.com/x/y",
    "live": "https://x.example.com",
    "document": "",
    "features": ["feat"],
    "screenshots": ["https://img.example.com/s.png"],
}


def create_blog(client, **overrides):
    r = client.post("/admin/blog", json={**BLOG, **overrides})
    assert r.status_code == 200, r.text
    return r.json()


def create_project(client, **overrides):
    r = client.post("/admin/projects", json={**PROJECT, **overrides})
    assert r.status_code == 200, r.text
    return r.json()


# --- auth guard ---

@pytest.mark.parametrize("method,path", [
    ("get", "/admin/blog"),
    ("post", "/admin/blog"),
    ("get", "/admin/projects"),
    ("post", "/admin/skill/add"),
    ("delete", "/admin/comment/b/c"),
])
def test_admin_routes_require_auth(client, method, path):
    assert getattr(client, method)(path).status_code == 401


# --- blogs ---

def test_blog_crud_and_draft_visibility(auth_client):
    c = auth_client
    pub = create_blog(c)
    draft = create_blog(c, slug="draft", is_draft=True)
    assert pub["gallery"] == BLOG["gallery"] and pub["is_draft"] is False

    admin_ids = {b["id"] for b in c.get("/admin/blog").json()}
    assert admin_ids == {pub["id"], draft["id"]}

    assert [b["id"] for b in c.get("/public/blog").json()] == [pub["id"]]
    assert c.get("/public/blog/hello-world").json()["id"] == pub["id"]
    assert c.get(f"/public/blog/{pub['id']}").status_code == 200
    assert c.get("/public/blog/draft").status_code == 404
    assert c.get("/public/blog/missing").status_code == 404

    # update by slug resolves to id; None fields untouched; publish the draft
    r = c.put("/admin/blog/hello-world", json={"title": "New", "tags": ["a"], "gallery": []})
    assert r.status_code == 200
    assert r.json()["title"] == "New" and r.json()["tags"] == ["a"] and r.json()["excerpt"] == "ex"
    assert c.put(f"/admin/blog/{draft['id']}", json={"is_draft": False}).json()["is_draft"] is False
    assert c.put("/admin/blog/missing", json={"title": "x"}).status_code == 404

    assert c.delete(f"/admin/blog/{pub['id']}").status_code == 200
    assert c.delete(f"/admin/blog/{pub['id']}").status_code == 404


def test_blog_duplicate_slug_rejected(auth_client):
    create_blog(auth_client)
    assert auth_client.post("/admin/blog", json=BLOG).status_code == 400


def test_blog_routes_handle_repo_errors(auth_client, broken_repo):
    broken_repo(get_blog_repo)
    assert auth_client.get("/admin/blog").status_code == 404
    assert auth_client.get("/public/blog").status_code == 404
    assert auth_client.get("/public/blog/x").status_code == 404
    assert auth_client.put("/admin/blog/x", json={}).status_code == 404
    assert auth_client.delete("/admin/blog/x").status_code == 404


# --- comments ---

def test_comment_lifecycle(auth_client):
    c = auth_client
    blog = create_blog(c)
    first = c.post(f"/public/comment/{blog['id']}", json={"name": "a", "body": "one"})
    assert first.status_code == 200
    c.post("/public/comment/hello-world", json={"name": "b", "body": "two"})

    bodies = [x["body"] for x in c.get(f"/public/comment/{blog['id']}").json()]
    assert bodies == ["one", "two"]  # oldest first, slug resolved to id

    cid = first.json()["id"]
    assert c.delete(f"/admin/comment/{blog['id']}/{cid}").status_code == 200
    assert c.delete(f"/admin/comment/{blog['id']}/{cid}").status_code == 404


def test_comment_rejected_on_draft_or_missing_blog(auth_client):
    create_blog(auth_client, slug="draft", is_draft=True)
    payload = {"name": "a", "body": "b"}
    assert auth_client.post("/public/comment/draft", json=payload).status_code == 404
    assert auth_client.post("/public/comment/nope", json=payload).status_code == 404


def test_comment_validation(auth_client):
    create_blog(auth_client)
    r = auth_client.post("/public/comment/hello-world", json={"name": "", "body": "b"})
    assert r.status_code == 422


# --- projects ---

def test_project_crud_and_draft_visibility(auth_client):
    c = auth_client
    pub = create_project(c)
    draft = create_project(c, slug="draft", is_draft=True)
    assert pub["name"] == "Proj"
    assert pub["tech"] == [{"name": "Python", "purpose": "backend"}]
    assert pub["screenshots"] == PROJECT["screenshots"]

    assert {p["id"] for p in c.get("/admin/projects").json()} == {pub["id"], draft["id"]}
    assert [p["slug"] for p in c.get("/public/projects").json()] == ["proj"]
    assert c.get("/public/projects/proj").status_code == 200
    assert c.get("/public/projects/draft").status_code == 404

    r = c.put(f"/admin/projects/{pub['id']}", json={
        "name": "Renamed", "tech": [{"name": "Go"}], "screenshots": [], "is_draft": True,
    })
    assert r.status_code == 200
    body = r.json()
    assert body["name"] == "Renamed" and body["shortDesc"] == "short"
    assert body["tech"] == [{"name": "Go", "purpose": None}] and body["is_draft"] is True

    # update of missing id: route turns the 404 into 400 (existing behaviour)
    assert c.put("/admin/projects/missing", json={"name": "x"}).status_code == 400
    assert c.delete(f"/admin/projects/{pub['id']}").status_code == 200
    assert c.get("/admin/projects").json()[0]["id"] == draft["id"]


@pytest.mark.asyncio
async def test_project_legacy_string_tags(client, db_session):
    from app.db.models import Project

    db_session.add(Project(id="p1", slug="legacy", title="L", tags='["Python"]',
                           created_at="x", updated_at="x"))
    await db_session.commit()
    assert client.get("/public/projects").json()[0]["tech"] == [{"name": "Python", "purpose": ""}]
    assert client.get("/public/projects/legacy").json()["tech"][0]["name"] == "Python"


@pytest.mark.xfail(strict=True, reason="BUG: projects table has no columns for subtitle, "
                   "stats, problem, solution, github, live, architectureMermaid, features...; "
                   "they are silently dropped on save")
def test_project_round_trips_all_fields(auth_client):
    saved = create_project(auth_client)
    for field in ("subtitle", "problem", "github", "live", "architectureMermaid", "features"):
        assert saved[field] == PROJECT[field], field


def test_project_routes_handle_repo_errors(auth_client, broken_repo):
    broken_repo(get_project_repo)
    assert auth_client.get("/admin/projects").status_code == 400
    assert auth_client.post("/admin/projects", json=PROJECT).status_code == 400
    assert auth_client.put("/admin/projects/x", json={}).status_code == 400
    assert auth_client.delete("/admin/projects/x").status_code == 400


# --- skills ---

def test_skills_add_remove(auth_client):
    c = auth_client
    assert c.get("/public/skill").json() == {"skills": []}
    assert c.post("/admin/skill/remove", json={"skill": "Go"}).json() == {"skills": []}
    assert c.post("/admin/skill/add", json={"skill": "Python"}).json() == {"skills": ["Python"]}
    c.post("/admin/skill/add", json={"skill": "Python"})  # no duplicate
    c.post("/admin/skill/add", json={"skill": "Go"})
    assert c.get("/public/skill").json() == {"skills": ["Python", "Go"]}
    assert c.post("/admin/skill/remove", json={"skill": "Python"}).json() == {"skills": ["Go"]}


# --- home ---

def test_home_aggregates_published_content(auth_client):
    c = auth_client
    create_blog(c)
    create_blog(c, slug="draft", is_draft=True)
    create_project(c)
    c.post("/admin/skill/add", json={"skill": "Python"})
    c.put("/admin/bio", json={"summary": "s", "highlights": [], "about_intro": "a", "story": "t"})

    data = c.get("/public/home").json()["data"]
    assert data["skills"] == ["Python"]
    assert data["bio"]["summary"] == "s"
    assert [b["slug"] for b in data["blogs"]] == ["hello-world"]
    assert "created_at" not in data["blogs"][0]
    assert [p["slug"] for p in data["projects"]] == ["proj"]


def test_home_empty(client):
    assert client.get("/public/home").json()["data"] == {
        "bio": {}, "skills": [], "projects": [], "blogs": [],
    }
