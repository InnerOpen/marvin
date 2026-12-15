"""
Tests for authentication functionality.

Verifies that authentication flows work correctly and invalid credentials are rejected.
"""

from fastapi.testclient import TestClient


class TestAuthentication:
    """Tests for user authentication endpoints."""

    def test_login_endpoint_exists(self, client: TestClient):
        """The token endpoint is there (401, not 404)."""
        response = client.post("/api/auth/token")

        assert response.status_code == 401

    def test_login_without_credentials_rejected(self, client: TestClient):
        """Login without credentials is refused."""
        response = client.post("/api/auth/token", json={})

        assert response.status_code == 401

    def test_login_with_invalid_credentials_rejected(self, client: TestClient):
        """Test that invalid credentials return 401 Unauthorized."""
        response = client.post(
            "/api/auth/token",
            data={
                "username": "nonexistent@example.com",
                "password": "wrong-password",
            },
        )

        assert response.status_code == 401

    def test_protected_endpoint_requires_authentication(self, client: TestClient):
        """Test that protected endpoints require authentication."""
        # Try to access a protected endpoint without authentication
        response = client.get("/api/admin/users")

        assert response.status_code == 401

    def test_invalid_token_rejected(self, client: TestClient):
        """Test that invalid bearer tokens are rejected."""
        response = client.get(
            "/api/admin/users",
            headers={"Authorization": "Bearer invalid-token-12345"},
        )

        assert response.status_code == 401
