"""A small client for the running API, signed in as the seeded owner."""

import httpx

BASE = "http://127.0.0.1:8059/api/v1"


class Api:
    def __init__(self, email: str = "admin@example.com", password: str = "admin123") -> None:
        self.http = httpx.Client(base_url=BASE, timeout=60)
        token = self.http.post(
            "/auth/login", data={"username": email, "password": password}
        ).json()["access_token"]
        self.http.headers["Authorization"] = f"Bearer {token}"
        self.org: str | None = None

    def call(self, method: str, path: str, **kwargs):
        headers = {"X-Organization-Id": self.org} if self.org else {}
        response = self.http.request(method, path, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise RuntimeError(f"{method} {path} -> {response.status_code}: {response.text[:600]}")
        return response.json() if response.content else None

    def get(self, path: str, **kwargs):
        return self.call("GET", path, **kwargs)

    def post(self, path: str, body=None, **kwargs):
        return self.call("POST", path, json=body, **kwargs)

    def patch(self, path: str, body=None, **kwargs):
        return self.call("PATCH", path, json=body, **kwargs)

    def put(self, path: str, body=None, **kwargs):
        return self.call("PUT", path, json=body, **kwargs)
