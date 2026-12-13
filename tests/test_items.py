import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.main import app
from app.database import Base, get_db


@pytest.fixture()
def client():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    TestSession = sessionmaker(bind=engine)

    def override():
        db = TestSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_create_and_get(client):
    r = client.post("/api/items", json={"name": "a", "description": "b"})
    assert r.status_code == 201
    item_id = r.json()["id"]
    assert client.get(f"/api/items/{item_id}").json()["name"] == "a"


def test_get_missing(client):
    assert client.get("/api/items/999").status_code == 404


def test_update(client):
    item_id = client.post("/api/items", json={"name": "a"}).json()["id"]
    r = client.put(f"/api/items/{item_id}", json={"name": "new"})
    assert r.status_code == 200 and r.json()["name"] == "new"


def test_delete(client):
    item_id = client.post("/api/items", json={"name": "a"}).json()["id"]
    assert client.delete(f"/api/items/{item_id}").status_code == 204
    assert client.get(f"/api/items/{item_id}").status_code == 404
