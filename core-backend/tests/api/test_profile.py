"""Experience, research papers, achievements and bio over SQLite."""
import pytest

from app.api.deps import get_profile_repo

SECTIONS = [
    # (admin path, public path, public key, create payload, update payload)
    ("experience", "experience", "experience",
     {"role": "Dev", "company": "Co", "period": "2024", "location": "Remote",
      "description": ["built"]},
     {"role": "Lead"}),
    ("research_papers", "research_papers", "research_papers",
     {"title": "T", "publication": "P", "description": "D", "tags": ["ml"], "link": "https://x"},
     {"title": "T2"}),
    ("achievements", "achievements", "achievements",
     {"title": "A", "description": "D"},
     {"description": "D2"}),
]


@pytest.mark.parametrize("admin,public,key,payload,update", SECTIONS)
def test_section_crud(auth_client, admin, public, key, payload, update):
    c = auth_client
    assert c.get(f"/public/{public}").json() == {key: []}

    created = c.post(f"/admin/{admin}", json=payload)
    assert created.status_code == 200
    item = created.json()
    assert {k: item[k] for k in payload} == payload

    r = c.put(f"/admin/{admin}/{item['id']}", json=update)
    assert r.status_code == 200
    assert r.json() == {**item, **update}  # untouched fields kept
    assert c.get(f"/public/{public}").json() == {key: [{**item, **update}]}

    assert c.put(f"/admin/{admin}/missing", json=update).status_code == 400
    assert c.delete(f"/admin/{admin}/{item['id']}").status_code == 200
    assert c.delete(f"/admin/{admin}/{item['id']}").status_code == 400


@pytest.mark.parametrize("admin,public,key,payload,update", SECTIONS)
def test_section_requires_auth(client, admin, public, key, payload, update):
    assert client.post(f"/admin/{admin}", json=payload).status_code == 401


@pytest.mark.parametrize("admin,public,key,payload,update", SECTIONS)
def test_section_handles_repo_errors(auth_client, broken_repo, admin, public, key, payload, update):
    broken_repo(get_profile_repo)
    assert auth_client.post(f"/admin/{admin}", json=payload).status_code == 400


def test_bio_upsert(auth_client):
    c = auth_client
    assert c.get("/public/bio").json() == {"data": {"bio": {}}}
    bio = {"summary": "s", "highlights": ["h"], "about_intro": "a", "story": "t",
           "hero_image": None, "about_image": None}
    assert c.put("/admin/bio", json=bio).json()["status"] == "success"
    assert c.put("/admin/bio", json={**bio, "summary": "s2"}).status_code == 200
    assert c.get("/public/bio").json()["data"]["bio"]["summary"] == "s2"


def test_bio_requires_auth_and_handles_errors(client, broken_repo):
    bio = {"summary": "s", "highlights": [], "about_intro": "a", "story": "t"}
    assert client.put("/admin/bio", json=bio).status_code == 401
    from app.core.security import create_access_token
    client.cookies.set("access_token", create_access_token({"sub": "admin@example.com"}))
    broken_repo(get_profile_repo)
    assert client.put("/admin/bio", json=bio).status_code == 400


def test_bio_update_returning_false_is_reported(auth_client):
    from app.main import app

    class Repo:
        async def update_bio(self, data, email):
            return False

    app.dependency_overrides[get_profile_repo] = lambda: Repo()
    bio = {"summary": "s", "highlights": [], "about_intro": "a", "story": "t"}
    # route raises 500 inside try, caught by the generic handler -> 400
    assert auth_client.put("/admin/bio", json=bio).status_code == 400
