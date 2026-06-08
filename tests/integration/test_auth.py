"""
Integration tests for the authentication endpoints.
"""
import pytest


@pytest.mark.asyncio
async def test_health_check(client):
    res = await client.get("/health")
    assert res.status_code == 200
    assert res.json()["status"] == "healthy"


@pytest.mark.asyncio
async def test_register_and_login(client):
    """Register a new org + user, then login."""
    # Register
    res = await client.post("/api/v1/auth/register", json={
        "organization": {"name": "Test Org", "slug": "test-org-xyz"},
        "user": {
            "email": "newuser@test.com",
            "full_name": "New User",
            "password": "Secure123!",
        }
    })
    assert res.status_code == 201, res.text
    data = res.json()
    assert "access_token" in data

    # Login
    res2 = await client.post("/api/v1/auth/login", json={
        "email": "newuser@test.com",
        "password": "Secure123!"
    })
    assert res2.status_code == 200
    assert "access_token" in res2.json()


@pytest.mark.asyncio
async def test_login_wrong_password(client):
    res = await client.post("/api/v1/auth/login", json={
        "email": "nonexistent@test.com",
        "password": "WrongPass1!"
    })
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_get_me_authenticated(client, auth_headers):
    res = await client.get("/api/v1/auth/me", headers=auth_headers)
    assert res.status_code == 200
    data = res.json()
    assert "email" in data
    assert "organization" in data


@pytest.mark.asyncio
async def test_get_me_unauthenticated(client):
    res = await client.get("/api/v1/auth/me")
    assert res.status_code == 401


@pytest.mark.asyncio
async def test_duplicate_slug_rejected(client):
    """Two orgs with the same slug should be rejected."""
    payload = lambda slug: {
        "organization": {"name": "Org", "slug": slug},
        "user": {"email": f"{slug}@test.com", "full_name": "A", "password": "Password1!"}
    }
    await client.post("/api/v1/auth/register", json=payload("slug-dup-test"))
    res = await client.post("/api/v1/auth/register", json=payload("slug-dup-test"))
    assert res.status_code == 409
